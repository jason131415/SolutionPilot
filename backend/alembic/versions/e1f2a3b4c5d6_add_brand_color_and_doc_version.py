"""add brand_color to projects, version to documents (Sprint 20-D: delivery polish)

Revision ID: e1f2a3b4c5d6
Revises: d5e6f7a8b9c0
Create Date: 2026-09-10 09:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, Sequence[str], None] = 'd5e6f7a8b9c0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: delivery branding color + document version."""
    op.add_column(
        'projects',
        sa.Column('brand_color', sa.String(length=9), nullable=True),
    )
    op.add_column(
        'documents',
        sa.Column(
            'version', sa.String(length=12), nullable=False,
            server_default='1.0',
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('documents', 'version')
    op.drop_column('projects', 'brand_color')
