"""B2-R4 P0-02: controlled segmentation of oversized business context.

The old path bounded customer material to one 4,000-char section and, when the
material was larger, marked the rest `truncated` — which could only ever yield
PARTIAL, with no way to genuinely process a large RFP. This module replaces
that single bounded section with a deterministic, fully-proven pipeline:

    source units (customer inputs / answered clarifications / risks)
      -> deterministic chunks (long units are SLICED, never dropped)
      -> one provider DIGEST run per chunk (full chunk bytes on the wire,
         wire-audited, substantive digest required)
      -> optional single-level ROLLUP when the digests do not fit the inline
         digest budget (every rollup input provably carries every child
         segment anchor + digest)
      -> every domain batch and the global synthesis run carry the final
         conclusions plus the full anchor set
      -> the synthesis run's ACTUAL wire request is independently verified:
         no truncation note, every segment/rollup/batch anchor present, every
         final conclusion present. A second-stage prompt cut therefore has its
         own wire evidence and blocks FULL — it is never inferred from the
         initial assembly manifest alone.

The Manual Baseline / human anchor answers never enter any of these inputs
(IC-03); only the project's own customer inputs, answered clarifications and
risks are segmented.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.provider_wire_audit import ProviderWireAudit
from app.models.solution_generation import SolutionContextSegment

# Per-section inline budgets for the context handed to EVERY domain batch.
# When a section's full source text fits, it is inlined as before (zero extra
# provider calls). When it does not, the section is segmented and only its
# proven conclusions are inlined.
INLINE_SECTION_BUDGETS = {
    "customer_inputs": 4000,
    "clarifications": 2500,
    "risks": 1500,
}

# Size of one digest chunk. Comfortably below the 40k-token prompt room even
# for CJK text (~1 char/token): a chunk plus the digest prompt/system message
# can never be re-cut by BaseAgent._fit_prompt.
CHUNK_CHAR_BUDGETS = {
    "customer_inputs": 12000,
    "clarifications": 8000,
    "risks": 6000,
}

# Maximum total conclusion text inlined back into every domain batch per
# section. When chunk conclusions exceed it they are rolled up.
DIGEST_INLINE_BUDGETS = {
    "customer_inputs": 3000,
    "clarifications": 2000,
    "risks": 1200,
}

# Minimum substantive digest length (residual words), mirroring processing
# proof: a digest run that returns nothing substantive never completes its
# segment.
MIN_DIGEST_SUBSTANCE = 24

_SLICE_MARKER_TAIL = "\n……[本份材料超长，以上为第 {part}/{parts} 段，后续分段继续]"
_SLICE_MARKER_HEAD = "[接前序分段：{title} 第 {part}/{parts} 段]\n"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def segment_anchor(section: str, section_index: int) -> str:
    return f"@@SEGMENT:{section}:{section_index}@@"


def rollup_anchor(section: str, level: int, index: int) -> str:
    return f"@@ROLLUP:{section}:{level}:{index}@@"


def batch_anchor(batch_id: str) -> str:
    return f"@@BATCH:{batch_id}@@"


# --------------------------------------------------------------------------
# Source units + deterministic chunking
# --------------------------------------------------------------------------


def _customer_units(customer_inputs) -> list[dict]:
    units: list[dict] = []
    for item in customer_inputs or []:
        content = getattr(item, "content", "") or ""
        if not content.strip():
            continue
        title = getattr(item, "title", "") or ""
        units.append({
            "id": str(getattr(item, "id", "") or ""),
            "title": title,
            "text": f"《{title}》\n{content}",
        })
    return units


def _clarification_units(clarifications) -> list[dict]:
    units: list[dict] = []
    for item in clarifications or []:
        if getattr(item, "status", "") != "answered" or not getattr(item, "answer", None):
            continue
        units.append({
            "id": str(getattr(item, "id", "") or ""),
            "title": (item.question or "")[:120],
            "text": f"Q：{item.question}\nA：{item.answer}",
        })
    return units


def _risk_units(risks) -> list[dict]:
    units: list[dict] = []
    for item in risks or []:
        body = f"[{getattr(item, 'severity', 'medium')}] {getattr(item, 'title', '')}"
        if getattr(item, "description", None):
            body += f"：{item.description}"
        if body.strip():
            units.append({
                "id": str(getattr(item, "id", "") or ""),
                "title": (getattr(item, "title", "") or "")[:120],
                "text": body,
            })
    return units


def section_units(section: str, *, customer_inputs, clarifications, risks) -> list[dict]:
    if section == "customer_inputs":
        return _customer_units(customer_inputs)
    if section == "clarifications":
        return _clarification_units(clarifications)
    if section == "risks":
        return _risk_units(risks)
    raise ValueError(f"unknown context section: {section}")


def _slice_unit(unit: dict, budget: int) -> list[dict]:
    """Slice one over-long source unit into <=budget parts (never drop)."""
    text = unit["text"]
    title = unit.get("title", "")
    parts = max(1, -(-len(text) // max(1, budget - 200)))
    step = max(1, (len(text) + parts - 1) // parts)
    slices: list[dict] = []
    part = 1
    start = 0
    while start < len(text):
        end = min(len(text), start + step)
        piece = text[start:end]
        if part > 1:
            piece = _SLICE_MARKER_HEAD.format(title=title, part=part, parts=parts) + piece
        if end < len(text):
            piece = piece + _SLICE_MARKER_TAIL.format(part=part, parts=parts)
        slices.append({
            "source_id": unit.get("id"),
            "source_title": title,
            "part": part,
            "parts": parts,
            "text": piece,
        })
        part += 1
        start = end
    return slices


def plan_chunks(units: list[dict], *, chunk_budget: int) -> list[dict]:
    """Pack source units into deterministic chunks.

    Whole units are packed greedily; a single unit longer than the budget is
    sliced into parts which each become their own chunk. Nothing is dropped.
    Returns a list of ``{"sources": [...], "text": str}`` chunks.
    """
    chunks: list[dict] = []
    current_sources: list[dict] = []
    current_text_parts: list[str] = []
    current_len = 0

    def flush() -> None:
        nonlocal current_sources, current_text_parts, current_len
        if not current_sources:
            return
        chunks.append({
            "sources": current_sources,
            "text": "\n\n".join(current_text_parts),
        })
        current_sources = []
        current_text_parts = []
        current_len = 0

    for unit in units:
        if len(unit["text"]) > chunk_budget:
            flush()
            for piece in _slice_unit(unit, chunk_budget):
                chunks.append({
                    "sources": [{
                        "id": piece["source_id"], "title": piece["source_title"],
                        "chars": len(piece["text"]),
                        "part": piece["part"], "parts": piece["parts"],
                    }],
                    "text": piece["text"],
                })
            continue
        if current_sources and current_len + len(unit["text"]) > chunk_budget:
            flush()
        current_sources.append({
            "id": unit.get("id"), "title": unit.get("title"),
            "chars": len(unit["text"]), "part": 1, "parts": 1,
        })
        current_text_parts.append(unit["text"])
        current_len += len(unit["text"])
    flush()
    return chunks


def needs_segmentation(units: list[dict], *, inline_budget: int) -> bool:
    """A section is segmented when it cannot be inlined completely."""
    total = sum(len(u["text"]) for u in units)
    if not units:
        return False
    if total > inline_budget:
        return True
    # Defensive: a single unit longer than the inline budget must also go
    # through chunking rather than the old cut-and-mark path.
    return any(len(u["text"]) > inline_budget for u in units)


# --------------------------------------------------------------------------
# Prompt builders
# --------------------------------------------------------------------------


def digest_prompt(section: str, anchor: str, chunk_text: str) -> str:
    """User message for a context digest run (C-01).

    The output Schema / rules live in the agent's prompt file
    (``context-digest/v1``), never inlined here; this message carries only the
    input form marker, the segment anchor and the FULL uncut chunk bytes (the
    wire evidence must prove the full chunk reached the provider).
    """
    section_name = {
        "customer_inputs": "客户原始材料",
        "clarifications": "已答澄清",
        "risks": "必要风险",
    }.get(section, section)
    return (
        f"[输入形态] 业务上下文分段处理（{section_name}，完整分段，未截断）\n"
        f"[分段锚点] {anchor}\n"
        f"[本分段原文]\n{chunk_text}"
    )


def rollup_prompt(section: str, anchor: str, child_blocks: list[tuple[str, str]]) -> str:
    """`child_blocks` is a list of (child_anchor, child_digest)."""
    section_name = {
        "customer_inputs": "客户原始材料",
        "clarifications": "已答澄清",
        "risks": "必要风险",
    }.get(section, section)
    body = "\n\n".join(f"{child_anchor}\n{digest}" for child_anchor, digest in child_blocks)
    return (
        f"[输入形态] 业务上下文分段综合（{section_name}，对分段结论去重合并）\n"
        f"[综合锚点] {anchor}\n"
        f"[各分段结论]\n{body}"
    )


# --------------------------------------------------------------------------
# Wire verification (independent evidence)
# --------------------------------------------------------------------------


def _wire_needles(text: str) -> list[str]:
    import json

    escaped = json.dumps(text, ensure_ascii=False)[1:-1]
    forms = [text]
    if escaped != text:
        forms.append(escaped)
    return forms


def _norm_wire(value: str) -> str:
    """Normalize for robust containment across JSON escaping / line breaks.

    The stored wire is the JSON-encoded request body, so real newlines appear
    as the two-character sequence ``\\n``. Conclusions can span lines, so
    containment is checked after removing real whitespace and escaped line
    breaks on both sides.
    """
    collapsed = re.sub(r"\s+", "", value or "")
    return (collapsed.replace("\\n", "").replace("\\r", "")
            .replace("\\t", ""))


def _present_full(text: str, needle: str) -> bool:
    """Full-text containment proof (C-02).

    The FULL needle must be present in the wire text — in its raw form, its
    JSON-escaped form, or its normalized cross-line form. There is
    deliberately NO prefix fallback: a truncated chunk whose first N
    characters survive, or a conclusion represented only by an anchor / short
    fingerprint, must never pass as full proof.
    """
    if not needle:
        return True
    if any(form in text for form in _wire_needles(needle)):
        return True
    return _norm_wire(needle) in _norm_wire(text)


def _extract_message_texts(wire_text: str) -> list[str]:
    """Parse one serialized wire JSON body into its REAL message texts.

    The stored wire is the serialized request body
    (``{"model": ..., "messages": [{"role": ..., "content": ...}]}``);
    membership proof is done against the actual message contents, not the
    serialized envelope (C-02).
    """
    try:
        payload = json.loads(wire_text)
    except (ValueError, TypeError):
        return []
    if not isinstance(payload, dict):
        return []
    texts: list[str] = []
    messages = payload.get("messages")
    if isinstance(messages, list):
        for message in messages:
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str) and content:
                    texts.append(content)
    return texts


def load_initial_message_texts(db: Session, run_id: str | None
                               ) -> tuple[str, bool, bool, int]:
    """Return ``(joined_message_texts, saw_row, truncated, parsed_rows)``.

    Same input-evidence semantics as :func:`load_initial_wire_text` (only
    PURPOSE=initial requests prove fresh intake), but the returned text is the
    concatenation of the REAL message contents parsed from the wire JSON. Rows
    that cannot be parsed contribute their raw serialized body (so proof stays
    fail-safe, never silently skipped); ``parsed_rows`` reports how many rows
    were actually parsed into message texts.
    """
    if not run_id:
        return "", False, False, 0
    rows = list(
        db.execute(
            select(ProviderWireAudit).where(ProviderWireAudit.agent_run_id == run_id)
        ).scalars().all()
    )
    initial = [r for r in rows if (r.purpose or "initial") == "initial"]
    if not initial:
        return "", bool(rows), False, 0
    truncated = any((r.truncation_note or "") for r in initial)
    parts: list[str] = []
    parsed_rows = 0
    for row in initial:
        body = row.wire_text or ""
        texts = _extract_message_texts(body)
        if texts:
            parsed_rows += 1
            parts.extend(texts)
        elif body:
            parts.append(body)
    return "\n".join(parts), True, truncated, parsed_rows


def load_initial_wire_text(db: Session, run_id: str | None) -> tuple[str, bool, bool]:
    """Return ``(joined_initial_wire_text, saw_row, truncated)`` for a run.

    Only the PURPOSE=initial request is treated as input evidence. Continuation
    requests resend partial output and are never evidence of fresh intake.
    """
    if not run_id:
        return "", False, False
    rows = list(
        db.execute(
            select(ProviderWireAudit).where(ProviderWireAudit.agent_run_id == run_id)
        ).scalars().all()
    )
    initial = [r for r in rows if (r.purpose or "initial") == "initial"]
    if not initial:
        return "", bool(rows), False
    truncated = any((r.truncation_note or "") for r in initial)
    text = "\n".join((r.wire_text or "") for r in initial)
    return text, True, truncated


def verify_full_chunk_on_wire(db: Session, run_id: str | None, chunk_text: str,
                              anchor: str) -> tuple[bool, str]:
    """The chunk's FULL bytes AND its anchor reached a non-truncated request.

    C-02: proof is the full normalized chunk text parsed from the ACTUAL wire
    messages — never a prefix / short fingerprint / anchor-presence shortcut.
    """
    text, saw_row, truncated, parsed_rows = load_initial_message_texts(db, run_id)
    if not saw_row:
        return False, "no wire audit row for the segment run"
    if truncated:
        return False, "segment request was stamped truncated by prompt fitting"
    if not text:
        return False, "segment wire body not stored"
    if not _present_full(text, anchor):
        return False, "segment anchor missing from the actual wire request"
    if not _present_full(text, chunk_text):
        return False, "full segment chunk is not present in the actual wire request"
    return True, ""


def verify_children_on_wire(db: Session, run_id: str | None,
                            child_blocks: list[tuple[str, str]]) -> tuple[bool, list[str]]:
    """Every child anchor AND its FULL digest reached the rollup request, uncut."""
    text, saw_row, truncated, parsed_rows = load_initial_message_texts(db, run_id)
    reasons: list[str] = []
    if not saw_row:
        return False, ["no wire audit row for the rollup run"]
    if truncated:
        reasons.append("rollup request was stamped truncated")
    missing_anchors = [
        anchor for anchor, _ in child_blocks if not _present_full(text, anchor)
    ]
    missing_digests = [
        anchor for anchor, digest in child_blocks
        if digest and not _present_full(text, digest)
    ]
    if missing_anchors:
        reasons.append(f"rollup wire missing {len(missing_anchors)} child anchor(s)")
    if missing_digests:
        reasons.append(f"rollup wire missing {len(missing_digests)} child digest(s)")
    return not reasons, reasons


def verify_synthesis_wire(
    db: Session,
    *,
    run_id: str | None,
    anchors: list[str],
    conclusions: list[str],
    batch_anchors: list[str],
) -> tuple[bool, dict]:
    """P0-02: independently verify the synthesis run's ACTUAL wire request.

    This is the independent evidence for a second-stage prompt cut: the initial
    assembly manifest cannot tell us whether `_fit_prompt` later trimmed the
    synthesis prompt. The recorded wire can. The synthesis request must:

    * exist and carry no truncation note;
    * contain every segment/rollup anchor;
    * contain every domain batch anchor (no batch outcome silently omitted);
    * contain every final conclusion IN FULL (C-02: proof scope is ``full`` —
      a conclusion represented only by an anchor or a short prefix is not
      proof of its content; ``conclusions_scope: "full"`` is reported so the
      consumer knows the proof covers the complete text).
    """
    text, saw_row, truncated, parsed_rows = load_initial_message_texts(db, run_id)
    result: dict[str, Any] = {
        "run_id": run_id,
        "wire_present": saw_row,
        "truncated": truncated,
        "anchors_total": len(anchors),
        "anchors_found": 0,
        "batch_anchors_total": len(batch_anchors),
        "batch_anchors_found": 0,
        "conclusions_total": len(conclusions),
        "conclusions_found": 0,
        "conclusions_scope": "full",
        "wire_verified": False,
        "reasons": [],
    }
    if not saw_row:
        result["reasons"].append("no wire audit row for the synthesis run")
        return False, result
    if not text:
        # Rows exist but none is PURPOSE=initial — continuation requests only
        # resend partial output and can never prove fresh synthesis intake.
        result["reasons"].append(
            "no PURPOSE=initial wire for the synthesis run "
            "(continuation-only requests are not input evidence)"
        )
        return False, result
    if truncated:
        result["reasons"].append(
            "synthesis request was stamped truncated by prompt fitting "
            "(second-stage cut; independent wire evidence)"
        )

    def present(needle: str) -> bool:
        return _present_full(text, needle)

    missing_anchors = [a for a in anchors if not present(a)]
    result["anchors_found"] = len(anchors) - len(missing_anchors)
    if missing_anchors:
        result["reasons"].append(
            f"synthesis wire missing {len(missing_anchors)} context anchor(s)"
        )

    missing_batches = [a for a in batch_anchors if not present(a)]
    result["batch_anchors_found"] = len(batch_anchors) - len(missing_batches)
    if missing_batches:
        result["reasons"].append(
            f"synthesis wire missing {len(missing_batches)} batch anchor(s) "
            "(batch outcome silently omitted from the global merge)"
        )

    # C-02: conclusions are proven in FULL (normalized cross-line containment),
    # never by a leading-chars fingerprint.
    missing_conclusions = [
        c for c in conclusions if c and not _present_full(text, c)
    ]
    result["conclusions_found"] = len(conclusions) - len(missing_conclusions)
    if missing_conclusions:
        result["reasons"].append(
            f"synthesis wire missing {len(missing_conclusions)} segment conclusion(s)"
        )

    result["wire_verified"] = not result["reasons"]
    return result["wire_verified"], result


def is_substantive_digest(text: str) -> bool:
    cleaned = re.sub(r"[\s\W_（）()【】\[\]]+", "", text or "", flags=re.UNICODE)
    cleaned = re.sub(r"RQ[-\s]?\d{2,}", "", cleaned, flags=re.IGNORECASE)
    return len(cleaned) >= MIN_DIGEST_SUBSTANCE


def persisted_segments(db: Session, generation_id: str) -> list[SolutionContextSegment]:
    return list(
        db.execute(
            select(SolutionContextSegment).where(
                SolutionContextSegment.generation_id == generation_id
            ).order_by(
                SolutionContextSegment.section, SolutionContextSegment.section_index
            )
        ).scalars().all()
    )
