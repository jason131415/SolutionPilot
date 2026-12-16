"""add ownership to project_templates (workbuddy P1-1)

Revision ID: a4b5c6d7e8f9
Revises: ffbe03c659f2
Create Date: 2026-09-10

Adds owner_id / org_id to project_templates so template visibility can be
scoped per tenant (list/get/instantiate filtered like projects). Both columns
are nullable: legacy rows get backfilled at startup, and templates whose
source project/user was deleted keep working as shared snapshots.
"""
from alembic import op
import sqlalchemy as sa

revision = "a4b5c6d7e8f9"
down_revision = "ffbe03c659f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("project_templates", sa.Column("owner_id", sa.String(length=36), nullable=True))
    op.add_column("project_templates", sa.Column("org_id", sa.String(length=36), nullable=True))
    op.create_index(op.f("ix_project_templates_owner_id"), "project_templates", ["owner_id"], unique=False)
    op.create_index(op.f("ix_project_templates_org_id"), "project_templates", ["org_id"], unique=False)
    op.create_foreign_key("fk_templates_owner_id_users", "project_templates", "users", ["owner_id"], ["id"], ondelete="SET NULL")
    op.create_foreign_key("fk_templates_org_id_organizations", "project_templates", "organizations", ["org_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_templates_org_id_organizations", "project_templates", type_="foreignkey")
    op.drop_constraint("fk_templates_owner_id_users", "project_templates", type_="foreignkey")
    op.drop_index(op.f("ix_project_templates_org_id"), table_name="project_templates")
    op.drop_index(op.f("ix_project_templates_owner_id"), table_name="project_templates")
    op.drop_column("project_templates", "org_id")
    op.drop_column("project_templates", "owner_id")
