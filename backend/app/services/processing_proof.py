"""B2-R4 P0-01: deterministic Processing Proof.

Why this module exists
----------------------
The grouped runner used to stamp ``ledger.process_ok = True`` for every
requirement unconditionally. That is not a processing proof: a batch can
succeed while producing no components and no narrative, a requirement can be
auto-classified as a scored preference without the model ever addressing it,
and a disposition can be awarded automatically while the requirement never
appeared in any batch output.

Processing is therefore judged here from the **real provider outputs** and the
requirement's attribution to them — never from batch success alone, never from
full intake alone, never from the automatic disposition classifier.

A requirement is processed only when a REAL, SUCCESSFUL batch/synthesis run
that carried it produced SUBSTANTIVE content attributable to that requirement,
through one of two channels:

* component channel — an emitted component links the requirement (by its real
  UUID or its RQ code) AND the component carries substantive prose /
  capabilities, not an empty shell whose only content is the RQ codes;
* narrative channel — the run's narrative text names the requirement's code
  inside a substantive solution narrative (not a bare list of RQ codes).

A scored preference gets no special treatment: being non-mandatory does not
make "the model said nothing" count as processing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services.requirement_sources import SOURCE_REF_PREFIX

_SOURCE_REFERENCE = re.compile(r"(?:source_ref\s*[=:]\s*)?" + re.escape(SOURCE_REF_PREFIX) + r"[0-9a-f]{64}", re.IGNORECASE)

# An RQ code token ("RQ-0027"), in upper/lower case.
_RQ_CODE = re.compile(r"RQ[-\s]?\d{2,}", re.IGNORECASE)

# Template/boilerplate phrases that carry no per-requirement substance. They
# are stripped before measuring whether an output actually said anything.
_BOILERPLATE = (
    "覆盖本批次全部需求",
    "逐条承接如下",
    "本批次需求",
    "综合交付组件",
    "如下",
    "承接",
)

# Minimum residual (CJK/word) characters after stripping codes, boilerplate,
# whitespace and punctuation. Deliberately conservative so an empty shell or a
# code-only mention fails.
MIN_COMPONENT_SUBSTANCE = 24
# Local residual words required AROUND a code mention in narrative (the check
# is scoped to the line/window naming the requirement, not the whole document).
MIN_NARRATIVE_SUBSTANCE = 16
_NARRATIVE_WINDOW = 40


@dataclass
class RunOutput:
    """The real, provider-returned output of one batch/synthesis run."""

    run_id: str
    task: str
    components: list[dict] = field(default_factory=list)
    narrative_text: str = ""


def _residual_text(text: str) -> str:
    """Drop RQ codes, boilerplate, whitespace and punctuation; keep real words.

    Python `re` is Unicode-aware, so CJK ideographs are word characters and
    survive while punctuation/whitespace are removed.
    """
    cleaned = _RQ_CODE.sub(" ", _SOURCE_REFERENCE.sub(" ", text or ""))
    for phrase in _BOILERPLATE:
        cleaned = cleaned.replace(phrase, " ")
    # Keep word characters only (covers CJK under re.UNICODE).
    return "".join(re.findall(r"[\w]+", cleaned, flags=re.UNICODE))


def _is_substantive(text: str, minimum: int) -> bool:
    return len(_residual_text(text)) >= minimum


def _mention_is_substantive(narrative: str, code: str, minimum: int) -> bool:
    """Whether the text AROUND a code mention carries real, local content.

    Joins every line/window that mentions the code, strips ALL RQ codes, and
    requires enough residual words. A bare code list ("RQ-0001、RQ-0002")
    leaves nothing and fails even when the surrounding document is otherwise
    substantive — the real content must be ABOUT that requirement.
    """
    if not code or code not in (narrative or ""):
        return False
    windows: list[str] = []
    for line in (narrative.splitlines() or [narrative]):
        if code not in line:
            continue
        if len(line) <= 2 * _NARRATIVE_WINDOW + len(code) + 8:
            windows.append(line)
            continue
        start = 0
        while True:
            pos = line.find(code, start)
            if pos < 0:
                break
            windows.append(line[max(0, pos - _NARRATIVE_WINDOW):
                               pos + len(code) + _NARRATIVE_WINDOW])
            start = pos + len(code)
    return len(_residual_text("\n".join(windows))) >= minimum


def component_links_requirement(component: dict, requirement) -> bool:
    """Whether an emitted component links this requirement (UUID or RQ code)."""
    wanted = {str(requirement.id), str(getattr(requirement, "code", "") or "")}
    for raw in component.get("related_requirement_ids") or []:
        if str(raw) in wanted:
            return True
    return False


def _component_substance(component: dict) -> str:
    parts: list[str] = []
    for key in ("description", "responsibility", "purpose"):
        value = component.get(key)
        if value:
            parts.append(str(value))
    caps = component.get("capabilities") or []
    if isinstance(caps, list):
        parts.extend(str(c) for c in caps if c)
    elif caps:
        parts.append(str(caps))
    technology = component.get("technology")
    if technology:
        parts.append(str(technology))
    return "\n".join(parts)


def _substantive_components(output: RunOutput, requirement) -> list[str]:
    hits: list[str] = []
    for component in output.components:
        if not component_links_requirement(component, requirement):
            continue
        substance = _component_substance(component)
        if _is_substantive(substance, MIN_COMPONENT_SUBSTANCE):
            name = str(component.get("name") or "").strip() or "component"
            hits.append(f"{output.run_id}:{name}")
    return hits


def _narrative_evidence(output: RunOutput, requirement) -> dict | None:
    """Substantive narrative mention of the requirement code in this run."""
    code = str(getattr(requirement, "code", "") or "")
    if not code:
        return None
    # The mention must be surrounded by real, local solution content — naming
    # the code inside an otherwise empty/code-only line is not processing.
    if not _mention_is_substantive(output.narrative_text, code,
                                   MIN_NARRATIVE_SUBSTANCE):
        return None
    return {"run_id": output.run_id, "task": output.task}


def evaluate_requirement_processing(
    *,
    requirement,
    participant_run_ids: list[str],
    outputs_by_run: dict[str, RunOutput],
    synthesis_run_id: str | None,
    synthesis_eligible: bool = False,
) -> tuple[bool, dict]:
    """Decide whether ONE requirement was really processed.

    `participant_run_ids` are the successful provider runs that carried this
    requirement's full text (its verified FULL-intake participations — see
    C-03); the synthesis run is a global run and may also address the
    requirement in narrative.

    C-03: the synthesis run contributes processing evidence ONLY when
    ``synthesis_eligible`` — i.e. its global wire was independently verified
    AND this requirement has at least one trusted full-intake batch upstream —
    so a synthesis output always traces to a valid upstream complete
    processing batch, never merely to the run id existing on the generation.

    Returns ``(processed, evidence)``; `evidence` is persisted verbatim on the
    ledger row (`process_evidence`) so the decision is replayable/auditable.
    """
    candidate_ids = [rid for rid in participant_run_ids if rid in outputs_by_run]
    if synthesis_run_id and synthesis_run_id in outputs_by_run and synthesis_eligible:
        candidate_ids.append(synthesis_run_id)
    # De-duplicate while preserving order.
    candidate_ids = list(dict.fromkeys(candidate_ids))

    component_evidence: list[str] = []
    narrative_evidence: list[dict] = []
    for run_id in candidate_ids:
        output = outputs_by_run[run_id]
        component_evidence.extend(_substantive_components(output, requirement))
        narrative = _narrative_evidence(output, requirement)
        if narrative is not None:
            narrative_evidence.append(narrative)

    reasons: list[str] = []
    if not candidate_ids:
        reasons.append("requirement has no successful batch/synthesis output to attribute")
    if not component_evidence and not narrative_evidence:
        if candidate_ids:
            reasons.append(
                "no substantive component or narrative output addresses this "
                "requirement (empty output or RQ-code-only mention)"
            )

    processed = bool(component_evidence or narrative_evidence)
    evidence = {
        "processed": processed,
        "component_evidence": component_evidence,
        "narrative_evidence": narrative_evidence,
        "participant_run_ids": participant_run_ids,
        "reasons": reasons,
    }
    return processed, evidence


def substantive_digest(data: dict) -> str:
    """Extract substantive digest prose from a context-digest provider output."""
    for key in ("digest", "summary", "narrative"):
        value = data.get(key)
        if value and str(value).strip():
            return str(value).strip()
    parts: list[str] = []
    for key in ("constraints", "key_constraints", "key_facts", "risks", "points"):
        value = data.get(key)
        if isinstance(value, list):
            parts.extend(str(item) for item in value if item)
        elif value:
            parts.append(str(value))
    return "\n".join(parts).strip()
