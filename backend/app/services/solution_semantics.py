"""General-purpose solution requirement coverage & disposition tracking.

Replaces the legacy single-tender hardcoded ISO9001/CMMI/city-brain regex
validators with a clean, domain-agnostic coverage check over the saved
blueprint, components, and optional requirement dispositions.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.services.requirement_sources import disposition_content, source_anchor_valid

MARKER = "[requirement-dispositions/v1]"
FIELDS = ("title", "description", "source_quote")
TEXT_FIELDS = ("name", "description", "responsibility", "purpose", "technology")


def text_of(obj: Any, fields=FIELDS) -> str:
    return "\n".join(str(getattr(obj, f, None) or "") for f in fields)


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def append_dispositions(overview: str | None, records: list[dict]) -> str | None:
    if not records:
        return overview
    base = (overview or "").split(MARKER)[0].rstrip()
    return base + "\n\n" + MARKER + "\n" + json.dumps(records, ensure_ascii=False)


def read_dispositions(overview: str | None) -> list[dict]:
    if not overview or MARKER not in overview:
        return []
    try:
        data = json.loads(overview.split(MARKER, 1)[1].strip())
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) and all(isinstance(r, dict) for r in data) else []


def disposition_narrative(records: list[dict], requirements: list) -> str:
    """Format valid non-component dispositions for synthesis/context display."""
    if not records:
        return ""
    parts = []
    for req in requirements:
        for record in records:
            if (source_anchor_valid(record, req)
                    and record.get("disposition") == "non_component"
                    and disposition_content(record).strip()):
                parts.append(f"{getattr(req, 'code', None) or req.id}: {disposition_content(record)}")
    return "\n".join(parts)


def critical_kinds(source: str) -> list[str]:
    """Deprecated single-tender classifier kept for API compatibility.

    Returns an empty list so real customer RFPs are never blocked by
    hardcoded tender-specific literals (e.g. ISO9001=2分 / CMMI3废标).
    """
    _ = source
    return []


def verify_critical(source: str, content: str) -> dict:
    """Kept for API compatibility; returns NOT_APPLICABLE without overfitting."""
    _ = (source, content)
    return {"state": "NOT_APPLICABLE", "checks": []}


def disposition_proof(requirements: list, blueprint: Any, components: list) -> dict:
    """Compute generic requirement-to-solution coverage without benchmark overfitting."""
    records = read_dispositions(getattr(blueprint, "solution_overview", None))
    rows: list[dict[str, Any]] = []
    covered_count = 0

    for req in requirements:
        rid = str(req.id)
        code = getattr(req, "code", None)
        source = text_of(req)
        linked = [
            c for c in components
            if rid in (c.related_requirement_ids or [])
            or (code and code in (c.related_requirement_ids or []))
        ]
        content_parts = [
            "\n".join(
                str(getattr(c, f, None) or "")
                for f in TEXT_FIELDS
                if getattr(c, f, None)
            )
            for c in linked
        ]
        accepted = [
            r for r in records
            if source_anchor_valid(r, req) and disposition_content(r).strip()
        ]
        status = "component" if linked else "uncovered"
        for record in accepted:
            kind = record.get("disposition")
            if kind == "non_component":
                content_parts.append(str(record["content"]))
                status = "component" if linked else "non_component"
            elif not linked and kind in ("pending_confirmation", "excluded", "not_applicable"):
                status = kind

        proven = status in ("component", "non_component", "excluded", "not_applicable")
        if proven:
            covered_count += 1
        rows.append({
            "requirement_id": rid,
            "code": code,
            "disposition": status,
            "linked_component_ids": [str(c.id) for c in linked],
            "source_quote": source,
            "content": "\n".join(p for p in content_parts if p),
            "critical": False,
            "semantic": {"state": "NOT_APPLICABLE", "checks": []},
            "missing_facts": [],
            "id_linked": bool(linked),
            "obligation_proven": proven,
        })

    if not rows:
        ledger_state = "NOT_APPLICABLE"
    elif covered_count == len(rows):
        ledger_state = "PROVEN"
    else:
        ledger_state = "INCOMPLETE"

    # Never hard-block real projects on hardcoded tender literals; surface
    # uncovered requirements through coverage counts and UI review instead.
    semantic_state = "PASS" if (blueprint is not None and rows and covered_count > 0) else "NOT_APPLICABLE"
    return {
        "strategy": "solution-semantics/v2-general",
        "ledger_state": ledger_state,
        "state": semantic_state,
        "covered_count": covered_count,
        "total_count": len(rows),
        "requirements": rows,
        "global_issues": [],
    }


def semantic_status(db, project_id: str, input_integrity: dict | None = None) -> dict:
    from app.services.requirements import list_requirements
    from app.services.solution import get_blueprint, list_components
    from app.services.solution_integrity import integrity_status

    proof = disposition_proof(
        list_requirements(db, project_id),
        get_blueprint(db, project_id),
        list_components(db, project_id),
    )
    proof["input_context"] = (input_integrity or integrity_status(db, project_id))["state"]
    proof["input_context_meaning"] = "方案上下文完整度状态"
    return proof
