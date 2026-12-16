"""RC4 — source integrity of derived rows.

``freshness_epoch`` means *"this row was last verified against the current
upstream facts"*. The project context clock
(``app.services.context_revision``) makes a *deleted* upstream observable at
module level, and this module answers the two questions the clock cannot:

**1. Is the row's evidence gone?** (shipped in the previous round)

    Input A → Requirement RQ-X (source_id = A) → chain fresh
    delete A → requirement module stale (clock, correct)
    re-run requirement extraction → whole table stamped → RQ-X "fresh" again

**2. Is the row's evidence still saying what the row says?** (this round)

    Input A "系统必须支持 1000 并发" → RQ-001 → fresh
    add Input B "最新确认：并发要求调整为 2000"  (A is NOT deleted)
    re-run requirement extraction → RQ-001 still reads "1000 并发"

Both end states are *the evidence no longer supports the artifact while the
artifact still reads as fresh*. The second one is worth spelling out because a
`not orphan` test cannot see it: the link is intact, the row is present, the
run re-reads all the material — and yet the row's key fact was revised by
material the run also read. Presence is not verification.

Design constraints (RC4 closure):

* **No new schema.** Reuse ``source_id`` / ``source_quote`` / ``source_type`` /
  ``status`` / ``freshness_epoch`` and the context clock. No provenance column,
  no event log, no DAG.
* **Only provable links are judged.** A row is judged when its evidence text can
  be *proved* to come from its declared source:

  - Requirement, ``source_type="customer_input"``: the rule engine sets
    ``title == source_quote ==`` the exact material sentence, so the anchor is
    exact by construction and both "the sentence was rewritten" and "another
    input states a different value" are decidable.
  - Requirement, ``source_type="llm"``: ``source_quote`` is model output. It is
    trusted only when it occurs literally in the live source input — a model
    paraphrase must never be mistaken for a stale fact.
  - Requirement, no link / ``manual``: never judged.
  - Risk: the rule engine's risk titles are a fixed, closed vocabulary, so an
    exact title match is a reliable signature of "this row came from that rule".
    Any other title is human- or LLM-authored and is never judged.
  - Clarification: only rows whose question is *verbatim* a template question,
    and only while they are ``open``. Similarity matching would let a
    human-typed question be judged as template-derived.
* **Resolvable by a human.** A row is only flagged while it has *not* been
  re-verified since the material mutation that invalidated it
  (``row.freshness_epoch <= context_revisions["customer_input"]``). Confirming
  or editing the row stamps a later clock value, which clears the flag — the
  "stays needs-review until a human re-confirms" contract needs a completion
  path, and the clock provides it. A purely structural test would flag a
  confirmed row forever with nothing the user could do short of deleting their
  own decision.
* **Non-destructive.** Nothing is deleted or rewritten automatically — not for
  AI proposals, not for human-confirmed rows. A flagged row keeps its old epoch,
  so the module stays ``stale`` and the row is listed for review (edit /
  confirm / delete). Silently deleting would also rely on ``source_id`` being
  trustworthy, and the LLM path fills that field from model output; silently
  *rewriting* a requirement's fact is the same class of unverifiable action.
  Retention costs a visible reminder; the alternatives cost lost work.
* **No false positives on undated history.** The new arms require a *recorded*
  customer-material mutation to date the row against
  (``context_revisions["customer_input"] > 0``). Projects that predate the clock
  have no recorded mutation — there is nothing to reconcile against, and rows
  whose epoch is 0 would otherwise be judged against a clock that never existed.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.clarification import Clarification
from app.models.customer_input import CustomerInput
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.risk import Risk
from app.services import extraction
from app.services.extraction import RISK_RULES, risk_rules_entailed_by
from app.services.inputs import list_inputs
from app.services.text_similarity import normalize_text

MODULE_LABELS = {
    "requirement": "需求",
    "clarification": "澄清",
    "risk": "风险",
}

# Statuses that mean a human already made a call on this row. Used to phrase the
# needs-review guidance: the system will never discard a human decision, so for
# these the only options are re-confirm or delete.
_HUMAN_DECIDED_STATUSES = {
    "requirement": frozenset({"confirmed", "rejected"}),
    "clarification": frozenset({"answered"}),
    "risk": frozenset({"mitigated", "closed"}),
}

_RISK_TEMPLATE_TITLES = frozenset(rule["title"] for rule in RISK_RULES)

_MISSING_REASON = "其来源客户材料已不存在，本条依据已失效"
_REVISED_REASON = "其依据的客户材料已被修改，不再支持本条内容"
_ANSWERED_REASON = "当前客户材料已覆盖该问题所问的维度，该问题可能已无需答复"

_MODEL_BY_MODULE = {
    "requirement": Requirement,
    "clarification": Clarification,
    "risk": Risk,
}


# ---- shared lookups ---------------------------------------------------------


def _live_inputs(db: Session, project_id: str) -> list[CustomerInput]:
    return list_inputs(db, project_id)


def _live_input_map(db: Session, project_id: str) -> dict[str, CustomerInput]:
    return {item.id: item for item in _live_inputs(db, project_id)}


def _live_input_ids(db: Session, project_id: str) -> set[str]:
    return {
        row
        for row in db.scalars(
            select(CustomerInput.id).where(CustomerInput.project_id == project_id)
        )
    }


def _material_epoch(db: Session, project_id: str) -> int:
    """Clock value of the last recorded customer-material mutation.

    ``0`` means no material mutation has ever been recorded on this project, in
    which case nothing can be dated and nothing is flagged.
    """
    project = db.get(Project, project_id)
    if project is None:
        return 0
    return int((project.context_revisions or {}).get("customer_input", 0) or 0)


# ---- 1. evidence gone: source orphans --------------------------------------


def source_orphan_requirements(db: Session, project_id: str) -> list[Requirement]:
    """Requirements whose declared source input no longer exists.

    Gated by the clock so a human can resolve it: the row must not have been
    re-verified since the material mutation that removed its evidence. Both the
    deletion (``delete_input`` touches the clock) and every human edit / confirm
    (``update_requirement`` re-stamps the row) move through the same clock, so
    ``row.freshness_epoch <= material_epoch`` is exactly "not re-confirmed since
    the source disappeared". A row the human re-confirms is stamped with a later
    clock value and stops being an orphan — otherwise a confirmed requirement
    would stay flagged forever with no way to clear it.
    """
    live = _live_input_ids(db, project_id)
    material_epoch = _material_epoch(db, project_id)
    orphans = []
    for row in db.scalars(
        select(Requirement)
        .where(Requirement.project_id == project_id)
        .order_by(Requirement.code.asc())
    ):
        if not row.source_id:
            continue  # manual / unlinked row — not provable, leave alone
        if row.source_id in live:
            continue
        if row.freshness_epoch > material_epoch:
            continue  # re-verified after the source disappeared (human decision)
        orphans.append(row)
    return orphans


def source_orphan_risks(db: Session, project_id: str) -> list[Risk]:
    """Rule-derived risks whose triggering material is no longer present.

    A risk rule fires on the *presence* of keywords, so the material that
    entailed this row must have been removed or rewritten for the rule to stop
    firing — and that mutation is what the clock gate below dates.
    """
    corpus = "\n".join(item.content for item in _live_inputs(db, project_id))
    entailed = risk_rules_entailed_by(corpus)
    material_epoch = _material_epoch(db, project_id)
    orphans = []
    for row in db.scalars(
        select(Risk)
        .where(Risk.project_id == project_id)
        .order_by(Risk.created_at.asc())
    ):
        if row.title not in _RISK_TEMPLATE_TITLES:
            continue  # human- or LLM-authored title — not provable, leave alone
        if row.title in entailed:
            continue
        if row.freshness_epoch > material_epoch:
            continue  # re-verified after the source disappeared (human decision)
        orphans.append(row)
    return orphans


# ---- 2. evidence revised: no longer supports the row -----------------------


def requirement_evidence(row: Requirement) -> str:
    """The material sentence this row claims to come from.

    ``source_quote`` first (the rule engine stores the sentence there, the LLM
    path stores the quoted source text), then ``title`` as the rule-engine
    fallback. Empty for rows that declare no evidence at all.
    """
    return (row.source_quote or row.title or "").strip()


def _revising_input(
    evidence: str,
    source: CustomerInput,
    live: dict[str, CustomerInput],
) -> CustomerInput | None:
    """Newer live material that states a different value for the same dimension.

    "Same dimension" uses the existing clarification vocabulary; "different
    value" means the other material carries a numeric literal the claim does not.
    The direction is deliberate: only material *newer than this row's own
    source* can revise it, so a correction flags the superseded row without also
    flagging the row derived from the correcting text. Comparing whole inputs
    rather than single sentences is coarse on purpose — if the material talks
    about the dimension with a different figure, a deterministic layer cannot
    tell which figure is current, and that is precisely a human question.
    """
    dims = extraction.dimensions_in(evidence)
    if not dims:
        return None
    numbers = extraction.numbers_in(evidence)
    if not numbers:
        return None
    for item in live.values():
        if item.id == source.id:
            continue
        if item.updated_at is None or source.updated_at is None:
            continue
        if item.updated_at <= source.updated_at:
            continue  # older material cannot revise newer material
        if not (extraction.dimensions_in(item.content) & dims):
            continue
        if extraction.numbers_in(item.content) - numbers:
            return item
    return None


def _requirement_findings(db: Session, project_id: str) -> dict[str, dict]:
    """``{row_id: finding}`` for requirements the current material contradicts.

    ``kind`` is ``no_longer_supported`` (the sentence that carried the claim is
    gone from its own source) or ``revised`` (a newer input states another value
    for the same dimension).
    """
    findings: dict[str, dict] = {}
    material_epoch = _material_epoch(db, project_id)
    if material_epoch <= 0:
        return findings  # no recorded mutation → nothing datable (pre-clock data)
    live = _live_input_map(db, project_id)
    for row in db.scalars(
        select(Requirement)
        .where(Requirement.project_id == project_id)
        .order_by(Requirement.code.asc())
    ):
        if not row.source_id:
            continue  # no provable link
        source = live.get(row.source_id)
        if source is None:
            continue  # source missing → the orphan rule owns this row
        evidence = requirement_evidence(row)
        if not evidence:
            continue
        rule_derived = row.source_type == "customer_input"
        still_quoted = normalize_text(evidence) in normalize_text(source.content)
        if not rule_derived and not still_quoted:
            continue  # model paraphrase — not provable, leave alone
        if row.freshness_epoch > material_epoch:
            continue  # re-verified after the mutation (human decision)
        if not still_quoted:
            findings[row.id] = {
                "row": row,
                "kind": "no_longer_supported",
                "reason": _REVISED_REASON,
                "detail": evidence[:120],
            }
            continue
        revising = _revising_input(evidence, source, live)
        if revising is not None:
            findings[row.id] = {
                "row": row,
                "kind": "revised",
                "reason": _REVISED_REASON,
                "detail": revising.content.strip()[:120],
            }
    return findings


def _clarification_findings(db: Session, project_id: str) -> dict[str, dict]:
    """``{row_id: finding}`` for open template questions the material answered.

    Clarification templates fire on the **absence** of a dimension, so a
    *deletion* can only ever make more questions warranted — which is why the
    previous round judged nothing here. An *addition* is the opposite direction:
    new material can close the gap a question was asked about, and the question
    then stops being warranted. Both directions are read off the same predicate
    (``extraction.clarification_dimensions_covered``), so the generator and this
    reconciliation cannot disagree about the same corpus.
    """
    findings: dict[str, dict] = {}
    material_epoch = _material_epoch(db, project_id)
    if material_epoch <= 0:
        return findings
    corpus = "\n".join(item.content for item in _live_inputs(db, project_id))
    if not corpus:
        return findings
    covered = extraction.clarification_dimensions_covered(corpus)
    if not covered:
        return findings
    for row in db.scalars(
        select(Clarification)
        .where(Clarification.project_id == project_id)
        .order_by(Clarification.created_at.asc())
    ):
        if row.status != "open":
            continue  # answered/closed is a human decision — never judged
        key = extraction.clarification_template_key_of(row.question)
        if key is None:
            continue  # human-authored question — no provenance, never guessed at
        if key not in covered:
            continue  # the gap is still open, the question is still warranted
        if row.freshness_epoch > material_epoch:
            continue  # re-verified after the mutation (human decision)
        findings[row.id] = {
            "row": row,
            "kind": "answered_by_material",
            "reason": _ANSWERED_REASON,
            "detail": key,
        }
    return findings


# ---- 3. what a re-run may restamp ------------------------------------------


def unvalidated_row_ids(db: Session, project_id: str, module: str) -> frozenset[str]:
    """Ids whose evidence the current material no longer supports."""
    if module == "requirement":
        ids = {row.id for row in source_orphan_requirements(db, project_id)}
        ids |= set(_requirement_findings(db, project_id))
        return frozenset(ids)
    if module == "risk":
        return frozenset(row.id for row in source_orphan_risks(db, project_id))
    if module == "clarification":
        return frozenset(_clarification_findings(db, project_id))
    return frozenset()


def validated_row_ids(db: Session, project_id: str, module: str) -> frozenset[str]:
    """The rows a ``module`` extraction run may advance ``freshness_epoch`` for.

    An explicit positive set: everything except the rows the current material no
    longer supports. Rows that cannot be judged (no provable evidence link,
    human-authored) are included — "unprovable" means "leave unchanged", which
    is what keeps a normally stale project recoverable by a plain re-run.
    """
    model: Any = _MODEL_BY_MODULE.get(module)
    if model is None:
        return frozenset()
    all_ids: set[str] = set(
        db.scalars(select(model.id).where(model.project_id == project_id))
    )
    return frozenset(all_ids - unvalidated_row_ids(db, project_id, module))


# ---- export -----------------------------------------------------------------


def _entry(
    module: str,
    row,
    ref: str,
    *,
    kind: str,
    reason: str,
    action: str,
    detail: str | None = None,
) -> dict:
    entry = {
        "module": module,
        "module_label": MODULE_LABELS.get(module, module),
        "id": row.id,
        "ref": ref,
        "status": row.status,
        "human_decided": row.status in _HUMAN_DECIDED_STATUSES.get(module, frozenset()),
        "kind": kind,
        "reason": reason,
        "action": action,
    }
    if detail:
        entry["detail"] = detail
    return entry


def describe_orphans(db: Session, project_id: str) -> list[dict]:
    """Needs-review detail for artifacts whose source disappeared (read-only)."""
    entries = [
        _entry(
            "requirement",
            row,
            row.code,
            kind="source_missing",
            reason=_MISSING_REASON,
            action=(
                "已人工确认（该人工结论不会被自动删除）：请复核后重新确认，或删除本条"
                if row.status in _HUMAN_DECIDED_STATUSES["requirement"]
                else "请复核：补充依据材料，或删除本条"
            ),
        )
        for row in source_orphan_requirements(db, project_id)
    ]
    entries += [
        _entry(
            "risk",
            row,
            row.title,
            kind="source_missing",
            reason=_MISSING_REASON,
            action=(
                "已人工确认（该人工结论不会被自动删除）：请复核后重新确认，或删除本条"
                if row.status in _HUMAN_DECIDED_STATUSES["risk"]
                else "请复核：补充依据材料，或删除本条"
            ),
        )
        for row in source_orphan_risks(db, project_id)
    ]
    return entries


def describe_unvalidated(db: Session, project_id: str) -> list[dict]:
    """Needs-review detail for artifacts the current material contradicts.

    Read-only. Sits next to ``describe_orphans``: both answer "which rows must
    not be presented as current", one for a broken link, one for a link that no
    longer says the same thing.
    """
    entries = [
        _entry(
            "requirement",
            finding["row"],
            finding["row"].code,
            kind=str(finding["kind"]),
            reason=str(finding["reason"]),
            action="请复核：按当前材料更新本条，或删除本条",
            detail=finding.get("detail"),
        )
        for finding in _requirement_findings(db, project_id).values()
    ]
    entries += [
        _entry(
            "clarification",
            finding["row"],
            finding["row"].question[:40],
            kind=str(finding["kind"]),
            reason=str(finding["reason"]),
            action="请复核：关闭该问题（材料已作答），或在材料中补足该维度",
            detail=finding.get("detail"),
        )
        for finding in _clarification_findings(db, project_id).values()
    ]
    return entries


__all__ = [
    "describe_orphans",
    "describe_unvalidated",
    "requirement_evidence",
    "source_orphan_requirements",
    "source_orphan_risks",
    "unvalidated_row_ids",
    "validated_row_ids",
]
