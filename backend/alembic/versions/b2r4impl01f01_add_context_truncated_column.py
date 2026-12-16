"""B2-R4-CONSOLIDATED-IMPLEMENT-01 (F-01/F-02): solution_generations.context_truncated

Persists the fact that a grouped generation had to compress necessary business
context (customer material / clarifications / risks). `integrity_status()`
reads this column when recomputing the ledger proof, so a recorded FULL can
never outlive the truncation fact.

Forward safety: one nullable-defaulted boolean column; existing rows are
untouched. Downgrade simply drops the column (no data loss beyond the flag).

Revision ID: b2r4impl01f01
Revises: b2r4impl01
Create Date: 2026-10-19
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2r4impl01f01"
down_revision: str | None = "b2r4impl01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "solution_generations",
        sa.Column("context_truncated", sa.Boolean(),
                  nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("solution_generations", "context_truncated")
