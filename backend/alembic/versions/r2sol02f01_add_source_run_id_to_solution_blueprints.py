"""add source_run_id to solution blueprints

R2-SOL-02 (F-01): bind the persisted blueprint to the exact Solution AgentRun
that wrote its current content. ``context_epoch`` alone only proves which
upstream context version was used, not which run created the blueprint; under
concurrent / out-of-order runs newest-run heuristics can misattribute a PARTIAL
blueprint to a FULL run. The column is nullable: historical rows stay NULL and
integrity attribution falls back to the legacy epoch+recency path (UNKNOWN-safe).

Revision ID: r2sol02f01
Revises: b2fix08poc01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "r2sol02f01"
down_revision: Union[str, Sequence[str], None] = "b2fix08poc01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the authoritative authoring-run link (nullable for history)."""
    op.add_column(
        "solution_blueprints",
        sa.Column("source_run_id", sa.String(length=36), nullable=True),
    )


def downgrade() -> None:
    """Drop the authoring-run link."""
    op.drop_column("solution_blueprints", "source_run_id")
