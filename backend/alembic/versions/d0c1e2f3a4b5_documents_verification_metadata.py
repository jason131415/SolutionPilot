"""add document verification metadata (D04)

Revision ID: d0c1e2f3a4b5
Revises: c9f1a2b3d4e5
Create Date: 2026-09-09 09:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd0c1e2f3a4b5'
down_revision: Union[str, Sequence[str], None] = 'c9f1a2b3d4e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('documents', sa.Column('source_hash', sa.String(length=64), nullable=True))
    op.add_column(
        'documents',
        sa.Column('verification_status', sa.String(length=20), server_default='pending', nullable=False),
    )
    op.add_column(
        'documents',
        sa.Column('missing_facts', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('documents', 'missing_facts')
    op.drop_column('documents', 'verification_status')
    op.drop_column('documents', 'source_hash')
