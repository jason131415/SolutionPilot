"""add source_template_id to projects (Sprint 19-C: 实例化差异对比)

Revision ID: d5e6f7a8b9c0
Revises: c3d4e5f6a7b8
Create Date: 2026-09-09 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5e6f7a8b9c0'
down_revision: Union[str, Sequence[str], None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: remember which template a project was instantiated from."""
    op.add_column(
        'projects',
        sa.Column('source_template_id', sa.String(length=36), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('projects', 'source_template_id')
