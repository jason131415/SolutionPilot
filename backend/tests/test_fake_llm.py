"""Tests for the deterministic FakeLLMClient (RC2).

Covers every safety requirement from the RC2 spec: default off, test-only
gate, production fail-fast, no real key, deterministic schema-valid output,
unchanged production client, and self-testing.
"""
from __future__ import annotations

import pytest

from app.ai.fake_llm import FakeLLMClient
from app.ai.llm_client import LLMClient, LLMError, get_llm_client
from app.agents.base_agent import load_prompt
from app.agents.clarification_agent import ClarificationPlan
from app.agents.requirement_agent import RequirementExtraction
from app.agents.review_agent import ReviewResultSchema
from app.agents.solution_agent import SolutionPlan
from app.core.config import Settings, get_settings, validate_production_settings


def _messages(prompt_version: str, user_content: str = "fixture input") -> list[dict]:
    return [
        {"role": "system", "content": load_prompt(prompt_version)},
        {"role": "user", "content": user_content},
    ]


@pytest.fixture(autouse=True)
def _reset_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore default provider settings after each test."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_provider", "")
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "llm_api_key", "")


class TestSelectionAndSafety:
    def test_default_returns_real_client(self) -> None:
        assert isinstance(get_llm_client(), LLMClient)
        assert not isinstance(get_llm_client(), FakeLLMClient)

    def test_fake_requires_test_env_development_fails_fast(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        settings = get_settings()
        monkeypatch.setattr(settings, "llm_provider", "fake")
        monkeypatch.setattr(settings, "app_env", "development")
        with pytest.raises(RuntimeError, match="test/CI-only"):
            get_llm_client()

    def test_fake_requires_test_env_production_fails_fast(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        settings = get_settings()
        monkeypatch.setattr(settings, "llm_provider", "fake")
        monkeypatch.setattr(settings, "app_env", "production")
        with pytest.raises(RuntimeError, match="test/CI-only"):
            get_llm_client()

    def test_fake_selected_in_test_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        settings = get_settings()
        monkeypatch.setattr(settings, "llm_provider", "fake")
        monkeypatch.setattr(settings, "app_env", "test")
        client = get_llm_client()
        assert isinstance(client, FakeLLMClient)

    def test_production_validation_rejects_fake(self) -> None:
        with pytest.raises(RuntimeError, match="LLM_PROVIDER=fake is not allowed"):
            validate_production_settings(
                Settings(
                    app_env="production",
                    secret_key="prod-secret",
                    llm_api_key="prod-key",
                    llm_provider="fake",
                )
            )

    def test_production_validation_passes_without_fake(self) -> None:
        problems = validate_production_settings(
            Settings(
                app_env="production",
                secret_key="prod-secret",
                llm_api_key="prod-key",
                llm_provider="",
                smtp_host="smtp.example.com",
            )
        )
        assert problems == []

    def test_fake_never_uses_real_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        settings = get_settings()
        monkeypatch.setattr(settings, "llm_provider", "fake")
        monkeypatch.setattr(settings, "app_env", "test")
        # A real-looking key configured in the environment must stay unused.
        monkeypatch.setattr(settings, "llm_api_key", "sk-really-not-a-key")
        client = get_llm_client()
        assert isinstance(client, FakeLLMClient)
        assert client.api_key == ""
        assert client.model == FakeLLMClient.MODEL


class TestDeterministicOutput:
    def test_requirement_json_is_schema_valid(self) -> None:
        client = FakeLLMClient()
        result, data = client.chat_json(_messages("requirement/v1"))
        validated = RequirementExtraction.model_validate(data)
        assert len(validated.requirements) == 3
        assert result.finish_reason == "stop"
        # Deterministic: two calls return identical bytes.
        _, data2 = client.chat_json(_messages("requirement/v1"))
        assert data == data2

    def test_solution_json_is_schema_valid(self) -> None:
        client = FakeLLMClient()
        _, data = client.chat_json(_messages("solution/v11"))
        validated = SolutionPlan.model_validate(data)
        assert any(c.name for c in validated.components)
        assert all(c.type for c in validated.components)

    def test_clarification_json_is_schema_valid(self) -> None:
        client = FakeLLMClient()
        _, data = client.chat_json(_messages("clarification/v1"))
        validated = ClarificationPlan.model_validate(data)
        assert len(validated.clarifications) >= 1

    def test_review_json_is_schema_valid(self) -> None:
        client = FakeLLMClient()
        _, data = client.chat_json(_messages("review/v1"))
        validated = ReviewResultSchema.model_validate(data)
        assert 0 <= validated.overall_score <= 100
        assert validated.findings

    def test_document_content_meets_document_contract(self) -> None:
        client = FakeLLMClient()
        result = client.chat(_messages("document/v1", "生成文档（requirement_analysis）"))
        assert result.finish_reason == "stop"
        assert len(result.content) >= 80
        assert result.content.lstrip().startswith("# ")

    def test_requirement_dedupe_keeps_all_new(self) -> None:
        client = FakeLLMClient()
        payload = (
            '{"existing": ["已有需求A"], "new": [{"index": 0, "title": "新需求B"}, '
            '{"index": 1, "title": "新需求C"}]}'
        )
        _, data = client.chat_json(_messages("requirement/dedupe_v1", payload))
        assert data == {"keep": [0, 1]}

    def test_clarification_dedupe_keeps_all_new(self) -> None:
        client = FakeLLMClient()
        payload = '{"existing": [], "new": [{"index": 0, "question": "Q1"}]}'
        _, data = client.chat_json(_messages("clarification/dedupe_v1", payload))
        assert data == {"keep": [0]}

    def test_stream_yields_delta_and_result(self) -> None:
        client = FakeLLMClient()
        pieces = list(client.chat_stream(_messages("requirement/v1")))
        assert isinstance(pieces[0], str)
        assert pieces[-1].model == FakeLLMClient.MODEL
        assert pieces[-1].finish_reason == "stop"

    def test_unsupported_prompt_fails_loudly(self) -> None:
        client = FakeLLMClient()
        with pytest.raises(LLMError, match="unsupported prompt") as excinfo:
            client.chat_json([{"role": "system", "content": "# Some New Agent – v1"}])
        assert excinfo.value.retryable is False


class TestFactoryIntegration:
    def test_agents_resolve_fake_via_factory(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.agents.requirement_agent import RequirementAgent

        settings = get_settings()
        monkeypatch.setattr(settings, "llm_provider", "fake")
        monkeypatch.setattr(settings, "app_env", "test")
        agent = RequirementAgent()
        assert isinstance(agent.llm, FakeLLMClient)

    def test_agents_resolve_real_client_by_default(self) -> None:
        from app.agents.requirement_agent import RequirementAgent

        agent = RequirementAgent()
        assert isinstance(agent.llm, LLMClient)
        assert not isinstance(agent.llm, FakeLLMClient)
