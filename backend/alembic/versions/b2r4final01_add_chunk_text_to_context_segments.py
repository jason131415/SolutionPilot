"""add chunk_text to solution context segments

B2-R4 Final Proof Contract C-02: `ledger_proof()` must re-verify the
persisted context segments against the ACTUAL wire requests using the
FULL input bytes — not a summary boolean, not a hash alone. This column
persists the exact chunk bytes (digest rows) / rollup prompt (rollup rows)
that were handed to the provider, so a re-opened Session can re-run the
full-text wire membership proof from the DB.

Nullable: rows written before this migration carry NULL and re-verify as
"cannot prove full content" (fail-closed, never silently full).

Revision ID: b2r4final01
Revises: b2r4impl01p01
Create Date: 2026-10-20
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b2r4final01"
down_revision: Union[str, Sequence[str], None] = "b2r4impl01p01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the full chunk text so the wire proof is re-verifiable offline."""
    op.add_column(
        "solution_context_segments",
        sa.Column("chunk_text", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Drop the column (rows created after this migration lose full-text proof)."""
    op.drop_column("solution_context_segments", "chunk_text")
