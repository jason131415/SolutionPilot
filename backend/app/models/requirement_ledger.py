"""B2-R4 / D-01 + D-03 + IC-02: requirement coverage ledger and per-batch intake.

Two tables on purpose
---------------------
`solution_requirement_ledger`
    One row per (generation, requirement). This is the *summary* a proof reads.
    It is UNIQUE on (generation_id, requirement_id) so a proof cannot be
    inflated by duplicate rows.

`requirement_batch_intakes`
    Append-only, one row per (generation, batch, requirement). A requirement
    that legitimately participates in BOTH an ordinary domain batch and a
    critical-verification batch must keep **both** records: its intake text,
    result, provenance and hash are per-batch facts. Collapsing them into the
    summary row with "last writer wins" is precisely what IC-02 forbids — it
    would destroy the evidence that the critical batch ever ran, and UNIQUE
    constraints on the summary must never be used to overwrite history.

Three independent proofs (D-01)
-------------------------------
Intake      — did the requirement's *full* text reach a provider call?
              Evidence: `intake_wire_ids` -> `provider_wire_audits`, whose
              `wire_text` is the serialized request body. Verified by exact
              substring membership of the canonical requirement text, not by
              "we assembled it".
Processing  — did the batch that carried it finish, and can its output be
              attributed back to the requirement?
Final Disposition — where did the requirement end up after merge?

All three must hold for FULL. "Intake only" is explicitly NOT full processing.
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# D-03: every legal destination for a requirement. A requirement with no
# technical component is NOT an error — it may legitimately land in the
# blueprint narrative, a customer constraint, a clarification, a compliance
# item, a deferred open question or a scored preference. `orphaned` is the only
# value that fails the proof.
DISPOSITIONS = [
    "component",
    "blueprint_narrative",
    "customer_constraint",
    "clarification",
    "compliance",
    "deferred_open",
    "scored_preference",
    "orphaned",
]
INTAKE_MODES = ["full", "compact", "none"]
BATCH_STATUSES = ["running", "success", "failed"]
CONFLICT_STATES = ["none", "unresolved", "resolved"]
BATCH_KINDS = ["normal", "critical"]


def _uuid() -> str:
    return str(uuid.uuid4())


class RequirementCoverageLedger(Base):
    """One row per (generation, requirement): the summary a proof reads."""

    __tablename__ = "solution_requirement_ledger"
    __table_args__ = (
        UniqueConstraint("generation_id", "requirement_id",
                         name="uq_ledger_generation_requirement"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    generation_id: Mapped[str] = mapped_column(
        ForeignKey("solution_generations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    requirement_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    # Human-facing RQ code (e.g. "RQ-272"); never used as an identity key.
    requirement_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    domain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    priority: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # ---- Proof 1: intake ----
    intake_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="none",
                                             server_default="none")
    intake_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                            server_default="false")
    # sha256 of the canonical requirement text that was proven present in the
    # recorded wire payload.
    intake_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    intake_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                              server_default="0")
    # True if ANY carrying request was stamped truncated. Intake that was cut
    # is not full intake (IC-01).
    intake_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                   server_default="false")
    # provider_wire_audits.id values that carry this requirement.
    intake_wire_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    # ---- Proof 2: processing ----
    process_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                             server_default="false")
    batch_run_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    merge_run_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Highest merge layer that still carried this requirement; monotonic merge
    # (D-03) means it must never shrink.
    merge_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                             server_default="0")
    process_error: Mapped[str] = mapped_column(Text, nullable=False, default="",
                                               server_default="")
    # P0-01: the deterministic evidence behind `process_ok`. A batch merely
    # succeeding, full intake, or an automatic disposition classification can
    # never set process_ok on their own. Process_ok is true only when the
    # requirement is attributable to a REAL, SUBSTANTIVE batch/synthesis
    # output:
    # {
    #   "processed": bool,
    #   "component_evidence": ["<agent_run_id>:<component_name>", ...],
    #   "narrative_evidence": [{"run_id": ..., "task": ...}, ...],
    #   "reasons": ["empty component shell", "code-only mention", ...],
    # }
    process_evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                                   server_default="{}")

    # ---- Proof 3: final disposition ----
    disposition: Mapped[str | None] = mapped_column(String(32), nullable=True)
    disposition_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    disposition_detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    disposition_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                 server_default="false")

    # ---- conflicts ----
    # "unresolved" blocks FULL. "resolved" is only accepted together with
    # `conflict_evidence` naming what resolved it (D-03).
    conflict_state: Mapped[str] = mapped_column(String(24), nullable=False, default="none",
                                                server_default="none")

    # ---- critical carry-over (D-05: mandatory, never best-effort) ----
    # Quantified facts taken from the requirement that MUST reappear in the
    # solution text — "17 人", "PMP", "10 分钟", "等保三级". Empty when the
    # requirement carries no checkable fact.
    critical_facts: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # True  -> every extracted fact was found where the requirement landed.
    # False -> a fact was dropped (Run 04 #30 wrote an explicit "17 人" as
    #          "尚未明确"); blocks FULL for a critical requirement.
    # None  -> not evaluated (non-critical, or no facts to check).
    # Being linked by UUID is NOT carry-over and must never set this True.
    carryover_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    conflict_evidence: Mapped[str] = mapped_column(Text, nullable=False, default="",
                                                   server_default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class RequirementBatchIntake(Base):
    """Append-only per-batch intake record (IC-02).

    A requirement may appear here several times per generation — once per batch
    it participated in. Nothing in this table is updated after insert.
    """

    __tablename__ = "requirement_batch_intakes"
    __table_args__ = (
        UniqueConstraint("generation_id", "batch_id", "requirement_id",
                         name="uq_intake_generation_batch_requirement"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    generation_id: Mapped[str] = mapped_column(
        ForeignKey("solution_generations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    requirement_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    requirement_code: Mapped[str | None] = mapped_column(String(64), nullable=True)

    batch_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    batch_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                             server_default="0")
    # "critical" = the batch existed purely to re-verify frozen key customer
    # requirements (D-05). Both kinds are recorded; neither overwrites the other.
    batch_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="normal",
                                            server_default="normal")
    domain: Mapped[str | None] = mapped_column(String(64), nullable=True)

    intake_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="none",
                                             server_default="none")
    intake_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    intake_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                              server_default="0")
    intake_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                   server_default="false")
    # The specific wire audit row that carries THIS batch's intake.
    intake_wire_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    batch_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    batch_status: Mapped[str] = mapped_column(String(16), nullable=False, default="running",
                                              server_default="running")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
