"""RC1 P0-06 — password-reset delivery is production-safe.

- In production the file sink must never be used: a live account-takeover
  credential must not land on the server filesystem (email is the only
  production channel, and the production compose overlay requires SMTP).
- The development file sink must keep working and write the file 0600.
- The token must never reach logs in either mode.

Note: tests write to a repo-local `.tmp/` sandbox (gitignored) instead of the
OS temp dir — on Windows hosts the pytest basetemp can be ACL-restricted.
"""
import os
import shutil
import uuid
from pathlib import Path

from app.core.config import Settings
from app.services import reset_delivery


def _sink_dir() -> Path:
    """Unique writable sandbox under backend/.tmp (gitignored)."""
    d = Path(".tmp") / f"test-reset-{uuid.uuid4().hex}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _settings(**overrides: object) -> Settings:
    kwargs: dict[str, object] = dict(
        _env_file=None,
        app_env="development",
        smtp_host="",
        smtp_port=587,
        smtp_username="",
        smtp_password="",
        smtp_from="",
        smtp_starttls=True,
        reset_token_sink_path=".tmp/password_reset_tokens.log",
    )
    kwargs.update(overrides)
    return Settings(**kwargs)  # type: ignore[arg-type]


def test_production_without_smtp_skips_delivery_and_writes_nothing(
    monkeypatch, caplog
) -> None:
    sink = _sink_dir() / "tokens.log"
    try:
        monkeypatch.setattr(
            reset_delivery,
            "get_settings",
            lambda: _settings(
                app_env="production", reset_token_sink_path=str(sink)
            ),
        )
        reset_delivery.deliver_reset_token("user@example.com", "secret-token-123")

        assert not sink.exists(), "file sink must be disabled in production"
        assert "secret-token-123" not in caplog.text
        assert any("SMTP_HOST" in r.message for r in caplog.records)
    finally:
        shutil.rmtree(sink.parent, ignore_errors=True)


def test_development_without_smtp_uses_file_sink_with_0600(monkeypatch) -> None:
    sink = _sink_dir() / "tokens.log"
    try:
        monkeypatch.setattr(
            reset_delivery,
            "get_settings",
            lambda: _settings(
                app_env="development", reset_token_sink_path=str(sink)
            ),
        )
        reset_delivery.deliver_reset_token("user@example.com", "dev-token-456")

        content = sink.read_text(encoding="utf-8")
        assert "dev-token-456" in content
        # POSIX permission bits (CI runs on Linux); on Windows the mode check
        # is meaningless because the OS does not enforce them.
        if os.name != "nt":
            assert (sink.stat().st_mode & 0o777) == 0o600
    finally:
        shutil.rmtree(sink.parent, ignore_errors=True)


def test_token_never_reaches_logs_in_development(monkeypatch, caplog) -> None:
    sink = _sink_dir() / "tokens.log"
    try:
        monkeypatch.setattr(
            reset_delivery,
            "get_settings",
            lambda: _settings(
                app_env="development", reset_token_sink_path=str(sink)
            ),
        )
        reset_delivery.deliver_reset_token("user@example.com", "dev-token-789")
        assert "dev-token-789" not in caplog.text
    finally:
        shutil.rmtree(sink.parent, ignore_errors=True)
