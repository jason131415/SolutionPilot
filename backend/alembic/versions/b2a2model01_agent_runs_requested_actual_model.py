"""add requested_model / actual_model to agent_runs

B2-02 (RC4 Exit Review P1-01): AgentRun.model mixed two semantics —
BaseAgent persisted the *requested* model while DocumentAgent's success
path persisted the provider-returned model. This migration only adds the
two audit-grade columns; it performs NO backfill of historical rows.

Historical AgentRun.model values are semantically mixed and cannot be
reliably recovered (BaseAgent legacy rows are usually requested; some
DocumentAgent legacy rows are actual). Any requested_model = model /
actual_model = model backfill would manufacture false facts, so old rows
keep requested_model = NULL and actual_model = NULL and the legacy
`model` column is preserved untouched.

Revision ID: b2a2model01
Revises: rc4ctxepoch01
Create Date: 2026-09-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b2a2model01"
down_revision: Union[str, Sequence[str], None] = "rc4ctxepoch01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the two nullable audit columns; never touch historical rows."""
    op.add_column(
        "agent_runs",
        sa.Column("requested_model", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column("actual_model", sa.String(length=100), nullable=True),
    )


def downgrade() -> None:
    """Drop the two columns; legacy `model` stays intact."""
    op.drop_column("agent_runs", "actual_model")
    op.drop_column("agent_runs", "requested_model")
