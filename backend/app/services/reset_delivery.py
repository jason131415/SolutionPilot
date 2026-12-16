"""Out-of-band delivery of password-reset tokens (Sprint 32).

Before this module the "delivery channel" was:

    print(f"[password-reset] token for {user.email}: {token.id} ...")

which put a live account-takeover credential into the service log — shipped to
whatever aggregates container output, retained far longer than the token's
30-minute life, and readable by anyone with log access.

Delivery is now a pluggable sink and **the token never goes to `logging`**:

1. SMTP, when `SMTP_HOST` is configured — the production path.
2. Otherwise a file sink at `RESET_TOKEN_SINK_PATH` (default
   `.tmp/password_reset_tokens.log`, gitignored), created 0600. Deliberately a
   file and not stdout: it keeps the token out of the log pipeline while
   staying reachable for local development via `cat`.
3. Otherwise nothing is delivered, and a single warning is logged **without the
   token** — the request still answers exactly as it does for an unknown
   account, so email enumeration stays impossible.

Delivery failures are swallowed for the same reason: an exception here would
distinguish "account exists but mail is down" from "no such account".
"""
from __future__ import annotations

import logging
import smtplib
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Callable

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# (email, token) -> None
Sink = Callable[[str, str], None]

_override: Sink | None = None


def _send_email(email: str, token: str) -> None:
    settings = get_settings()
    message = EmailMessage()
    message["Subject"] = "[SolutionPilot] 密码重置"
    message["From"] = settings.smtp_from or settings.smtp_username
    message["To"] = email
    message.set_content(
        f"你的密码重置令牌是：\n\n{token}\n\n"
        "该令牌 30 分钟内有效，且只能使用一次。如果这不是你发起的，请忽略本邮件。"
    )
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


def _write_file(email: str, token: str) -> None:
    settings = get_settings()
    if not settings.reset_token_sink_path:
        raise RuntimeError("no reset-token sink configured")
    path = Path(settings.reset_token_sink_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Create 0600 before writing: a world-readable file holding live reset
    # tokens would reintroduce the exact exposure this module removes.
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{int(time.time())}\t{email}\t{token}\n")


def _default_sink(email: str, token: str) -> None:
    if get_settings().smtp_host:
        _send_email(email, token)
    else:
        _write_file(email, token)


def set_sink(sink: Sink | None) -> None:
    """Test seam: route delivery to an in-memory collector."""
    global _override
    _override = sink


def deliver_reset_token(email: str, token: str) -> None:
    """Hand the token to the configured channel. Never raises, never logs it.

    Callers rely on "never raises": the reset-request endpoint must answer
    identically whether or not the account exists, and whether or not delivery
    worked.

    RC1 P0-06: in production the file sink is disabled. A live account-takeover
    credential written to the server filesystem is acceptable only for local
    development; production requires SMTP. When SMTP is missing the delivery is
    skipped with a server-side error (no token, no exception detail, so the
    anti-enumeration contract of the endpoint is preserved).
    """
    settings = get_settings()
    if settings.app_env == "production" and not settings.smtp_host:
        logger.error(
            "[password-reset] production delivery skipped for %s: SMTP_HOST is "
            "not configured (token not sent, not written to file)",
            email,
        )
        return
    sink = _override or _default_sink
    try:
        sink(email, token)
    except Exception:  # noqa: BLE001 - delivery must not leak account existence
        # Note the absence of `token` in the log call, and of the exception's
        # message at INFO level: logger.exception() would be fine (it carries a
        # traceback, not the credential), so use it to keep the failure visible.
        logger.exception("password reset delivery failed for %s", email)
