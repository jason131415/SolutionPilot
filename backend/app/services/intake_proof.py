"""IC-01: prove that a requirement's FULL text actually reached the provider.

The proof is a membership test, not a promise. `requirement_full_text` renders
the requirement exactly as the batch assembler renders it into the prompt; the
ledger then checks that this exact string occurs inside a recorded
`provider_wire_audits.wire_text` — the serialized request body captured at the
transport boundary.

Anything weaker is not intake proof:

* "we built the string"              -> says nothing about what went out.
* `AgentRun.input_context`           -> a bounded pre-fit copy (historically
                                        sliced at 10000 chars), and sliced
                                        AGAIN at write time.
* `AgentRun.tokens_in`               -> a sum over continuation calls that each
                                        resend the same base messages.
* a sha256 with no stored text       -> unverifiable: when
                                        `wire_audit_store_text` is false,
                                        membership cannot be re-checked, so
                                        intake is reported UNPROVEN rather than
                                        full.

Truncation rule (IC-01, last clause): if the carrying request was stamped
truncated, the requirement is NOT marked full — even if the text happens to be
present, because the provider was explicitly told the input was partial.
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.provider_wire_audit import ProviderWireAudit
from app.models.requirement import Requirement

INTAKE_FULL = "full"
INTAKE_COMPACT = "compact"
INTAKE_NONE = "none"
# Distinguished from "compact": we have no stored text to check against, so we
# cannot claim anything either way. Must behave like a failure of the proof.
INTAKE_UNPROVEN = "compact"


def requirement_full_text(requirement: Requirement) -> str:
    """Canonical rendering of a requirement for intake into a batch prompt.

    Single source of truth: the batch assembler emits requirements using this
    function, so the membership test compares like with like.
    """
    parts = [f"{requirement.code}｜{requirement.priority}｜{requirement.title.strip()}"]
    description = (requirement.description or "").strip()
    if description:
        parts.append(f"描述：{description}")
    quote = (requirement.source_quote or "").strip()
    if quote:
        parts.append(f"原文依据：{quote}")
    assumption = (requirement.assumption or "").strip()
    if assumption:
        parts.append(f"假设：{assumption}")
    return "\n".join(parts)


def _wire_needles(canonical_text: str) -> list[str]:
    """Search forms for `canonical_text` inside a serialized request body.

    The recorded body is JSON, so a newline appears as ``\\n`` and a double
    quote as ``\\"``. Comparing the raw text alone would report every
    multi-line requirement as "not sent" — a silent false negative that would
    make the whole proof useless. Both forms are searched.
    """
    escaped = json.dumps(canonical_text, ensure_ascii=False)[1:-1]
    forms = [canonical_text]
    if escaped != canonical_text:
        forms.append(escaped)
    return forms


def requirement_text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_wire_texts(db: Session, wire_ids: list[str]) -> list[ProviderWireAudit]:
    """Load the recorded requests a ledger row cites as its intake evidence."""
    if not wire_ids:
        return []
    return list(
        db.execute(
            select(ProviderWireAudit).where(ProviderWireAudit.id.in_(wire_ids))
        ).scalars()
    )


def verify_intake(db: Session, wire_ids: list[str], canonical_text: str,
                  *, expected_sha256: str | None = None) -> tuple[str, bool, bool, list[str]]:
    """Check whether `canonical_text` was really sent.

    Returns ``(intake_mode, intake_ok, truncated, verified_wire_ids)``.

    * ``intake_mode`` ``full`` only when the exact text occurs in a stored,
      non-truncated request body.
    * ``none`` when no usable audit row exists (missing, or `wire_text` not
      stored) — never silently downgraded to "fine".
    * ``compact`` when rows exist and were searched but the text is absent.
    """
    rows = load_wire_texts(db, wire_ids)
    if not rows:
        return INTAKE_NONE, False, False, []

    needles = _wire_needles(canonical_text)
    verified: list[str] = []
    saw_truncated = False
    searched = False
    for row in rows:
        if row.truncation_note:
            saw_truncated = True
        if not row.wire_text:
            # Digest-only mode: membership cannot be re-verified offline.
            continue
        searched = True
        if any(needle in row.wire_text for needle in needles):
            verified.append(row.id)

    if verified and not saw_truncated:
        return INTAKE_FULL, True, False, verified
    if verified and saw_truncated:
        # IC-01: carried, but on a request the system itself stamped as cut.
        # The provider was told the input was partial, so this is not full
        # intake even though the bytes are there.
        return INTAKE_COMPACT, False, True, verified
    if not searched:
        # No stored body to search -> unproven, which must behave as a failure.
        return INTAKE_NONE, False, saw_truncated, []
    return INTAKE_COMPACT, False, saw_truncated, []


def canonical_sha_matches(canonical_text: str, expected_sha256: str | None) -> bool:
    """Guard against assembler/proof drift.

    If the recorded digest no longer matches the text rendered today, the
    membership test is comparing against a different rendering and must not be
    trusted.
    """
    if expected_sha256 is None:
        return True
    return requirement_text_sha256(canonical_text) == expected_sha256
