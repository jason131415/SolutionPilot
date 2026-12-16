"""hash password reset tokens

Sprint 32. `password_reset_tokens.id` used to hold the token itself — the value
delivered to the user and, separately, printed to the service log. Anyone with
read access to the table, a database backup, or the log stream could take over
any account with a pending reset.

This adds `token_hash` (sha256 hex of the delivered token, unique) and leaves
`id` as a purely internal row identifier.

Existing rows are deleted rather than migrated: their plaintext tokens are not
recoverable from a hash, so there is nothing to carry over, and every one of
them is either already expired or about to be (30-minute lifetime). At the time
of writing the table is empty, so this is a no-op in practice — it is here so
the migration is correct on a database that does have rows.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-09-11
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if not context.is_offline_mode():
        # A stored hash is a one-way function: existing rows cannot be converted,
        # and their tokens expire within 30 minutes anyway. Clear them so the new
        # NOT NULL column can be added without a fabricated backfill.
        bind.execute(sa.text("DELETE FROM password_reset_tokens"))

    op.add_column(
        "password_reset_tokens",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
    )
    op.create_index(
        "ix_password_reset_tokens_token_hash",
        "password_reset_tokens",
        ["token_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_password_reset_tokens_token_hash", table_name="password_reset_tokens"
    )
    op.drop_column("password_reset_tokens", "token_hash")
