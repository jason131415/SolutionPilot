"""add RC4 project context clock and artifact freshness epochs

Revision ID: rc4ctxepoch01
Revises: 7b8c9d0e1f2a
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "rc4ctxepoch01"
down_revision: Union[str, Sequence[str], None] = "7b8c9d0e1f2a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("context_revision", sa.Integer(), nullable=False, server_default="0"))
    op.add_column(
        "projects",
        sa.Column(
            "context_updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.add_column(
        "projects",
        sa.Column("context_revisions", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    # Extraction-stage tables carry the epoch too: without it, deleting a
    # customer input cannot be detected for already-extracted requirements
    # (the remaining rows are older than the extraction, so a pure timestamp
    # comparison can never observe the removal).
    for table in (
        "requirements",
        "clarifications",
        "risks",
        "solution_blueprints",
        "ai_designs",
        "pocs",
        "delivery_plans",
        "reviews",
    ):
        op.add_column(
            table,
            sa.Column("freshness_epoch", sa.Integer(), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    for table in (
        "reviews",
        "delivery_plans",
        "pocs",
        "ai_designs",
        "solution_blueprints",
        "risks",
        "clarifications",
        "requirements",
    ):
        op.drop_column(table, "freshness_epoch")
    op.drop_column("projects", "context_revisions")
    op.drop_column("projects", "context_updated_at")
    op.drop_column("projects", "context_revision")
