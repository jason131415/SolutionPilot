"""Track generated PoC case provenance and stable identity.

Revision ID: b2fix08poc01
Revises: b2a2model01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b2fix08poc01"
down_revision: Union[str, Sequence[str], None] = "b2a2model01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("poc_test_cases", sa.Column(
        "related_requirement_ids", postgresql.JSONB(), nullable=False,
        server_default=sa.text("'[]'::jsonb"),
    ))
    op.add_column("poc_test_cases", sa.Column("target_basis", sa.String(32), nullable=True))
    op.add_column("poc_test_cases", sa.Column("generated_key", sa.String(64), nullable=True))
    op.create_unique_constraint(
        "uq_poc_test_cases_generated_key", "poc_test_cases", ["poc_id", "generated_key"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_poc_test_cases_generated_key", "poc_test_cases", type_="unique")
    op.drop_column("poc_test_cases", "generated_key")
    op.drop_column("poc_test_cases", "target_basis")
    op.drop_column("poc_test_cases", "related_requirement_ids")
