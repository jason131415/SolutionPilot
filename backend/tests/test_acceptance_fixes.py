"""Regression tests for codex acceptance report (2026-09-08) fixes.

Covers A01 (human-edit protection), A03 (requirement-link validation),
A05 (key_integrations object contract), A06 (Chinese-title export headers),
A07 (corrupted upload 4xx), A08 (category union + source_id persistence).
"""
import io
import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient, name: str = "AccTest") -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"{name}-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


SAMPLE = (
    "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
    "必须集成 SharePoint、Confluence、ERP、CRM 系统。\n"
    "要求数据不出域，符合安全合规要求，关注私有化部署。"
)


def _prepare(client: TestClient, pid: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": SAMPLE, "source": "customer"},
    )
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    client.post(f"/api/v1/projects/{pid}/clarifications/generate")
    client.post(f"/api/v1/projects/{pid}/risks/generate")


# ---- A01: human-edit protection -------------------------------------------


def test_a01_manual_blueprint_edit_survives_regeneration(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        client.post(f"/api/v1/projects/{pid}/solution/generate")
        edited = client.put(
            f"/api/v1/projects/{pid}/solution",
            json={"business_goal": "人工审定的商业目标", "security_approach": "人工定稿：零信任"},
        )
        assert edited.status_code == 200
        assert edited.json()["human_edited"] is True
        regenerated = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        bp = regenerated["blueprint"]
        assert bp["business_goal"] == "人工审定的商业目标"
        assert bp["security_approach"] == "人工定稿：零信任"
        assert bp["human_edited"] is True
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_a01_unedited_blueprint_still_regenerates(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        first = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        regenerated = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        assert regenerated["blueprint"]["human_edited"] is False
        assert regenerated["blueprint"]["business_goal"] == first["blueprint"]["business_goal"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- A03: requirement-link validation -------------------------------------


def test_a03_component_link_invalid_id_422(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/components",
            json={
                "name": "Bad Link",
                "type": "backend",
                "related_requirement_ids": ["00000000-0000-0000-0000-000000000000"],
            },
        )
        assert resp.status_code == 422
        assert "related_requirement_ids" in resp.json()["detail"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_a03_component_link_cross_project_422(client: TestClient) -> None:
    pid_a = _make_project(client)
    pid_b = _make_project(client)
    try:
        _prepare(client, pid_a)
        _prepare(client, pid_b)
        req_a = client.get(f"/api/v1/projects/{pid_a}/requirements").json()[0]["id"]
        resp = client.post(
            f"/api/v1/projects/{pid_b}/components",
            json={
                "name": "Cross Project",
                "type": "backend",
                "related_requirement_ids": [req_a],
            },
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid_a}")
        client.delete(f"/api/v1/projects/{pid_b}")


def test_a03_component_valid_link_accepted(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        req = client.get(f"/api/v1/projects/{pid}/requirements").json()[0]
        resp = client.post(
            f"/api/v1/projects/{pid}/components",
            json={
                "name": "Linked",
                "type": "backend",
                "related_requirement_ids": [req["id"]],
            },
        )
        assert resp.status_code == 201
        assert resp.json()["related_requirement_ids"] == [req["id"]]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- A05: key_integrations object contract ---------------------------------


def test_a05_generated_integrations_are_objects(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        bp = client.post(f"/api/v1/projects/{pid}/solution/generate").json()["blueprint"]
        assert bp["key_integrations"]
        for item in bp["key_integrations"]:
            assert isinstance(item, dict)
            assert item["name"]
            assert item["purpose"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_a05_solution_plan_accepts_object_integrations(client: TestClient) -> None:
    from app.agents.solution_agent import SolutionPlan

    plan = SolutionPlan.model_validate(
        {
            "business_goal": "g",
            "key_integrations": [{"name": "SharePoint", "purpose": "文档接入"}],
            "components": [{"name": "KB", "type": "data", "related_requirement_ids": []}],
        }
    )
    assert plan.key_integrations[0].name == "SharePoint"
    assert plan.key_integrations[0].purpose == "文档接入"


# ---- A06: Chinese-title export headers -------------------------------------


def test_a06_chinese_title_export_uses_rfc5987(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        docs = client.post(
            f"/api/v1/projects/{pid}/documents/generate",
            json={"doc_type": "executive_summary"},
        )
        assert docs.status_code == 201
        doc_id = docs.json()["id"]
        resp = client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/export?format=md")
        assert resp.status_code == 200
        disposition = resp.headers["content-disposition"]
        assert "filename*=UTF-8''" in disposition
        assert "attachment" in disposition
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- A07: corrupted upload -> 4xx ------------------------------------------


def test_a07_corrupted_pdf_upload_is_a_readable_4xx(client: TestClient) -> None:
    """A07's guarantee: a bad upload yields a readable client error, never a 500.

    Sprint 32 split this into the two cases it always conflated. The original
    test sent plain text under a `.pdf` name and asserted 422; content sniffing
    now makes that specific case **415**, because the bytes are not a PDF at
    all rather than a PDF that failed to parse. Both are 4xx, so the A07
    contract holds — and the two failure modes are now told apart instead of
    being collapsed into one code.
    """
    pid = _make_project(client)
    try:
        # (a) content does not match the declared type -> 415
        wrong_type = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={"file": ("broken.pdf", io.BytesIO(b"not a real pdf at all"), "application/pdf")},
            data={"source": "customer"},
        )
        assert wrong_type.status_code == 415, wrong_type.text

        # (b) a genuine PDF header followed by garbage -> parses, then fails -> 422
        corrupt = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={
                "file": (
                    "corrupt.pdf",
                    io.BytesIO(b"%PDF-1.4\nthis is not a valid pdf body"),
                    "application/pdf",
                )
            },
            data={"source": "customer"},
        )
        assert corrupt.status_code == 422, corrupt.text
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- A08: category union + source_id ---------------------------------------


def test_a08_llm_categories_persisted(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        reqs = client.get(f"/api/v1/projects/{pid}/requirements").json()
        assert reqs
        for r in reqs:
            assert r["category"] in {
                "functional", "non_functional", "constraint", "business",
                "security", "integration", "compliance",
            }
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_a08_manual_edit_accepts_new_categories(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        req = client.get(f"/api/v1/projects/{pid}/requirements").json()[0]
        resp = client.put(
            f"/api/v1/projects/{pid}/requirements/{req['id']}",
            json={"category": "security"},
        )
        assert resp.status_code == 200
        assert resp.json()["category"] == "security"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- Post-acceptance blockers: component synonym dedupe ---------------------


def test_component_name_duplicate_variants() -> None:
    from app.services.solution import component_name_duplicate

    assert component_name_duplicate("Integration Gateway", ["Integration Gateway"]) is True
    assert component_name_duplicate("API 网关", ["api-网关"]) is True  # normalized separators
    assert component_name_duplicate("集成网关", ["统一集成网关"]) is True  # containment
    assert component_name_duplicate("统一集成网关", ["集成网关"]) is True
    assert component_name_duplicate("Gateway", ["API Gateway"]) is True
    assert component_name_duplicate("日志服务", ["日志服务中心"]) is True
    assert component_name_duplicate("通知服务", ["日志服务"]) is False
    assert component_name_duplicate(
        "Unified Integration Layer", ["统一集成层"]
    ) is False  # CN/EN genuinely distinct


def test_llm_solution_skips_synonym_components(
    client: TestClient, monkeypatch
) -> None:
    """LLM regeneration must not inflate components with synonym names."""
    from app.agents import solution_agent
    from app.core.database import SessionLocal

    def fake_run_llm(self, db, project_id, task, input_context, max_tokens=4096):
        return "success", {
            "business_goal": "g",
            "key_integrations": [],
            "components": [
                {
                    "name": "集成网关",
                    "type": "integration",
                    "description": "统一接入层",
                    "related_requirement_ids": [],
                },
                {
                    "name": "统一集成网关",
                    "type": "integration",
                    "description": "同义重复，应被去重",
                    "related_requirement_ids": [],
                },
                {
                    "name": "日志服务",
                    "type": "backend",
                    "description": "与既有日志服务中心同义",
                    "related_requirement_ids": [],
                },
            ],
        }, None

    monkeypatch.setattr(solution_agent.SolutionAgent, "run_llm", fake_run_llm)
    pid = _make_project(client)
    db = SessionLocal()
    try:
        _prepare(client, pid)
        client.post(
            f"/api/v1/projects/{pid}/components",
            json={"name": "日志服务中心", "type": "backend"},
        )
        result = solution_agent.run_solution_agent(db, pid)
        names = [c.name for c in result["components"]]
        created = [c.name for c in result["created_components"]]
        assert created == ["集成网关"]
        assert names.count("集成网关") == 1
        assert names.count("统一集成网关") == 0
        assert "日志服务中心" in names
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


# ---- 全量重建（rebuild=True）：清掉旧组件后按本次规划重建 --------------------


def test_solution_rebuild_clears_old_components(client: TestClient) -> None:
    """默认增量保留旧组件；rebuild=True 清空旧组件（含人工新增），组件全部来自本次生成。"""
    pid = _make_project(client)
    try:
        _prepare(client, pid)
        first = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        assert first["components"], "规则引擎生成应产出组件"
        client.post(
            f"/api/v1/projects/{pid}/components",
            json={"name": "人工旧组件", "type": "backend"},
        )
        # 默认：增量合并，旧组件保留
        merged = client.post(f"/api/v1/projects/{pid}/solution/generate").json()
        merged_names = [c["name"] for c in merged["components"]]
        assert "人工旧组件" in merged_names
        # 全量重建：旧组件被清掉，剩余组件全部来自本次生成
        rebuilt = client.post(
            f"/api/v1/projects/{pid}/solution/generate", json={"rebuild": True}
        ).json()
        rebuilt_names = [c["name"] for c in rebuilt["components"]]
        created_names = [c["name"] for c in rebuilt["created_components"]]
        assert "人工旧组件" not in rebuilt_names
        assert sorted(rebuilt_names) == sorted(created_names)
        assert rebuilt_names
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_solution_agent_rebuild_replaces_components_llm_path(
    client: TestClient, monkeypatch
) -> None:
    """LLM 成功路径下 rebuild=True 同样先清旧组件，再按规划落新组件。"""
    from app.agents import solution_agent
    from app.core.database import SessionLocal

    def fake_run_llm(self, db, project_id, task, input_context, max_tokens=4096):
        return "success", {
            "business_goal": "g",
            "key_integrations": [],
            "components": [
                {"name": "全新组件甲", "type": "backend", "related_requirement_ids": []},
                {"name": "全新组件乙", "type": "data", "related_requirement_ids": []},
            ],
        }, None

    monkeypatch.setattr(solution_agent.SolutionAgent, "run_llm", fake_run_llm)
    pid = _make_project(client)
    db = SessionLocal()
    try:
        _prepare(client, pid)
        client.post(
            f"/api/v1/projects/{pid}/components",
            json={"name": "人工旧组件", "type": "backend"},
        )
        result = solution_agent.run_solution_agent(db, pid, rebuild=True)
        names = [c.name for c in result["components"]]
        created = [c.name for c in result["created_components"]]
        assert sorted(created) == ["全新组件乙", "全新组件甲"]
        assert names == created  # 重建后组件全部来自本次生成
    finally:
        db.close()
        client.delete(f"/api/v1/projects/{pid}")


# ---- Long-task JSON truncation repair --------------------------------------


def test_repair_truncated_json_variants() -> None:
    from app.ai.llm_client import _repair_truncated_json

    # intact JSON: returned as-is (round-trip through json.loads)
    assert _repair_truncated_json('{"a": 1, "b": [1, 2]}') == {"a": 1, "b": [1, 2]}
    # truncated inside a list, mid-stream
    assert _repair_truncated_json('{"a": 1, "b": [1, 2') == {"a": 1, "b": [1, 2]}
    # truncated inside a string, no newline
    assert _repair_truncated_json('{"a": "abc') == {"a": "abc"}
    # truncated multi-line: drop the partial trailing line, then close brackets
    repaired = _repair_truncated_json('{\n  "a": 1,\n  "b": [\n    1,\n    2')
    assert repaired == {"a": 1, "b": [1, 2]}
    # components array tail truncated (real acceptance failure shape)
    repaired = _repair_truncated_json(
        '{"business_goal": "g", "components": [{"name": "A", "type": "backend"}, {"name": "B", "type": "integration"}'
    )
    assert repaired == {
        "business_goal": "g",
        "components": [
            {"name": "A", "type": "backend"},
            {"name": "B", "type": "integration"},
        ],
    }
    # garbage that cannot be salvaged
    assert _repair_truncated_json("not json at all") is None


# ---- UX review P0-5: dashboard Confirmed RQ / Total must be a real ratio ----


def test_dashboard_total_requirements_is_real_denominator(client: TestClient) -> None:
    pid = _make_project(client, "UxRatio")
    try:
        client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={"title": "s", "content": SAMPLE, "source": "customer"},
        )
        # two requirements: one auto-generated via Analyze (or direct), confirm none
        client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={
                "title": "知识问答能力",
                "content": "支持 5000 员工问答",
                "category": "functional",
                "priority": "P1",
                "source_id": None,
            },
        )
        client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={
                "title": "系统集成",
                "content": "集成 SharePoint 与 CRM",
                "category": "functional",
                "priority": "P2",
                "source_id": None,
            },
        )
        dash = client.get("/api/v1/dashboard/overview").json()
        row = next(r for r in dash["projects"] if r["id"] == pid)
        assert row["total_requirements"] == 2
        assert row["confirmed_requirements"] == 0
        assert row["total_requirements"] >= row["confirmed_requirements"]
        # stats-level field exists too
        assert dash["stats"]["total_requirements"] >= 2
    finally:
        client.delete(f"/api/v1/projects/{pid}")
