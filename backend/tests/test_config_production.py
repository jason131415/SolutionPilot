"""RC1 P0-04 — production configuration fail-fast.

APP_ENV=production must fail at startup when critical variables are missing,
instead of booting a server that "looks up" and misbehaves on first use
(SECRET_KEY would fail closed on first login; LLM_API_KEY would silently
degrade every agent to the rule engine). Development mode must never validate.
"""
import pytest

from app.core.config import Settings, validate_production_settings


def _production_settings(**overrides: object) -> Settings:
    kwargs: dict[str, object] = dict(
        _env_file=None,
        app_env="production",
        secret_key="x" * 64,
        llm_api_key="sk-test",
        smtp_host="smtp.example.com",
    )
    kwargs.update(overrides)
    return Settings(**kwargs)  # type: ignore[arg-type]


def test_development_mode_never_validates() -> None:
    s = Settings(
        _env_file=None,
        app_env="development",
        secret_key="",
        llm_api_key="",
        smtp_host="",
    )
    assert validate_production_settings(s) == []


def test_production_missing_secret_key_raises() -> None:
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        validate_production_settings(_production_settings(secret_key=""))


def test_production_missing_llm_api_key_raises() -> None:
    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        validate_production_settings(_production_settings(llm_api_key=""))


def test_production_missing_smtp_returns_warning() -> None:
    problems = validate_production_settings(_production_settings(smtp_host=""))
    assert any("SMTP_HOST" in p for p in problems)


def test_production_complete_config_has_no_problems() -> None:
    assert validate_production_settings(_production_settings()) == []
