#!/usr/bin/env python3
"""RC3-11 — SMTP operational preflight (connectivity only, no mail sent).

Checks that the configured SMTP server is reachable, accepts STARTTLS (when
enabled) and accepts the credentials — WITHOUT sending any message and
WITHOUT ever printing the password or reset tokens.

Exit codes:
  0  all checks passed
  1  configuration missing / connectivity or auth failed

Usage (secrets come from the environment or the production env file):

  SMTP_HOST=... SMTP_PORT=587 SMTP_USERNAME=... SMTP_PASSWORD=... \\
    python3 scripts/smtp-preflight.py

  # or from an env file without leaking values to the shell:
  set -a; . ./.env.production; set +a; python3 scripts/smtp-preflight.py

The script prints [PASS]/[FAIL] lines only; the password never appears in any
output. A real E2E (forgot-password -> email -> reset -> login) remains a
mandatory RC3B Acceptance step and is NOT performed here.
"""
from __future__ import annotations

import os
import smtplib
import sys

FAILED = False


def pass_line(msg: str) -> None:
    print(f"[PASS] {msg}")


def fail_line(msg: str) -> None:
    global FAILED
    FAILED = True
    print(f"[FAIL] {msg}")


def main() -> int:
    host = os.environ.get("SMTP_HOST", "")
    if not host:
        fail_line("SMTP_HOST is empty — configure it first")
        return 1
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError:
        fail_line(f"SMTP_PORT is not an integer: {os.environ.get('SMTP_PORT')!r}")
        return 1
    username = os.environ.get("SMTP_USERNAME", "")
    password = os.environ.get("SMTP_PASSWORD", "")
    use_starttls = os.environ.get("SMTP_STARTTLS", "true").lower() not in {"0", "false", "no"}

    print(f"==> SMTP preflight: {host}:{port} (starttls={use_starttls})")

    try:
        smtp = smtplib.SMTP(host, port, timeout=15)
    except Exception as exc:  # noqa: BLE001 - any connectivity failure is a FAIL
        fail_line(f"cannot connect to {host}:{port} — {type(exc).__name__}")
        return 1

    try:
        try:
            code, _ = smtp.ehlo()
            if code != 250:
                fail_line(f"EHLO rejected (code {code})")
        except Exception as exc:  # noqa: BLE001
            fail_line(f"EHLO failed — {type(exc).__name__}: {exc}")
            return 1
        pass_line("EHLO accepted")

        if use_starttls:
            try:
                code, _ = smtp.starttls()
                if code != 220:
                    fail_line(f"STARTTLS rejected (code {code})")
                    return 1
                smtp.ehlo()
            except Exception as exc:  # noqa: BLE001
                fail_line(f"STARTTLS failed — {type(exc).__name__}: {exc}")
                return 1
            pass_line("STARTTLS established")

        if username:
            try:
                code, _ = smtp.login(username, password)
                if code != 235:
                    fail_line(f"authentication rejected (code {code})")
                    return 1
            except smtplib.SMTPAuthenticationError:
                fail_line("authentication failed — check SMTP_USERNAME / SMTP_PASSWORD")
                return 1
            except Exception as exc:  # noqa: BLE001
                fail_line(f"authentication error — {type(exc).__name__}: {exc}")
                return 1
            pass_line("authentication accepted (password not printed)")
        else:
            pass_line("no SMTP_USERNAME configured — skipping authentication")
    finally:
        try:
            smtp.quit()
        except Exception:  # noqa: BLE001 - connection may already be gone
            pass

    if FAILED:
        return 1
    print("RESULT: PASS — SMTP server is reachable and credentials accepted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
