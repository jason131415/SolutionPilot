"""B2-R4 P0-01/P0-02: processing evidence + controlled context segments.

Adds:

    CREATE TABLE solution_context_segments
        (P0-02: per-chunk proof that oversized customer material / answered
        clarifications / risks were sent IN FULL on their own provider runs
        and produced substantive digests, with independent wire evidence)
    ADD solution_generations.context_completeness JSONB NOT NULL DEFAULT '{}'
        (P0-02: segment coverage + rollup chain + final synthesis wire
        verification, recomputable from persisted rows)
    ADD solution_requirement_ledger.process_evidence JSONB NOT NULL DEFAULT '{}'
        (P0-01: the real, substantive output attribution behind process_ok)

Forward safety: no DROP, no type change, every new column is JSONB with a
server default, so existing rows keep working and the legacy path is byte-for-
byte unchanged. `downgrade()` only removes what this revision added; earlier
B2-R4 evidence tables are left untouched.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b2r4impl01p01"
down_revision: str | None = "b2r4impl01f01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "solution_context_segments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("generation_id", sa.String(36), nullable=False),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("section", sa.String(32), nullable=False),
        sa.Column("section_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sources", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("chunk_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("chunk_sha256", sa.String(64), nullable=False),
        sa.Column("split_source", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("agent_run_id", sa.String(36), nullable=True),
        sa.Column("wire_id", sa.String(36), nullable=True),
        sa.Column("task", sa.String(120), nullable=True),
        sa.Column("digest", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("detail", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.UniqueConstraint(
            "generation_id", "section", "section_index",
            name="uq_context_segment_generation_section_index",
        ),
        sa.ForeignKeyConstraint(["generation_id"], ["solution_generations.id"],
                                name="fk_context_segment_generation", ondelete="CASCADE"),
    )
    op.create_index("ix_solution_context_segments_generation_id",
                    "solution_context_segments", ["generation_id"])
    op.create_index("ix_solution_context_segments_project_id",
                    "solution_context_segments", ["project_id"])
    op.create_index("ix_solution_context_segments_section",
                    "solution_context_segments", ["section"])

    op.add_column(
        "solution_generations",
        sa.Column("context_completeness", postgresql.JSONB(), nullable=False,
                  server_default="{}"),
    )
    op.add_column(
        "solution_requirement_ledger",
        sa.Column("process_evidence", postgresql.JSONB(), nullable=False,
                  server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("solution_requirement_ledger", "process_evidence")
    op.drop_column("solution_generations", "context_completeness")
    op.drop_index("ix_solution_context_segments_section",
                  table_name="solution_context_segments")
    op.drop_index("ix_solution_context_segments_project_id",
                  table_name="solution_context_segments")
    op.drop_index("ix_solution_context_segments_generation_id",
                  table_name="solution_context_segments")
    op.drop_table("solution_context_segments")
