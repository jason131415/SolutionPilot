"""RC3-04 — optional Sentry error monitoring.

Hard rules verified here:
* no DSN                  -> init_sentry is a no-op (no SDK call).
* APP_ENV=test + DSN      -> NOT initialized (tests must never report
  externally, even with a DSN present).
* production + DSN        -> initialized with send_default_pii=False and the
  conservative trace sample rate.
* scrub_sentry_event      -> strips authorization / cookie / request bodies.
"""
from typing import Any

import pytest

from app.core.config import Settings
from app.core.monitoring import init_sentry, scrub_sentry_event


def _settings(**overrides: object) -> Settings:
    kwargs: dict[str, object] = dict(_env_file=None, app_env="production")
    kwargs.update(overrides)
    return Settings(**kwargs)  # type: ignore[arg-type]


def test_no_dsn_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr("sentry_sdk.init", lambda *a, **k: calls.append((a, k)))
    result = init_sentry(_settings(sentry_dsn=""))
    assert result is False
    assert calls == []


def test_test_env_never_initializes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Even with a real DSN, APP_ENV=test must not touch Sentry."""
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr("sentry_sdk.init", lambda *a, **k: calls.append((a, k)))
    result = init_sentry(
        _settings(app_env="test", sentry_dsn="https://public@sentry.example/1")
    )
    assert result is False
    assert calls == []


def test_production_with_dsn_initializes_safely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    def fake_init(*args: Any, **kwargs: Any) -> None:
        calls["kwargs"] = kwargs

    monkeypatch.setattr("sentry_sdk.init", fake_init)
    result = init_sentry(
        _settings(
            sentry_dsn="https://public@sentry.example/1",
            sentry_environment="beta",
            sentry_release="v0.1.0-beta.1",
            sentry_traces_sample_rate=0.1,
        )
    )
    assert result is True
    kwargs = calls["kwargs"]
    assert kwargs["dsn"] == "https://public@sentry.example/1"
    assert kwargs["environment"] == "beta"
    assert kwargs["release"] == "v0.1.0-beta.1"
    assert kwargs["traces_sample_rate"] == 0.1
    assert kwargs["send_default_pii"] is False


def test_default_trace_rate_is_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}

    def fake_init(*args: Any, **kwargs: Any) -> None:
        calls["kwargs"] = kwargs

    monkeypatch.setattr("sentry_sdk.init", fake_init)
    init_sentry(_settings(sentry_dsn="https://public@sentry.example/1"))
    assert calls["kwargs"]["traces_sample_rate"] == 0.0


def test_environment_release_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}

    def fake_init(*args: Any, **kwargs: Any) -> None:
        calls["kwargs"] = kwargs

    monkeypatch.setattr("sentry_sdk.init", fake_init)
    init_sentry(
        _settings(sentry_dsn="https://public@sentry.example/1", app_version="9.9.9")
    )
    assert calls["kwargs"]["environment"] == "production"
    assert calls["kwargs"]["release"] == "9.9.9"


def test_bad_dsn_does_not_crash_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_init(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("invalid DSN")

    monkeypatch.setattr("sentry_sdk.init", fake_init)
    result = init_sentry(_settings(sentry_dsn="https://public@sentry.example/1"))
    assert result is False  # degraded gracefully


def test_scrubber_removes_sensitive_headers() -> None:
    event: dict[str, Any] = {
        "request": {
            "url": "https://example.com/api/v1/auth/login",
            "headers": {
                "authorization": "Bearer live-secret",
                "cookie": "session=live-secret-cookie",
                "content-type": "application/json",
                "x-api-key": "live-api-key",
            },
            "data": '{"password": "live-password"}',
        },
        "extra": {"password_reset_token": "live-token"},
    }
    out = scrub_sentry_event(event, None)
    request = out["request"]
    assert request["headers"]["authorization"] == "[Filtered]"
    assert request["headers"]["cookie"] == "[Filtered]"
    assert request["headers"]["x-api-key"] == "[Filtered]"
    assert request["headers"]["content-type"] == "application/json"  # kept
    assert "data" not in request  # request body dropped entirely
    assert out["extra"]["password_reset_token"] == "[Filtered]"
