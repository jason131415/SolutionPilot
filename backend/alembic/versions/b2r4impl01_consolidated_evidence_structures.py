"""B2-R4-CONSOLIDATED-IMPLEMENT-01: evidence structures for IC-01..IC-04.

Adds, in one revision:

    CREATE TABLE provider_wire_audits        (IC-01: what actually went out)
    CREATE TABLE solution_generations        (D-02: generation root entity)
    CREATE TABLE solution_requirement_ledger (D-01/D-03: three proofs, per generation)
    CREATE TABLE requirement_batch_intakes   (IC-02: per-batch intake, append-only)
    CREATE TABLE review_raw_outputs          (IC-04: raw provider output, unbounded)
    ADD solution_blueprints.generation_id / .generation_strategy
    ADD solution_components.generation_id
    ADD reviews.review_type / .score_basis / .review_recovery
    ADD documents.generation_audit

Forward safety: no DROP, no type change, no NOT NULL column without a server
default. Every added column is nullable or defaulted, so existing rows are
untouched and the legacy code path keeps working unchanged.

DOWNGRADE WARNING (deliberate, see design §17.2 / plan §12)
-----------------------------------------------------------
`downgrade()` drops the five tables and seven columns above. That DELETES
accumulated audit evidence — generation lineage, the three completeness
proofs, per-batch intake history and preserved raw provider outputs — and the
data is NOT recoverable afterwards. It does not touch business rows (projects,
blueprints, components, reviews, documents survive), so it is easy to mistake
for a no-op. It is not: it destroys auditability.

Production rollback must therefore prefer the feature switches
(`SOLUTION_GROUPED_GENERATION=false`, `REVIEW_REFERENCE_RECOVERY=false`),
which keep every table and column in place. Only run this downgrade after a
verified `pg_dump` + restore drill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b2r4impl01"
down_revision: str | None = "r2sol02f01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "provider_wire_audits",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), nullable=True),
        sa.Column("agent_run_id", sa.String(36), nullable=True),
        sa.Column("agent_name", sa.String(60), nullable=True),
        sa.Column("task", sa.Text(), nullable=True),
        sa.Column("purpose", sa.String(64), nullable=True),
        sa.Column("model", sa.String(100), nullable=True),
        sa.Column("stream", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("continuation_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("wire_sha256", sa.String(64), nullable=False),
        sa.Column("wire_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("wire_estimate_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("message_sha256", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("message_chars", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("truncation_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("wire_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    )
    op.create_index("ix_provider_wire_audits_project_id", "provider_wire_audits",
                    ["project_id"])
    op.create_index("ix_provider_wire_audits_agent_run_id", "provider_wire_audits",
                    ["agent_run_id"])
    op.create_index("ix_provider_wire_audits_wire_sha256", "provider_wire_audits",
                    ["wire_sha256"])

    op.create_table(
        "solution_generations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("strategy", sa.String(24), nullable=False, server_default="single"),
        sa.Column("snapshot_epoch", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False, server_default="running"),
        sa.Column("status_detail", sa.Text(), nullable=False, server_default=""),
        sa.Column("requirement_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("requirements_fingerprint", sa.String(64), nullable=True),
        sa.Column("batch_run_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("merge_run_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("blueprint_run_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"],
                                name="fk_solution_generations_project", ondelete="CASCADE"),
    )
    op.create_index("ix_solution_generations_project_id", "solution_generations",
                    ["project_id"])

    op.create_table(
        "solution_requirement_ledger",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("generation_id", sa.String(36), nullable=False),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("requirement_id", sa.String(36), nullable=False),
        sa.Column("requirement_code", sa.String(64), nullable=True),
        sa.Column("domain", sa.String(64), nullable=True),
        sa.Column("priority", sa.String(16), nullable=True),
        sa.Column("intake_mode", sa.String(16), nullable=False, server_default="none"),
        sa.Column("intake_ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("intake_sha256", sa.String(64), nullable=True),
        sa.Column("intake_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("intake_truncated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("intake_wire_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("process_ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("batch_run_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("merge_run_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("merge_depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("process_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("disposition", sa.String(32), nullable=True),
        sa.Column("disposition_ref", sa.String(64), nullable=True),
        sa.Column("disposition_detail", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("disposition_ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("conflict_state", sa.String(24), nullable=False, server_default="none"),
        sa.Column("conflict_evidence", sa.Text(), nullable=False, server_default=""),
        # D-05: critical carry-over is mandatory. `carryover_ok` NULLABLE on
        # purpose — NULL means "not evaluated", which a critical requirement
        # must never be able to hide behind.
        sa.Column("critical_facts", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("carryover_ok", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.UniqueConstraint("generation_id", "requirement_id",
                            name="uq_ledger_generation_requirement"),
        sa.ForeignKeyConstraint(["generation_id"], ["solution_generations.id"],
                                name="fk_ledger_generation", ondelete="CASCADE"),
    )
    op.create_index("ix_solution_requirement_ledger_generation_id",
                    "solution_requirement_ledger", ["generation_id"])
    op.create_index("ix_solution_requirement_ledger_requirement_id",
                    "solution_requirement_ledger", ["requirement_id"])
    op.create_index("ix_solution_requirement_ledger_project_id",
                    "solution_requirement_ledger", ["project_id"])

    op.create_table(
        "requirement_batch_intakes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("generation_id", sa.String(36), nullable=False),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("requirement_id", sa.String(36), nullable=False),
        sa.Column("requirement_code", sa.String(64), nullable=True),
        sa.Column("batch_id", sa.String(36), nullable=False),
        sa.Column("batch_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("batch_kind", sa.String(16), nullable=False, server_default="normal"),
        sa.Column("domain", sa.String(64), nullable=True),
        sa.Column("intake_mode", sa.String(16), nullable=False, server_default="none"),
        sa.Column("intake_sha256", sa.String(64), nullable=True),
        sa.Column("intake_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("intake_truncated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("intake_wire_id", sa.String(36), nullable=True),
        sa.Column("batch_run_id", sa.String(36), nullable=True),
        sa.Column("batch_status", sa.String(16), nullable=False, server_default="running"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.UniqueConstraint("generation_id", "batch_id", "requirement_id",
                            name="uq_intake_generation_batch_requirement"),
        sa.ForeignKeyConstraint(["generation_id"], ["solution_generations.id"],
                                name="fk_intake_generation", ondelete="CASCADE"),
    )
    op.create_index("ix_requirement_batch_intakes_generation_id",
                    "requirement_batch_intakes", ["generation_id"])
    op.create_index("ix_requirement_batch_intakes_requirement_id",
                    "requirement_batch_intakes", ["requirement_id"])
    op.create_index("ix_requirement_batch_intakes_batch_id",
                    "requirement_batch_intakes", ["batch_id"])
    op.create_index("ix_requirement_batch_intakes_project_id",
                    "requirement_batch_intakes", ["project_id"])

    op.create_table(
        "review_raw_outputs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("review_id", sa.String(36), nullable=True),
        sa.Column("agent_run_id", sa.String(36), nullable=True),
        sa.Column("stage", sa.String(24), nullable=False, server_default="llm_raw"),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("raw_sha256", sa.String(64), nullable=False),
        sa.Column("raw_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("semantic_status", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    )
    op.create_index("ix_review_raw_outputs_project_id", "review_raw_outputs", ["project_id"])
    op.create_index("ix_review_raw_outputs_review_id", "review_raw_outputs", ["review_id"])
    op.create_index("ix_review_raw_outputs_agent_run_id", "review_raw_outputs",
                    ["agent_run_id"])
    op.create_index("ix_review_raw_outputs_raw_sha256", "review_raw_outputs", ["raw_sha256"])

    op.add_column("solution_blueprints",
                  sa.Column("generation_id", sa.String(36), nullable=True))
    op.add_column("solution_blueprints",
                  sa.Column("generation_strategy", sa.String(24), nullable=True))
    op.create_index("ix_solution_blueprints_generation_id", "solution_blueprints",
                    ["generation_id"])
    op.add_column("solution_components",
                  sa.Column("generation_id", sa.String(36), nullable=True))
    op.create_index("ix_solution_components_generation_id", "solution_components",
                    ["generation_id"])
    op.add_column("reviews", sa.Column("review_type", sa.String(24), nullable=True))
    op.add_column("reviews", sa.Column("score_basis", sa.String(24), nullable=True))
    op.add_column("reviews", sa.Column("review_recovery", postgresql.JSONB(),
                                       nullable=False, server_default="{}"))
    op.add_column("documents", sa.Column("generation_audit", postgresql.JSONB(),
                                         nullable=False, server_default="{}"))


def downgrade() -> None:
    # See the module docstring: this destroys audit evidence irreversibly.
    op.drop_column("documents", "generation_audit")
    op.drop_column("reviews", "review_recovery")
    op.drop_column("reviews", "score_basis")
    op.drop_column("reviews", "review_type")
    op.drop_index("ix_solution_components_generation_id", table_name="solution_components")
    op.drop_column("solution_components", "generation_id")
    op.drop_index("ix_solution_blueprints_generation_id", table_name="solution_blueprints")
    op.drop_column("solution_blueprints", "generation_strategy")
    op.drop_column("solution_blueprints", "generation_id")
    op.drop_index("ix_review_raw_outputs_raw_sha256", table_name="review_raw_outputs")
    op.drop_index("ix_review_raw_outputs_agent_run_id", table_name="review_raw_outputs")
    op.drop_index("ix_review_raw_outputs_review_id", table_name="review_raw_outputs")
    op.drop_index("ix_review_raw_outputs_project_id", table_name="review_raw_outputs")
    op.drop_table("review_raw_outputs")
    op.drop_index("ix_requirement_batch_intakes_project_id",
                  table_name="requirement_batch_intakes")
    op.drop_index("ix_requirement_batch_intakes_batch_id",
                  table_name="requirement_batch_intakes")
    op.drop_index("ix_requirement_batch_intakes_requirement_id",
                  table_name="requirement_batch_intakes")
    op.drop_index("ix_requirement_batch_intakes_generation_id",
                  table_name="requirement_batch_intakes")
    op.drop_table("requirement_batch_intakes")
    op.drop_index("ix_solution_requirement_ledger_project_id",
                  table_name="solution_requirement_ledger")
    op.drop_index("ix_solution_requirement_ledger_requirement_id",
                  table_name="solution_requirement_ledger")
    op.drop_index("ix_solution_requirement_ledger_generation_id",
                  table_name="solution_requirement_ledger")
    op.drop_table("solution_requirement_ledger")
    op.drop_index("ix_solution_generations_project_id", table_name="solution_generations")
    op.drop_table("solution_generations")
    op.drop_index("ix_provider_wire_audits_wire_sha256", table_name="provider_wire_audits")
    op.drop_index("ix_provider_wire_audits_agent_run_id", table_name="provider_wire_audits")
    op.drop_index("ix_provider_wire_audits_project_id", table_name="provider_wire_audits")
    op.drop_table("provider_wire_audits")
