"""Clarification duplicate-control regression tests (2026-09-15).

Covers:
- normalize_question / is_duplicate_question helpers (deterministic).
- fallback path: a manually created near-duplicate suppresses the template
  question for the same dimension.
- LLM path: the `why` field from the LLM output is persisted (field-name
  fix: schema used `reason` while the model returns `why`), rephrased
  duplicates are dropped, and the existing clarification list is injected
  into the LLM context so covered dimensions are not re-asked.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.services.clarifications import is_duplicate_question, normalize_question


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"ClarDedup-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )


# ---- helpers ---------------------------------------------------------------


def test_normalize_question_strips_noise_and_unifies_digits() -> None:
    assert normalize_question("100并发用户是峰值还是常态？未来1-2年扩容预期（如100人）？") == \
        normalize_question("100并发用户是峰值还是常态 未来1-2年扩容预期(如100人)")
    # digit runs unify: "100并发" and "200并发" share the same shape
    assert normalize_question("支持 100 并发？") == normalize_question("支持 200 并发")


def test_is_duplicate_question_true_for_rephrased() -> None:
    assert is_duplicate_question(
        "100并发用户是峰值还是常态？未来1-2年是否有扩容预期（如用户数、文档量增长）？",
        "100并发用户是峰值还是均值？未来1-2年是否有扩容预期（如扩展到全公司）？",
    )
    assert is_duplicate_question(
        "项目的预算范围是多少（含一次性建设与年度运维）？",
        "项目的预算范围是多少？",
    )
    # byte-identical after normalization (punctuation/whitespace only)
    assert is_duplicate_question("预算范围？", "预算范围？")


def test_is_duplicate_question_false_for_distinct() -> None:
    assert not is_duplicate_question(
        "首批需要支持的最大并发用户数大约是多少？",
        "目标用户规模与预期并发量是多少？",
    )
    assert not is_duplicate_question(
        "是否需要与CRM/工单系统集成？",
        "知识库是否需要支持统计分析（如热门问题、检索日志）？",
    )
    assert not is_duplicate_question(
        "项目预算范围与期望上线时间节点是怎样的？是否分阶段交付？",
        "本项目的预算范围或投入量级大致是多少？",
    )


# ---- fallback path ---------------------------------------------------------


def test_generate_clarifications_skips_similar_manual_item(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要集成 ERP 系统。")
        # manually create a near-duplicate of the template budget question
        client.post(
            f"/api/v1/projects/{pid}/clarifications",
            json={"question": "项目的预算范围是多少？", "priority": "high"},
        )
        resp = client.post(f"/api/v1/projects/{pid}/clarifications/generate")
        assert resp.status_code == 201
        questions = [c["question"] for c in resp.json()]
        # budget dimension must not be re-asked (similar question exists)
        assert not any("预算范围" in q and "运维" in q for q in questions)
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- LLM path --------------------------------------------------------------


class _FakeChatResult:
    prompt_tokens = 10
    completion_tokens = 10


def _configure_fake_llm(
    monkeypatch: pytest.MonkeyPatch,
    payload: dict,
    dedupe_keep: object = [],
) -> None:
    from app.ai import llm_client as llm_mod

    def fake_chat_json(self, messages, max_tokens=2048, temperature=0.2, **kw):
        system = messages[0]["content"] if messages else ""
        if "语义去重" in system:
            return _FakeChatResult(), {"keep": dedupe_keep}
        return _FakeChatResult(), payload

    monkeypatch.setattr(llm_mod.LLMClient, "configured", property(lambda self: True))
    monkeypatch.setattr(llm_mod.LLMClient, "chat_json", fake_chat_json)


def test_llm_path_persists_why_and_dedups(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要支持内部知识问答与权限控制。")
        # existing question that the LLM output re-asks with different wording
        client.post(
            f"/api/v1/projects/{pid}/clarifications",
            json={
                "question": "100并发用户是峰值还是常态？未来1-2年是否有扩容预期（如用户数、文档量增长）？",
                "priority": "medium",
            },
        )
        payload = {
            "clarifications": [
                {
                    "title": "并发峰值口径",
                    "question": "100并发用户是峰值还是均值？未来1-2年是否有扩容预期（如扩展到全公司）？",
                    "why": "决定容量冗余度",
                    "priority": "medium",
                },
                {
                    "title": "准确率验收",
                    "question": "检索准确率的验收标准如何量化？",
                    "why": "RQ-006 验收门禁",
                    "priority": "high",
                },
            ]
        }
        # the semantic dedupe judge keeps only the genuinely new question
        _configure_fake_llm(monkeypatch, payload, dedupe_keep=[1])

        resp = client.post(f"/api/v1/projects/{pid}/clarifications/generate")
        assert resp.status_code == 201
        created = resp.json()
        # rephrased duplicate is dropped; the new dimension is kept
        assert len(created) == 1
        assert created[0]["question"] == "检索准确率的验收标准如何量化？"
        # `why` from the LLM output is persisted (field-name bug fix)
        assert created[0]["why"] == "RQ-006 验收门禁"
        assert created[0]["priority"] == "high"
        assert created[0]["status"] == "open"

        # the LLM context must contain the existing clarification list
        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert runs and runs[0]["agent_name"] == "clarification"
        assert "已提澄清问题" in runs[0]["input_context"]
        assert "100并发用户是峰值还是常态" in runs[0]["input_context"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_llm_path_dedupe_judge_failure_falls_back_to_similarity(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要支持内部知识问答。")
        client.post(
            f"/api/v1/projects/{pid}/clarifications",
            json={
                "question": "100并发用户是峰值还是常态？未来1-2年是否有扩容预期（如用户数、文档量增长）？",
                "priority": "medium",
            },
        )
        payload = {
            "clarifications": [
                {
                    "title": "并发峰值口径",
                    "question": "100并发用户是峰值还是均值？未来1-2年是否有扩容预期（如扩展到全公司）？",
                    "why": "决定容量冗余度",
                    "priority": "medium",
                },
                {
                    "title": "准确率验收",
                    "question": "检索准确率的验收标准如何量化？",
                    "why": "RQ-006 验收门禁",
                    "priority": "high",
                },
            ]
        }
        # dedupe judge returns a malformed payload -> deterministic fallback
        _configure_fake_llm(monkeypatch, payload, dedupe_keep="not-a-list")

        resp = client.post(f"/api/v1/projects/{pid}/clarifications/generate")
        assert resp.status_code == 201
        created = resp.json()
        # similarity backstop still drops the rephrased duplicate (ratio 0.735)
        assert len(created) == 1
        assert created[0]["question"] == "检索准确率的验收标准如何量化？"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_llm_path_duplicates_within_one_batch_are_deduped(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要支持内部知识问答。")
        payload = {
            "clarifications": [
                {
                    "title": "并发口径A",
                    "question": "100并发用户是峰值还是常态？",
                    "why": "容量规划",
                    "priority": "medium",
                },
                {
                    "title": "并发口径B",
                    "question": "100并发用户是峰值还是均值？",
                    "why": "容量规划",
                    "priority": "medium",
                },
            ]
        }
        # judge considers both new; the in-batch similarity check must collapse them
        _configure_fake_llm(monkeypatch, payload, dedupe_keep=[0, 1])

        resp = client.post(f"/api/v1/projects/{pid}/clarifications/generate")
        assert resp.status_code == 201
        created = resp.json()
        # two near-identical questions in one batch collapse to one
        assert len(created) == 1
        assert "峰值还是" in created[0]["question"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")
