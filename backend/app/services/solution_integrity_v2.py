"""B2-R4 / D-01 + D-03: the completeness proof, computed from the ledger.

What this proves — and what it does NOT
---------------------------------------
It proves **generation-source completeness**: every requirement was received in
full, the batch carrying it completed, and it ended up somewhere legitimate.

It does NOT prove that the solution is *semantically* right. "团队 ≥ 17 人" can
be fully received, fully processed and still be rendered wrong (Run 04 #30 wrote
an explicit SLA as "尚未明确"). That is a separate gate (Gate-Q) and must never
be substituted for this one, in either direction:

    source FULL + Gate-Q FAIL          -> not releasable
    Gate-Q looks fine + proof missing  -> NOT FULL (PARTIAL/UNKNOWN)

FULL conditions (all must hold)
-------------------------------
1. the generation exists and `status == 'succeeded'`;
2. a ledger row exists for every requirement of that generation;
3. Intake proven for every row (and never merely "truncated but present");
4. Processing OK for every row (its batch completed and merge carried it);
5. Disposition legal for every row — `orphaned` or NULL fails;
6. no unresolved conflicts;
7. no critical-set requirement was skipped (D-05);
8. no necessary context (customer input / clarifications / risks) was cut;
9. every critical-set requirement's stated facts reappeared in the solution —
   being linked by id is not carry-over (D-05).

B2-R4 Final Proof Contract (C-02 / C-03), on top of D-01/D-03:

* C-02 — the context completeness proof is NOT trusted from the persisted
  summary boolean alone. ``recompute_context_completeness`` re-derives it from
  the REAL ``solution_context_segments`` rows, their ACTUAL wire rows and the
  persisted generation (full chunk bytes on the wire, per-rollup child
  anchors+digests, independently verified synthesis wire). Any disagreement
  with the persisted summary is itself a reason for PARTIAL.
* C-03 — Processing Evidence candidates must bind to the CURRENT generation, a
  REAL AgentRun, a success status AND a trustworthy FULL-intake participation
  record for that requirement. A synthesis attribution is eligible only when
  its global wire is re-verified AND the requirement has a trusted full-intake
  batch upstream; a run id merely existing on the generation proves nothing.

Anything missing is reported as a reason string; nothing is inferred.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.requirement_ledger import RequirementBatchIntake, RequirementCoverageLedger
from app.models.solution_generation import SolutionGeneration
from app.services.intake_proof import INTAKE_FULL

FULL = "FULL"
PARTIAL = "PARTIAL"
UNKNOWN = "UNKNOWN"

LEGAL_DISPOSITIONS = {
    "component",
    "blueprint_narrative",
    "customer_constraint",
    "clarification",
    "compliance",
    "deferred_open",
    "scored_preference",
}

# Attempts that ended badly. Their rows survive as audit, but they must never
# be readable as a coverage number (D-02).
_TERMINAL_FAILURES = frozenset({"failed", "aborted_stale"})

_DIGEST_TASK_PREFIX = "solution-context-digest"
_ROLLUP_TASK_PREFIX = "solution-context-rollup"
_SYNTHESIS_TASK = "solution-synthesis"


def ledger_rows(db: Session, generation_id: str) -> list[RequirementCoverageLedger]:
    return list(
        db.execute(
            select(RequirementCoverageLedger).where(
                RequirementCoverageLedger.generation_id == generation_id
            )
        ).scalars()
    )


def _verify_segment_row(db: Session, row, *, chunk_text: str | None,
                        anchor: str) -> tuple[bool, str]:
    """C-02: re-verify ONE digest segment against its REAL wire row.

    The segment counts as processed only when its persisted status says so AND
    its persisted full chunk bytes are present (full normalized containment) on
    a non-truncated PURPOSE=initial wire request AND its stored digest is
    substantive. NULL ``chunk_text`` (pre-migration rows) fails closed.
    """
    from app.services import context_segmentation as cseg

    if getattr(row, "status", None) != "processed":
        return False, f"segment status={getattr(row, 'status', None)}"
    if not chunk_text:
        return False, "no persisted full chunk text (pre-C-02 row)"
    text, saw_row, truncated, parsed_rows = cseg.load_initial_message_texts(
        db, getattr(row, "agent_run_id", None)
    )
    if not saw_row:
        return False, "no wire audit row for the segment run"
    if truncated:
        return False, "segment wire stamped truncated by prompt fitting"
    if not text:
        return False, "segment wire body not stored"
    if not cseg._present_full(text, anchor):
        return False, "segment anchor missing from the actual wire request"
    if not cseg._present_full(text, chunk_text):
        return False, "full segment chunk is not present in the actual wire request"
    digest_text = str((row.digest or {}).get("digest", "") or "")
    if not cseg.is_substantive_digest(digest_text):
        return False, "segment digest not substantive"
    return True, ""


def _verify_rollup_row(db: Session, row,
                       child_blocks: list[tuple[str, str]]) -> tuple[bool, list[str]]:
    """C-02: re-verify ONE rollup row against its REAL wire row.

    The rollup counts as processed only when its persisted status says so AND
    its wire (non-truncated initial request) contains the rollup anchor, every
    child anchor and every child's FULL digest (read from the persisted child
    segment rows — never from the summary).
    """
    from app.services import context_segmentation as cseg

    reasons: list[str] = []
    if getattr(row, "status", None) != "processed":
        reasons.append(f"rollup status={getattr(row, 'status', None)}")
    text, saw_row, truncated, parsed_rows = cseg.load_initial_message_texts(
        db, getattr(row, "agent_run_id", None)
    )
    if not saw_row:
        reasons.append("no wire audit row for the rollup run")
    elif truncated:
        reasons.append("rollup wire stamped truncated by prompt fitting")
    elif not text:
        reasons.append("rollup wire body not stored")
    else:
        task = str(getattr(row, "task", "") or "")
        try:
            ridx = int(task.rsplit(":", 1)[-1])
        except (ValueError, IndexError):
            ridx = int(getattr(row, "section_index", 0) or 0)
        rollup_anchor = cseg.rollup_anchor(row.section, 0, ridx)
        if not cseg._present_full(text, rollup_anchor):
            reasons.append("rollup anchor missing from the actual wire request")
        missing_anchors = [
            a for a, _ in child_blocks if a and not cseg._present_full(text, a)
        ]
        if missing_anchors:
            reasons.append(
                f"rollup wire missing {len(missing_anchors)} child anchor(s)"
            )
        missing_digests = [
            a for a, digest in child_blocks
            if digest and not cseg._present_full(text, digest)
        ]
        if missing_digests:
            reasons.append(
                f"rollup wire missing {len(missing_digests)} child digest(s)"
            )
    return not reasons, reasons


def _verify_synthesis_from_db(db: Session, generation: SolutionGeneration,
                              *, digest_rows, rollup_rows) -> dict:
    """C-02: re-verify the synthesis run's ACTUAL wire from persisted rows.

    Rebuilds the final context anchors / conclusions (rollup conclusions
    replace their child digests exactly like the runner does) and the batch
    anchors from the real ``requirement_batch_intakes`` rows, then runs the
    standard synthesis wire check. Not applicable (no synthesis AgentRun) is
    reported without a reason so manually-seeded generations stay unaffected.
    """
    from app.models.agent_run import AgentRun
    from app.services import context_segmentation as cseg

    run_id = None
    for rid in (generation.batch_run_ids or []):
        run = db.get(AgentRun, rid)
        if run is not None and (run.task or "") == _SYNTHESIS_TASK:
            run_id = rid
            break

    empty: dict[str, object] = {
        "run_id": run_id, "wire_verified": False, "applicable": False,
        "truncated": False, "anchors_total": 0, "anchors_found": 0,
        "batch_anchors_total": 0, "batch_anchors_found": 0,
        "conclusions_total": 0, "conclusions_found": 0,
        "conclusions_scope": "full", "reasons": [],
    }
    if run_id is None:
        return empty

    sections: list[str] = []
    for row in list(digest_rows) + list(rollup_rows):
        if row.section not in sections:
            sections.append(row.section)

    anchors: list[str] = []
    conclusions: list[str] = []
    for section in sections:
        section_digests = [
            r for r in digest_rows
            if r.section == section and getattr(r, "status", None) == "processed"
        ]
        section_rollups = [
            r for r in rollup_rows
            if r.section == section and getattr(r, "status", None) == "processed"
        ]
        if section_rollups:
            for row in section_rollups:
                task = str(getattr(row, "task", "") or "")
                try:
                    ridx = int(task.rsplit(":", 1)[-1])
                except (ValueError, IndexError):
                    ridx = int(getattr(row, "section_index", 0) or 0)
                anchors.append(cseg.rollup_anchor(section, 0, ridx))
                conclusions.append(str((row.digest or {}).get("digest", "") or ""))
        else:
            for row in section_digests:
                anchors.append(cseg.segment_anchor(section, row.section_index))
                conclusions.append(str((row.digest or {}).get("digest", "") or ""))

    batch_ids = {
        str(i.batch_id)
        for i in db.execute(
            select(RequirementBatchIntake).where(
                RequirementBatchIntake.generation_id == generation.id
            )
        ).scalars()
    }
    batch_anchors = [cseg.batch_anchor(b) for b in sorted(batch_ids)]

    _verified, result = cseg.verify_synthesis_wire(
        db, run_id=run_id, anchors=anchors,
        conclusions=conclusions, batch_anchors=batch_anchors,
    )
    result["applicable"] = True
    return result


def recompute_context_completeness(db: Session, generation_id: str) -> dict:
    """C-02: independently re-derive the context completeness proof.

    The proof is computed from REAL persisted data only — the
    ``solution_context_segments`` rows, their ACTUAL wire rows and the
    persisted generation — never from ``generation.context_completeness``
    (which is used only to *compare* against). Any segment/rollup/synthesis
    gap or any disagreement with the persisted summary is a reason.

    Returns the same shape as ``context_completeness`` plus ``recomputed`` and
    ``per_segment`` verdicts.
    """
    from app.services import context_segmentation as cseg

    generation = db.get(SolutionGeneration, generation_id)
    if generation is None:
        return {"recomputed": True, "applicable": False, "complete": False,
                "planned_segments": 0, "processed_segments": 0,
                "sections": {}, "rollups": [], "synthesis": {},
                "reasons": [f"generation {generation_id} not found"],
                "per_segment": {}}

    segments = cseg.persisted_segments(db, generation_id)
    digest_rows = [
        s for s in segments if (s.task or "").startswith(_DIGEST_TASK_PREFIX)
    ]
    rollup_rows = [
        s for s in segments if (s.task or "").startswith(_ROLLUP_TASK_PREFIX)
    ]

    reasons: list[str] = []
    per_segment: dict[str, dict] = {}
    processed = 0
    planned = len(digest_rows)
    child_digests: dict[str, str] = {}
    for row in digest_rows:
        anchor = cseg.segment_anchor(row.section, row.section_index)
        child_digests[anchor] = str((row.digest or {}).get("digest", "") or "")
        verdict, why = _verify_segment_row(
            db, row, chunk_text=getattr(row, "chunk_text", None), anchor=anchor
        )
        per_segment[row.id] = {"verified": verdict, "reason": why}
        if verdict:
            processed += 1
        else:
            reasons.append(f"segment {anchor} fails re-verification: {why}")

    rollup_verdicts: list[dict] = []
    for row in rollup_rows:
        child_anchors = [
            str(c.get("child_anchor", "")) for c in (row.sources or [])
        ]
        child_blocks = [(a, child_digests.get(a, "")) for a in child_anchors]
        verdict, why_list = _verify_rollup_row(db, row, child_blocks)
        rollup_verdicts.append({
            "task": row.task, "verified": verdict, "reasons": why_list,
        })
        per_segment[row.id] = {"verified": verdict, "reason": "; ".join(why_list)}
        if not verdict:
            reasons.append(
                f"rollup {row.task} fails re-verification: "
                + ("; ".join(why_list) or "non-substantive rollup output")
            )

    synthesis = _verify_synthesis_from_db(
        db, generation, digest_rows=digest_rows, rollup_rows=rollup_rows
    )
    if synthesis.get("applicable") and not synthesis.get("wire_verified"):
        reasons.append(
            "re-verified synthesis wire incomplete: "
            + "; ".join(
                str(x) for x in list(synthesis.get("reasons") or [])[:4]
            )
        )

    section_stats: dict[str, dict] = {}
    for section in sorted({r.section for r in digest_rows}):
        section_rows = [r for r in digest_rows if r.section == section]
        section_ok = sum(
            1 for r in section_rows if per_segment.get(r.id, {}).get("verified")
        )
        section_stats[section] = {
            "planned": len(section_rows), "processed": section_ok,
        }

    segment_ok = (planned == 0) or (
        processed == planned
        and not [v for v in rollup_verdicts if not v.get("verified")]
    )
    synthesis_ok = (
        not bool(synthesis.get("applicable"))
        or bool(synthesis.get("wire_verified"))
    )
    complete = segment_ok and synthesis_ok
    return {
        "recomputed": True,
        "applicable": planned > 0 or bool(synthesis.get("applicable")),
        "complete": complete,
        "planned_segments": planned,
        "processed_segments": processed,
        "sections": section_stats,
        "rollups": rollup_verdicts,
        "synthesis": synthesis,
        "reasons": reasons,
        "per_segment": per_segment,
    }


def ledger_proof(db: Session, *, generation_id: str | None,
                 requirement_ids: list[str],
                 critical_requirement_ids: list[str] | None = None,
                 context_truncated: bool = False,
                 component_ids: set[str] | None = None,
                 context_completeness: dict | None = None) -> dict:
    """Deterministic, replayable proof. Same inputs -> same output.

    `requirement_ids` is the authoritative requirement set for THIS generation
    (captured at attempt start). A row for a requirement outside it cannot
    inflate the proof, and a requirement inside it without a row cannot be
    ignored.

    B2-R4-F-03: pass `component_ids` (the real persisted component ids of this
    project) to verify every `component` disposition actually resolves to an
    existing component. Without it the proof only trusts the recorded
    `disposition_ok` flag, which a caller may have stamped before the
    components existed; a dangling reference must never read as a legal
    disposition. The grouped runner's diagnostic call (before components are
    persisted) passes None on purpose.

    P0-01: `process_ok` is only trusted when the row also carries a consistent
    `process_evidence` record (substantive component/narrative attribution). A
    bare stamped True counts as `no_real_output` and blocks FULL.

    P0-02: the context completeness proof is read authoritatively from the
    persisted `solution_generations.context_completeness` row (segment coverage
    + synthesis wire verification); an explicit argument is cross-checked and a
    mismatch is itself a reason for PARTIAL.
    """
    critical = set(critical_requirement_ids or [])
    expected = set(requirement_ids)

    if not generation_id:
        return {
            "state": UNKNOWN,
            "reasons": ["no generation bound to this solution"],
            "counts": {},
        }

    generation = db.get(SolutionGeneration, generation_id)
    if generation is None:
        return {
            "state": UNKNOWN,
            "reasons": [f"generation {generation_id} not found"],
            "counts": {},
        }

    if generation.status in _TERMINAL_FAILURES:
        # D-02: a failed/aborted attempt contributes audit rows, never proof.
        # Not even a diagnostic count is emitted: reading numbers off a dead
        # attempt is how "817 of 838 covered" style claims get manufactured.
        return {
            "state": PARTIAL,
            "reasons": [
                f"generation {generation_id} status={generation.status} "
                "(only a succeeded attempt may back a proof)"
            ],
            "counts": {},
        }

    # A generation still `running` (the grouped runner returns before the
    # blueprint transaction commits `succeeded`) is NOT a failure: the rows are
    # already durable and must stay inspectable. Counts are emitted so a
    # caller can see *why* it is short, but the state is forced to PARTIAL and
    # the reason says so — a non-terminal attempt may never be published as
    # FULL, and D-04's atomicity (succeeded lands with the blueprint) is not
    # weakened by flipping the flag early.
    non_terminal = generation.status != "succeeded"

    # P0-02: authoritative context completeness (independent recomputation).
    persisted_completeness = getattr(generation, "context_completeness", None) or {}
    completeness_reasons: list[str] = []
    planned_segments = int(persisted_completeness.get("planned_segments", 0) or 0)
    # C-02: re-derive the completeness proof from REAL persisted segments +
    # their ACTUAL wire rows + the persisted generation, and cross-check it
    # against the summary. The summary boolean alone is never trusted; a
    # re-verified gap (or a mismatch with the summary) is a reason for PARTIAL.
    recomputed = recompute_context_completeness(db, generation_id)
    if recomputed.get("reasons"):
        completeness_reasons.extend(
            [str(r) for r in recomputed["reasons"]][:8]
        )
    elif recomputed.get("applicable") and not recomputed.get("complete"):
        completeness_reasons.append(
            "re-verified context segments/synthesis are not complete"
        )
    if (
        recomputed.get("applicable")
        and persisted_completeness.get("complete")
        and not recomputed.get("complete")
    ):
        completeness_reasons.append(
            "persisted context completeness summary claims complete but "
            "re-verified segments disagree"
        )
    if planned_segments and int(recomputed.get("planned_segments", 0)) != planned_segments:
        completeness_reasons.append(
            f"persisted summary counts {planned_segments} planned segments but "
            f"only {int(recomputed.get('planned_segments', 0))} re-verified from rows"
        )
    if planned_segments:
        processed_segments = int(
            persisted_completeness.get("processed_segments", 0) or 0
        )
        if not persisted_completeness.get("complete"):
            completeness_reasons.append(
                f"business context processing incomplete "
                f"({processed_segments}/{planned_segments} segments proven)"
            )
        elif processed_segments != planned_segments:
            completeness_reasons.append(
                f"context segment coverage {processed_segments}/{planned_segments}"
            )
        synthesis = persisted_completeness.get("synthesis") or {}
        if not synthesis.get("wire_verified"):
            wire_reasons = synthesis.get("reasons") or ["no synthesis wire proof"]
            completeness_reasons.append(
                "final synthesis request not independently wire-verified: "
                + "; ".join(str(x) for x in list(wire_reasons)[:3])
            )
    if context_completeness is not None and context_completeness != persisted_completeness:
        completeness_reasons.append(
            "in-memory context completeness proof disagrees with the persisted row"
        )
    effective_truncated = bool(
        context_truncated or getattr(generation, "context_truncated", False)
    )

    rows = ledger_rows(db, generation_id)
    by_requirement = {row.requirement_id: row for row in rows}

    missing = sorted(expected - set(by_requirement))
    extra = sorted(set(by_requirement) - expected)

    no_intake = sorted(
        r.requirement_id for r in rows
        if r.requirement_id in expected and (not r.intake_ok or r.intake_truncated)
    )

    # C-03: Processing Evidence candidates must bind to the CURRENT generation,
    # a REAL AgentRun, a success status AND a trustworthy FULL-intake
    # participation record for this requirement. Preload the per-requirement
    # trusted run ids and the synthesis run from the DB — never from string
    # ids floating in the evidence record.
    trusted_by_requirement: dict[str, set[str]] = {}
    for intake in db.execute(
        select(RequirementBatchIntake).where(
            RequirementBatchIntake.generation_id == generation_id
        )
    ).scalars():
        if (
            intake.batch_run_id
            and (intake.batch_status or "") == "success"
            and intake.intake_mode == INTAKE_FULL
            and not intake.intake_truncated
        ):
            trusted_by_requirement.setdefault(intake.requirement_id, set()).add(
                intake.batch_run_id
            )
    from app.models.agent_run import AgentRun

    synthesis_run_id: str | None = None
    for rid in (generation.batch_run_ids or []):
        run = db.get(AgentRun, rid)
        if run is not None and (run.task or "") == _SYNTHESIS_TASK:
            synthesis_run_id = rid
            break
    synthesis_wire_verified = bool(
        (recomputed.get("synthesis") or {}).get("wire_verified")
    )

    def _has_real_output_evidence(row) -> bool:
        evidence = getattr(row, "process_evidence", None) or {}
        if not evidence.get("processed"):
            return False
        trusted = trusted_by_requirement.get(row.requirement_id, set())
        # C-03: the synthesis attribution counts only when its global wire is
        # re-verified AND this requirement has a trusted full-intake batch — a
        # synthesis output must trace to a valid upstream complete batch.
        synthesis_eligible = (
            synthesis_run_id is not None and synthesis_wire_verified and bool(trusted)
        )
        component_hits = [
            str(item) for item in (evidence.get("component_evidence") or [])
            if str(item).split(":", 1)[0] in trusted
        ]
        narrative_hits = [
            item for item in (evidence.get("narrative_evidence") or [])
            if isinstance(item, dict)
            and (
                str(item.get("run_id") or "") in trusted
                or (
                    str(item.get("run_id") or "") == synthesis_run_id
                    and synthesis_eligible
                )
            )
        ]
        return bool(component_hits or narrative_hits)

    # P0-01: not processed when process_ok is false OR it lacks consistent
    # substantive-output attribution. `no_real_output` is the stamped-but-
    # unproven subset called out explicitly.
    no_process = sorted(
        r.requirement_id for r in rows
        if r.requirement_id in expected
        and (not r.process_ok or not _has_real_output_evidence(r))
    )
    no_real_output = sorted(
        r.requirement_id for r in rows
        if r.requirement_id in expected
        and r.process_ok and not _has_real_output_evidence(r)
    )
    orphaned = sorted(
        r.requirement_id for r in rows
        if r.requirement_id in expected and (
            r.disposition is None
            or r.disposition == "orphaned"
            or not r.disposition_ok
        )
    )
    dangling = sorted(
        r.requirement_id for r in rows
        if r.requirement_id in expected
        and r.disposition == "component"
        and component_ids is not None
        and (r.disposition_ref or "") not in component_ids
    )
    unresolved = sorted(
        r.requirement_id for r in rows
        if r.requirement_id in expected and r.conflict_state == "unresolved"
    )
    missing_evidence = sorted(
        r.requirement_id for r in rows
        if r.requirement_id in expected
        and r.conflict_state == "resolved"
        and not (r.conflict_evidence or "").strip()
    )
    critical_missing = sorted(
        rid for rid in critical
        if rid in expected and (
            rid not in by_requirement
            or not by_requirement[rid].intake_ok
            or not by_requirement[rid].disposition_ok
        )
    )
    # D-05: carry-over is mandatory for the critical set. NULL is not a pass —
    # an unevaluated critical requirement is indistinguishable from a skipped
    # one, and Run 04 #30 ("团队不少于 17 人" written as 尚未明确) was exactly a
    # linked requirement whose facts never reached the document.
    carryover_missing = sorted(
        r.requirement_id for r in rows
        if r.requirement_id in critical and r.carryover_ok is not True
    )

    reasons: list[str] = []
    if missing:
        reasons.append(f"{len(missing)} requirement(s) have no ledger row")
    if extra:
        reasons.append(
            f"{len(extra)} ledger row(s) for requirements outside this generation"
        )
    if no_intake:
        reasons.append(f"{len(no_intake)} requirement(s) without proven full intake")
    if no_process:
        reasons.append(f"{len(no_process)} requirement(s) not processed to completion")
    if no_real_output:
        reasons.append(
            f"{len(no_real_output)} requirement(s) stamped processed without a "
            "real substantive output attribution"
        )
    if orphaned:
        reasons.append(f"{len(orphaned)} requirement(s) without a legal disposition")
    if dangling:
        reasons.append(
            f"{len(dangling)} requirement(s) with a dangling component "
            "disposition reference (ref does not resolve to a persisted component)"
        )
    if unresolved:
        reasons.append(f"{len(unresolved)} requirement(s) with unresolved conflicts")
    if missing_evidence:
        reasons.append(
            f"{len(missing_evidence)} resolved conflict(s) without recorded evidence"
        )
    if critical_missing:
        reasons.append(
            f"{len(critical_missing)} critical requirement(s) not verified "
            "(critical set must never be silently reduced)"
        )
    if carryover_missing:
        reasons.append(
            f"{len(carryover_missing)} critical requirement(s) whose stated "
            "facts did not reappear in the solution (linkage is not carry-over)"
        )
    if effective_truncated:
        reasons.append(
            "necessary context (customer input / clarifications / risks) was "
            "truncated — requirement coverage alone cannot override it"
        )
    for completeness_reason in completeness_reasons:
        reasons.append(completeness_reason)
    if non_terminal:
        reasons.append(
            f"generation {generation_id} status={generation.status} (not a "
            "succeeded attempt — diagnostic only, must not be published as FULL)"
        )

    state = FULL if not reasons else PARTIAL
    return {
        "state": state,
        "reasons": reasons,
        "counts": {
            "expected": len(expected),
            "rows": len(rows),
            "missing": len(missing),
            "extra": len(extra),
            "no_intake": len(no_intake),
            "no_process": len(no_process),
            "no_real_output": len(no_real_output),
            "orphaned": len(orphaned),
            "dangling": len(dangling),
            "unresolved": len(unresolved),
            "resolved_without_evidence": len(missing_evidence),
            "critical_missing": len(critical_missing),
            "carryover_missing": len(carryover_missing),
            "context_truncated": bool(effective_truncated),
        },
        "details": {
            "missing": missing,
            "extra": extra,
            "no_intake": no_intake,
            "no_process": no_process,
            "no_real_output": no_real_output,
            "orphaned": orphaned,
            "dangling": dangling,
            "unresolved": unresolved,
            "critical_missing": critical_missing,
            "carryover_missing": carryover_missing,
        },
        "context_completeness": persisted_completeness,
        "recomputed_context_completeness": {
            "complete": bool(recomputed.get("complete")),
            "applicable": bool(recomputed.get("applicable")),
            "planned_segments": int(recomputed.get("planned_segments", 0) or 0),
            "processed_segments": int(recomputed.get("processed_segments", 0) or 0),
            "synthesis_wire_verified": bool(
                (recomputed.get("synthesis") or {}).get("wire_verified")
            ),
            "reasons": [str(r) for r in recomputed.get("reasons") or []],
        },
        "generation_id": generation_id,
        "generation_status": generation.status,
        # False while the attempt has not reached a terminal success. Callers
        # must not surface a FULL claim from a proof with `terminal=False`.
        "terminal": not non_terminal,
    }
