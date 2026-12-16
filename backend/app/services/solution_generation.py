"""B2-R4 / D-02 + D-04 + IC-02: generation lifecycle and batched processing.

Transaction model (D-04)
------------------------
* A generation attempt row is written in its own short transaction (audit).
* B2-R4-F-06: the grouped runner currently executes **safely serially** —
  one batch at a time, and each batch writes its intake + audit rows in its
  OWN short transaction (AgentRun row, wire rows, `RequirementBatchIntake`
  rows, the incremental `batch_run_ids` update). There is NO shared long
  transaction across batches, so a failing batch can never pollute the
  transactions of another batch, and the audit rows of a failed batch are
  preserved while being structurally unreachable for any proof
  (`generation.status != 'succeeded'`).
* Provider calls happen BEFORE any DB write of that batch inside
  `BaseAgent.run_llm` (the AgentRun row is committed only after the provider
  returned), so no database lock is held across the provider call. The short
  row lock in the Solution agent is taken only in the brief persistence
  phase, never during the LLM call.
* The FINAL result — blueprint upsert, component writes, ledger disposition
  backfill, integrity record and `generation.status='succeeded'` — is ONE
  atomic transaction. A partial success cannot exist: either the dispositions
  are all recorded or the generation stays failed, so a failed merge can never
  leave behind something that looks like a valid proof.

Concurrency (B2-R4-F-06, honest contract)
-----------------------------------------
True parallel batch execution is NOT implemented: the current grouped runner
serialises batches deliberately, because correctness and re-playable audit
outrank throughput for this pipeline. Real costs of serial execution: the
pipeline wall-clock time is the sum of every batch's provider latency (plus
one global synthesis batch), e.g. ~30 batches at ~40 s each ≈ 20 min for an
838-requirement project. `open_session()` exists as the building block for a
future concurrent runner; until that runner exists and passes real
concurrency-isolation tests, this module does NOT claim concurrent execution.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.provider_wire_audit import ProviderWireAudit
from app.models.requirement_ledger import (
    RequirementBatchIntake,
    RequirementCoverageLedger,
)
from app.models.solution_generation import SolutionGeneration
from app.services.intake_proof import (
    INTAKE_COMPACT,
    INTAKE_FULL,
    INTAKE_NONE,
    requirement_full_text,
    requirement_text_sha256,
    verify_intake,
)


def _uuid() -> str:
    return str(uuid.uuid4())


def requirements_fingerprint(requirements) -> str:
    """sha256 over the canonical requirement list.

    Two attempts over the same inputs share a fingerprint; ledger rows still
    belong to exactly one generation.
    """
    hasher = hashlib.sha256()
    for requirement in requirements:
        hasher.update(requirement.id.encode("utf-8"))
        hasher.update(b"|")
        hasher.update(requirement_full_text(requirement).encode("utf-8"))
        hasher.update(b"\n")
    return hasher.hexdigest()


def start_generation(db: Session, *, project_id: str, requirements,
                     snapshot_epoch: int, strategy: str = "grouped") -> SolutionGeneration:
    """Create the attempt row (own short transaction; audit-only)."""
    existing = db.execute(
        select(SolutionGeneration).where(SolutionGeneration.project_id == project_id)
    ).scalars().all()
    attempt_no = max((g.attempt_no for g in existing), default=0) + 1
    generation = SolutionGeneration(
        id=_uuid(),
        project_id=project_id,
        attempt_no=attempt_no,
        strategy=strategy,
        snapshot_epoch=snapshot_epoch,
        status="running",
        requirement_count=len(requirements),
        requirements_fingerprint=requirements_fingerprint(requirements),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(generation)
    db.commit()
    db.refresh(generation)
    return generation


def mark_failed(db: Session, generation: SolutionGeneration, detail: str) -> None:
    """Terminal failure. Rows written by this attempt stay as audit, but
    `status != 'succeeded'` makes them structurally unreachable for a proof."""
    generation.status = "failed"
    generation.status_detail = detail
    generation.updated_at = datetime.now(timezone.utc)
    db.add(generation)
    db.commit()


def mark_aborted_stale(db: Session, generation: SolutionGeneration, detail: str) -> None:
    generation.status = "aborted_stale"
    generation.status_detail = detail
    generation.updated_at = datetime.now(timezone.utc)
    db.add(generation)
    db.commit()


def wire_rows_for_run(db: Session, agent_run_id: str) -> list[ProviderWireAudit]:
    return list(
        db.execute(
            select(ProviderWireAudit).where(
                ProviderWireAudit.agent_run_id == agent_run_id
            ).order_by(ProviderWireAudit.created_at)
        ).scalars()
    )


def build_batch_context(requirements, *, header: str = "", source_references: bool = False) -> str:
    """Assemble a batch prompt body from requirement FULL text.

    Uses the same canonical rendering that `intake_proof` searches for, so the
    membership test compares like with like.
    """
    lines = [header] if header else []
    for requirement in requirements:
        line = requirement_full_text(requirement)
        if source_references:
            from app.services.requirement_sources import source_reference_line

            line += "\n" + source_reference_line(requirement)
        lines.append(line)
    return "\n\n".join(lines)


def record_batch_intake(db: Session, *, generation_id: str, project_id: str,
                        batch, agent_run_id: str | None, wire_rows,
                        batch_status: str) -> list[RequirementBatchIntake]:
    """Append one intake row per (batch, requirement) — IC-02.

    Nothing is updated: a requirement processed in both a domain batch and a
    critical batch gets two rows, each with its own wire evidence.
    """
    wire_ids = [row.id for row in wire_rows]
    rows: list[RequirementBatchIntake] = []
    for requirement in batch.requirements:
        canonical = requirement_full_text(requirement)
        mode, ok, truncated, verified = verify_intake(db, wire_ids, canonical)
        rows.append(
            RequirementBatchIntake(
                id=_uuid(),
                generation_id=generation_id,
                project_id=project_id,
                requirement_id=requirement.id,
                requirement_code=requirement.code,
                batch_id=batch.batch_id,
                batch_index=batch_index_of(batch),
                batch_kind=batch.kind,
                domain=batch.domain,
                intake_mode=mode,
                intake_sha256=requirement_text_sha256(canonical),
                intake_chars=len(canonical),
                intake_truncated=truncated,
                intake_wire_id=(verified[0] if verified else None),
                batch_run_id=agent_run_id,
                batch_status=batch_status,
                created_at=datetime.now(timezone.utc),
            )
        )
    for row in rows:
        db.add(row)
    db.commit()
    return rows


def batch_index_of(batch) -> int:
    """`batch_id` is "<prefix>-<n>"; keep the numeric tail for ordering."""
    tail = batch.batch_id.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def upsert_ledger_row(db: Session, *, generation_id: str, project_id: str,
                      requirement, domain: str) -> RequirementCoverageLedger:
    row = db.execute(
        select(RequirementCoverageLedger).where(
            RequirementCoverageLedger.generation_id == generation_id,
            RequirementCoverageLedger.requirement_id == requirement.id,
        )
    ).scalar_one_or_none()
    if row is None:
        row = RequirementCoverageLedger(
            id=_uuid(),
            generation_id=generation_id,
            project_id=project_id,
            requirement_id=requirement.id,
            requirement_code=requirement.code,
            domain=domain,
            priority=requirement.priority,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(row)
    return row


def apply_intake_to_ledger(db: Session, ledger_row: RequirementCoverageLedger,
                           intakes: list[RequirementBatchIntake],
                           wire_rows_by_id: dict[str, ProviderWireAudit]) -> None:
    """Fold per-batch intake rows into the single summary row (D-01).

    Best-of all participations wins for `intake_ok`, but ONLY a non-truncated
    verified participation counts — so a requirement can never be marked full
    on the strength of a request the system itself stamped as cut (IC-01).
    """
    usable = [i for i in intakes if i.intake_mode == INTAKE_FULL and not i.intake_truncated]
    if usable:
        best = max(usable, key=lambda i: i.intake_chars)
        ledger_row.intake_mode = INTAKE_FULL
        ledger_row.intake_ok = True
        ledger_row.intake_sha256 = best.intake_sha256
        ledger_row.intake_chars = best.intake_chars
        ledger_row.intake_truncated = False
        ledger_row.intake_wire_ids = [
            i.intake_wire_id for i in usable if i.intake_wire_id
        ]
    elif any(i.intake_mode == INTAKE_COMPACT for i in intakes):
        ledger_row.intake_mode = INTAKE_COMPACT
        ledger_row.intake_ok = False
        ledger_row.intake_truncated = any(i.intake_truncated for i in intakes)
        ledger_row.intake_wire_ids = [
            i.intake_wire_id for i in intakes if i.intake_wire_id
        ]
    else:
        # No verified carrying request at all -> unproven, never full.
        ledger_row.intake_mode = INTAKE_NONE
        ledger_row.intake_ok = False
        ledger_row.intake_wire_ids = []
    ledger_row.updated_at = datetime.now(timezone.utc)


def open_session():
    """A fresh Session for one concurrent batch (D-04).

    Callers MUST close it (use a context manager). Sharing a Session between
    concurrent batches is forbidden: Sessions are not thread/task safe and a
    shared one would merge independent batches into one transaction.
    """
    from app.core.database import SessionLocal

    return SessionLocal()


def budget() -> tuple[int, int]:
    settings = get_settings()
    return settings.solution_batch_token_budget, settings.solution_batch_max_requirements
