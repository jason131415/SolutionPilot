"""add version + group_key to project_templates (Sprint 19-A: 模板版本化)

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-09-09 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: version per template family (same group_key = same family)."""
    op.add_column(
        'project_templates',
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    )
    op.add_column(
        'project_templates',
        sa.Column('group_key', sa.String(length=200), server_default='', nullable=False),
    )
    # backfill: every existing template becomes version 1 of its own name family
    op.execute('UPDATE project_templates SET group_key = name')
    op.create_unique_constraint(
        'uq_project_templates_group_version',
        'project_templates',
        ['group_key', 'version'],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('uq_project_templates_group_version', 'project_templates', type_='unique')
    op.drop_column('project_templates', 'group_key')
    op.drop_column('project_templates', 'version')
