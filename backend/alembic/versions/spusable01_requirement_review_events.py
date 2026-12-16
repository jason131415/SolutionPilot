"""独立审核审计表；不回填、不修改历史数据。

回退仅删除本轮审计表，回退前须导出该表保留人工审核历史。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "spusable01"
down_revision = "b2r4final01"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "requirement_review_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("actor_id", sa.String(36), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("details", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("project_id", "request_id"),
    )
    op.create_index("ix_requirement_review_events_project_id", "requirement_review_events", ["project_id"])


def downgrade():
    op.drop_table("requirement_review_events")
