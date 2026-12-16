"""RC1 P0-01 — guard against LLM_MAX_PROMPT_TOKENS default drift.

Sprint 61 raised the prompt budget from 24000 to 40000 in core/config.py and
.env.example, but docker-compose.yml still fell back to 24000 — a server whose
.env lacks LLM_MAX_PROMPT_TOKENS would silently run the old, smaller budget
(tail-truncating large project contexts and regenerating invented ids). These
tests pin every source of truth to 40000 so the drift cannot return.
"""
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read(relative: str) -> str:
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def test_config_default_is_64000() -> None:
    assert "llm_max_prompt_tokens: int = 64000" in _read(
        "backend/app/core/config.py"
    )


def test_env_example_is_64000() -> None:
    assert "LLM_MAX_PROMPT_TOKENS=64000" in _read(".env.example")


def test_production_env_template_is_64000() -> None:
    assert "LLM_MAX_PROMPT_TOKENS=64000" in _read(".env.production.example")


def test_compose_fallback_is_64000() -> None:
    assert "LLM_MAX_PROMPT_TOKENS: ${LLM_MAX_PROMPT_TOKENS:-64000}" in _read(
        "docker-compose.yml"
    )


def test_no_24000_fallback_in_any_compose_file() -> None:
    compose = _read("docker-compose.yml") + _read("docker-compose.prod.yml")
    assert ":-24000" not in compose
