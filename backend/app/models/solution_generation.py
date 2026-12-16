"""B2-R4 / D-02: the generation root entity.

One row per Solution generation *attempt*. Everything a proof may cite — batch
runs, merge runs, ledger rows, the resulting blueprint and its components —
carries this `generation_id`.

Why not `Blueprint.source_run_id`
--------------------------------
`source_run_id` points at the *authoring* run only. Batch runs and merge runs
are different AgentRun rows, so "which batches belong to this generation"
cannot be answered from it; deriving it from `epoch` + a time window is exactly
the guess that lets a failed attempt's rows, or an older generation's rows,
get read as evidence for a newer one. The ledger therefore selects on
``generation_id`` plus ``generation.status == "succeeded"`` — never on epoch,
never on a time window, never on `source_run_id`.
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

GENERATION_STATUSES = ["running", "succeeded", "failed", "aborted_stale"]
GENERATION_STRATEGIES = ["single", "grouped"]

# P0-02: lifecycle of one controlled context segment (a chunk of customer
# material / answered clarifications / risks that went through its OWN
# provider processing run).
SEGMENT_STATUSES = ["pending", "processed", "truncated", "failed"]
CONTEXT_SECTIONS = ["customer_inputs", "clarifications", "risks"]


def _uuid() -> str:
    return str(uuid.uuid4())


class SolutionGeneration(Base):
    """One attempt at producing a Solution for a project."""

    __tablename__ = "solution_generations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # 1-based within the project; a rebuild/retry after a failure is a new
    # attempt with a new id, never an update of this row.
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1,
                                            server_default="1")
    strategy: Mapped[str] = mapped_column(String(24), nullable=False, default="single",
                                          server_default="single")
    # Read once before any provider call, re-checked under the row lock at
    # persistence time. Rows from a different epoch can never be spliced into
    # this generation's proof.
    snapshot_epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                                server_default="0")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="running",
                                        server_default="running")
    status_detail: Mapped[str] = mapped_column(Text, nullable=False, default="",
                                               server_default="")

    # ---- inputs ----
    requirement_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                                   server_default="0")
    # sha256 over the canonical (id, code, priority, text) list, in canonical
    # order. Two attempts over the same requirement set share a fingerprint;
    # the ledger rows still belong to exactly one generation.
    requirements_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # ---- the parent/child chain (D-02) ----
    batch_run_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    merge_run_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    blueprint_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    # B2-R4-F-02: whether necessary business context (customer material /
    # clarifications / risks / deployment basis) had to be compressed for the
    # batches. Persisted on the generation row (not only inside an AgentRun
    # block) so `integrity_status()` can recompute the ledger proof with the
    # real truncation fact without trusting any recorded string.
    context_truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # P0-02: structured, independently recomputable proof that the FULL
    # business context (customer material / answered clarifications / risks)
    # was processed in controlled segments AND that the final synthesis
    # provider request really carried every segment conclusion and every
    # batch outcome (its own wire evidence — never only the initial manifest).
    # Shape:
    # {
    #   "complete": bool,
    #   "planned_segments": int, "processed_segments": int,
    #   "truncated_segments": int,
    #   "sections": {"customer_inputs": {"planned": n, "processed": m}, ...},
    #   "rollups": [{"level": int, "run_id": str, "anchors_total": n,
    #                "anchors_found": m, "truncated": bool}, ...],
    #   "synthesis": {"run_id": str, "wire_verified": bool, "truncated": bool,
    #                 "segment_anchors_total": n, "segment_anchors_found": m,
    #                 "batch_anchors_total": n, "batch_anchors_found": m},
    #   "reasons": [str, ...],
    # }
    # Absent on legacy attempts; `ledger_proof` treats absence as "no
    # statement" and keeps relying on `context_truncated`.
    context_completeness: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SolutionContextSegment(Base):
    """P0-02: one controlled processing segment of oversized business context.

    Customer material / answered clarifications / risks are no longer bounded
    by one 4,000-char section that marks the rest truncated. They are split
    deterministically into chunks; EVERY chunk is sent in full on its OWN
    provider run (a digest/rollup run), and this row is the per-segment proof:

    * the chunk's exact bytes are verified present in the recorded wire row
      (same membership proof as requirement intake, IC-01);
    * that wire row must NOT carry a truncation note (`status='truncated'`
      otherwise — the segment was cut and can never count as processed);
    * the provider's digest output is stored in `digest` and is required to be
      substantive; an empty/failed output leaves `status='failed'`.

    Append-only per (generation, section, source, chunk_index); a retry is a
    new generation with its own rows, so evidence is never mixed.
    """

    __tablename__ = "solution_context_segments"
    __table_args__ = (
        UniqueConstraint(
            "generation_id", "section", "section_index",
            name="uq_context_segment_generation_section_index",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    generation_id: Mapped[str] = mapped_column(
        ForeignKey("solution_generations.id", ondelete="CASCADE"),
        index=True, nullable=False,
    )
    project_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)

    # customer_inputs | clarifications | risks
    section: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # 0-based position of this chunk among ALL chunks of its section; its
    # stable wire anchor is @@SEGMENT:<section>:<section_index>@@.
    section_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                               server_default="0")
    # The source units packed into this chunk:
    # [{"id": ..., "title": ..., "chars": n, "part": 0, "parts": 1}]
    # A source longer than the chunk budget is sliced (part/parts > 1).
    sources: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    # B2-R4 Final Proof Contract C-02: the FULL chunk bytes (digest rows) or the
    # FULL rollup prompt (rollup rows) as actually handed to the provider.
    # ``ledger_proof`` re-verifies the persisted wire against THIS text — the
    # proof never depends on a summary boolean or a hash alone. NULL only on
    # rows written before this column existed; such rows re-verify as
    # "cannot prove full content" (fail-closed).
    chunk_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    chunk_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                             server_default="0")
    chunk_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # True when this chunk contains a slice of an over-long source unit.
    split_source: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                               server_default="false")

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending",
                                        server_default="pending")
    agent_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    wire_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    task: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # The real, substantive provider digest for this chunk.
    digest: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                         server_default="{}")
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                         server_default="{}")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
