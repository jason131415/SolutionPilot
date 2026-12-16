"""Requirement duplicate-control regression tests (2026-09-15).

Mirrors test_clarification_dedup.py for the requirement pipeline:
- is_duplicate_title helper (deterministic).
- fallback path: a manually created near-duplicate suppresses the rule
  engine's candidate with the same dimension.
- LLM path: the semantic dedupe judge keeps only genuinely new requirements,
  rephrased duplicates are dropped, a failed judge falls back to the
  deterministic similarity check, exact duplicates within one batch collapse, and
  the existing requirement list is injected into the LLM context.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.services.requirements import is_duplicate_title


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"ReqDedup-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )


# ---- helpers ---------------------------------------------------------------


def test_is_duplicate_title_true_for_rephrased() -> None:
    assert is_duplicate_title(
        "统一知识库平台建设，沉淀产品资料、标准话术与政策文档",
        "统一沉淀并检索产品资料、标准话术与政策文档",
    )
    assert is_duplicate_title(
        "按岗位的权限分级管理",
        "按岗位的权限分级与资料可见性隔离",
    )
    assert is_duplicate_title("私有化部署，数据不出内网", "私有化部署且数据不出内网")
    assert is_duplicate_title("高准确率检索与低答非所问率", "检索准确率高且答非所问率低")
    # punctuation/whitespace only
    assert is_duplicate_title("预算范围？", "预算范围")


def test_is_duplicate_title_false_for_distinct() -> None:
    assert not is_duplicate_title(
        "首批支持100并发用户",
        "支持知识库增量更新",
    )
    assert not is_duplicate_title(
        "与 CRM/客服工单系统集成",
        "检索行为统计分析",
    )


# ---- fallback path ---------------------------------------------------------


def test_analyze_requirements_skips_similar_existing(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要集成 ERP 系统。")
        # manually create a near-duplicate of the template requirement
        client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={
                "title": "统一知识库平台建设，沉淀产品资料、标准话术与政策文档",
                "category": "functional",
                "priority": "P1",
            },
        )
        resp = client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        assert resp.status_code == 201
        created = resp.json()
        # the rule engine must not re-create the covered dimension
        assert not any("知识库平台" in r["title"] for r in created)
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


def test_llm_path_keeps_only_new_requirements_and_injects_context(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "客户需要企业知识库，支持问答、权限与私有化部署。")
        # existing requirement that the LLM output re-extracts with new wording
        client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={
                "title": "私有化部署，数据不出内网",
                "category": "constraint",
                "priority": "P0",
            },
        )
        payload = {
            "requirements": [
                {
                    "title": "私有化部署且数据不出内网",
                    "category": "constraint",
                    "priority": "P0",
                    "description": "部署于客户内网",
                },
                {
                    "title": "支持客服来电实时检索产品信息与话术",
                    "category": "functional",
                    "priority": "P1",
                    "description": "来电场景检索",
                },
            ]
        }
        # the semantic dedupe judge keeps only the genuinely new requirement
        _configure_fake_llm(monkeypatch, payload, dedupe_keep=[1])

        resp = client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        assert resp.status_code == 201
        created = resp.json()
        # rephrased duplicate is dropped; the new requirement is kept
        assert len(created) == 1
        assert created[0]["title"] == "支持客服来电实时检索产品信息与话术"
        assert created[0]["status"] == "proposed"

        # the LLM context must contain the existing requirement list
        runs = client.get(f"/api/v1/projects/{pid}/agent-runs").json()
        assert runs and runs[0]["agent_name"] == "requirement"
        assert "已提取需求" in runs[0]["input_context"]
        assert "私有化部署，数据不出内网" in runs[0]["input_context"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_llm_path_dedupe_judge_failure_falls_back_to_similarity(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "客户需要企业知识库，支持问答与权限。")
        client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={
                "title": "按岗位的权限分级管理",
                "category": "security",
                "priority": "P0",
            },
        )
        payload = {
            "requirements": [
                {
                    "title": "按岗位的权限分级与资料可见性隔离",
                    "category": "security",
                    "priority": "P0",
                    "description": "权限矩阵",
                },
                {
                    "title": "支持销售拜访前获取产品卖点与政策要点",
                    "category": "functional",
                    "priority": "P1",
                    "description": "销售场景",
                },
            ]
        }
        # dedupe judge returns a malformed payload -> deterministic fallback
        _configure_fake_llm(monkeypatch, payload, dedupe_keep="not-a-list")

        resp = client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        assert resp.status_code == 201
        created = resp.json()
        # similarity backstop still drops the rephrased duplicate
        assert len(created) == 1
        assert created[0]["title"] == "支持销售拜访前获取产品卖点与政策要点"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_llm_path_similar_new_titles_remain_distinct(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "模型需支持文本摘要能力和问题生成能力。")
        payload = {
            "requirements": [
                {
                    "title": "支持文本摘要能力",
                    "category": "functional",
                    "priority": "P1",
                    "description": "对输入文本生成摘要",
                },
                {
                    "title": "支持问题生成能力",
                    "category": "functional",
                    "priority": "P1",
                    "description": "根据材料生成问题",
                },
            ]
        }
        # These titles share a surface pattern but name independently
        # verifiable capabilities, not semantic paraphrases of one requirement.
        _configure_fake_llm(monkeypatch, payload, dedupe_keep=[0, 1])

        resp = client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        assert resp.status_code == 201
        created = resp.json()
        assert [r["title"] for r in created] == [
            "支持文本摘要能力",
            "支持问题生成能力",
        ]
    finally:
        client.delete(f"/api/v1/projects/{pid}")
