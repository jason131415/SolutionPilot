"""add unique constraints for sequence-numbered tables (Sprint 48, P0-3)

Revision ID: 7b8c9d0e1f2a
Revises: 5a3b1c9d2e40
Create Date: 2026-09-13 01:30:00.000000

Sprint 36C applied the unique-constraint-plus-409 pattern (plan b) to the four
sequence sites registered at the time, but three more sites of the same class
had no constraint at all — a numbering race there produced *silent duplicates*
(not even a 500):

- change_requests.code (numbered per project, `_next_cr_code`)
- poc_test_cases.code (numbered per PoC, `_next_tc_number`)
- requirement_versions.(requirement_id, version) (`_snapshot_version`, max+1)

These constraints are the backstop; the services turn the resulting
IntegrityError into an explicit 409. Dev DB was verified duplicate-free on all
three keys before this migration was written (2026-09-13).
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '7b8c9d0e1f2a'
down_revision: Union[str, Sequence[str], None] = '5a3b1c9d2e40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_change_requests_project_code", "change_requests", ["project_id", "code"]
    )
    op.create_unique_constraint(
        "uq_poc_test_cases_poc_code", "poc_test_cases", ["poc_id", "code"]
    )
    op.create_unique_constraint(
        "uq_requirement_versions_req_version",
        "requirement_versions",
        ["requirement_id", "version"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_requirement_versions_req_version", "requirement_versions", type_="unique"
    )
    op.drop_constraint(
        "uq_poc_test_cases_poc_code", "poc_test_cases", type_="unique"
    )
    op.drop_constraint(
        "uq_change_requests_project_code", "change_requests", type_="unique"
    )
