from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PasswordResetToken(Base):
    """One-time password-reset tokens (Sprint 24).

    Sprint 32 — the row no longer *is* the token. It used to be: `id` held the
    UUID that was handed to the user and, separately, printed into the service
    log. Anyone who read the table, a database backup, or the log stream could
    take over any account with a pending reset.

    Now `token_hash` holds `sha256(delivered token)` and the plaintext exists
    only in the out-of-band delivery channel (see services/reset_delivery.py).
    A hash is sufficient here, unlike for passwords: the token is 256 bits of
    `secrets` randomness, so there is nothing to brute-force and no need for a
    slow KDF.

    A token is single-use (used_at set on consumption) and short-lived (30
    minutes). Requesting a new reset invalidates any outstanding token for the
    same user, so at most one live reset token exists per account.
    """

    __tablename__ = "password_reset_tokens"

    # Internal row identity — never leaves the database.
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # sha256 hex of the token that was delivered to the user. Unique so a
    # collision (or a bug that reuses a token) fails loudly instead of handing
    # one user another's reset.
    token_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
