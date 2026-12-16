import uuid
from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.agents.requirement_agent import run_requirement_agent


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"ReqTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    resp = client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )
    assert resp.status_code == 201


SAMPLE_CONTENT = (
    "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
    "必须集成 SharePoint、Confluence、ERP、CRM 系统。\n"
    "需要支持内部知识问答。\n"
    "要求数据不出域，符合安全合规要求。\n"
    "关注私有化部署。\n"
    "预算有限，希望在 3 个月内上线。"
)


class _FakeRun:
    def __init__(self) -> None:
        self.id = "run-fake"


@contextmanager
def _session():
    """A direct DB session that is always closed.

    This used to return a bare ``SessionLocal()`` at each call site, so the
    session was never closed: after its SELECT it stayed *idle in transaction*
    holding an ACCESS SHARE lock on ``requirements`` / ``requirement_versions``,
    and the session-level ``Base.metadata.drop_all`` teardown blocked forever on
    ``DROP TABLE requirement_versions`` — the whole suite hung at ~100% with no
    summary (reproduced 2026-09-20, ``pg_stat_activity`` showed
    ``wait_event_type=Lock`` on the DROP with an idle-in-transaction blocker).
    """
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def test_llm_requirement_persist_codes_unique(monkeypatch, client: TestClient) -> None:
    """LLM success path must persist unique sequential codes (RQ-001...)."""
    pid = _make_project(client)
    try:
        _add_input(client, pid, "客户需要 AI 助手，支持问答。")

        # Four semantically distinct requirements — natural-language titles so
        # the normalized-similarity dedup does not collapse them (a shared
        # "需求条目N：" prefix would normalize to the same "需求条目#" stem and
        # push the ratio above the 0.50 threshold, as real titles do not share
        # such a prefix).
        distinct_titles = [
            "支持知识库问答",
            "支持多轮对话",
            "支持角色权限控制",
            "支持私有化部署",
        ]

        def fake_run_llm(self, db, project_id, task, input_context):
            items = [
                {
                    "title": distinct_titles[i - 1],
                    "category": "functional",
                    "priority": "P1",
                    "description": f"desc {i}",
                }
                for i in range(1, 5)
            ]
            return "success", {"requirements": items}, _FakeRun()

        monkeypatch.setattr(
            "app.agents.requirement_agent.RequirementAgent.run_llm", fake_run_llm
        )
        with _session() as db:
            result = run_requirement_agent(db, pid)
        codes = [r.code for r in result.created]
        assert codes == ["RQ-001", "RQ-002", "RQ-003", "RQ-004"]
        # same titles again -> dedup, nothing created
        with _session() as db:
            result2 = run_requirement_agent(db, pid)
        assert [r.code for r in result2.created] == []
        # new title continues numbering after RQ-004
        def fake_run_llm2(self, db, project_id, task, input_context):
            items = [
                {
                    "title": "需求条目5：统计报表",
                    "category": "functional",
                    "priority": "P1",
                }
            ]
            return "success", {"requirements": items}, _FakeRun()

        monkeypatch.setattr(
            "app.agents.requirement_agent.RequirementAgent.run_llm", fake_run_llm2
        )
        with _session() as db:
            result3 = run_requirement_agent(db, pid)
        assert [r.code for r in result3.created] == ["RQ-005"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- requirements ---------------------------------------------------------


def test_analyze_requirements_extracts_candidates(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE_CONTENT)
        resp = client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        assert resp.status_code == 201
        items = resp.json()
        assert len(items) >= 4
        titles = " ".join(i["title"] for i in items)
        assert "知识助手" in titles
        assert "集成 SharePoint" in titles
        # every extracted item carries provenance
        for item in items:
            assert item["source_type"] == "customer_input"
            assert item["source_id"] is not None
            assert item["source_quote"]
            assert item["status"] == "proposed"
            assert 0 < item["confidence"] <= 1
            assert item["code"].startswith("RQ-")
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_analyze_requirements_dedup_and_codes(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要支持内部知识问答。需要支持内部知识问答。")
        first = client.post(f"/api/v1/projects/{pid}/requirements/analyze").json()
        second = client.post(f"/api/v1/projects/{pid}/requirements/analyze").json()
        assert len(first) == 1
        assert second == []
        codes = [i["code"] for i in client.get(f"/api/v1/projects/{pid}/requirements").json()]
        assert codes == ["RQ-001"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_analyze_requirements_codes_increment(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(
            client,
            pid,
            "需要支持 A 功能。需要支持 B 功能。需要支持 C 功能。",
        )
        items = client.post(f"/api/v1/projects/{pid}/requirements/analyze").json()
        codes = [i["code"] for i in items]
        assert len(codes) == len(set(codes))
        assert codes == [f"RQ-{n:03d}" for n in range(1, len(codes) + 1)]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_requirement_confirm_and_reject(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        created = client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "手动需求 A", "category": "functional", "priority": "P0"},
        ).json()
        rid = created["id"]
        assert created["status"] == "proposed"
        assert created["confidence"] == 1.0

        resp = client.post(f"/api/v1/projects/{pid}/requirements/{rid}/confirm")
        assert resp.status_code == 200
        assert resp.json()["status"] == "confirmed"

        resp = client.post(f"/api/v1/projects/{pid}/requirements/{rid}/reject")
        assert resp.json()["status"] == "rejected"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_requirement_partial_update(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        created = client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "X", "priority": "P1"},
        ).json()
        resp = client.put(
            f"/api/v1/projects/{pid}/requirements/{created['id']}",
            json={"priority": "P2", "assumption": "假设按 1000 并发设计"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["priority"] == "P2"
        assert body["assumption"] == "假设按 1000 并发设计"
        assert body["title"] == "X"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_requirement_validation(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "Y", "category": "bogus"},
        )
        assert resp.status_code == 422
        resp = client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": "Y", "priority": "P9"},
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_requirement_delete(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        created = client.post(
            f"/api/v1/projects/{pid}/requirements", json={"title": "Z"}
        ).json()
        resp = client.delete(f"/api/v1/projects/{pid}/requirements/{created['id']}")
        assert resp.status_code == 204
        resp = client.get(f"/api/v1/projects/{pid}/requirements/{created['id']}")
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- clarifications -------------------------------------------------------


def test_generate_clarifications_detects_gaps(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要集成 ERP 系统。")
        resp = client.post(f"/api/v1/projects/{pid}/clarifications/generate")
        assert resp.status_code == 201
        questions = [c["question"] for c in resp.json()]
        # budget + timeline + scale + deployment are uncovered
        assert any("预算范围" in q for q in questions)
        assert any("上线时间" in q for q in questions)
        assert any("用户规模" in q for q in questions)
        assert any("部署环境" in q for q in questions)
        # integrations covered → NOT generated
        assert not any("集成" in q and "清单" in q for q in questions)
        for c in resp.json():
            assert c["status"] == "open"
            assert c["why"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_clarification_answer_flow(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        created = client.post(
            f"/api/v1/projects/{pid}/clarifications",
            json={"question": "预算范围？", "priority": "high", "why": "影响选型"},
        ).json()
        cid = created["id"]
        assert created["status"] == "open"

        resp = client.post(
            f"/api/v1/projects/{pid}/clarifications/{cid}/answer",
            json={"answer": "300 万以内"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "answered"
        assert body["answer"] == "300 万以内"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_generate_clarifications_dedup(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要支持内部知识问答。")
        first = client.post(f"/api/v1/projects/{pid}/clarifications/generate").json()
        second = client.post(f"/api/v1/projects/{pid}/clarifications/generate").json()
        assert len(first) >= 4
        assert second == []
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- risks ----------------------------------------------------------------


def test_generate_risks_from_inputs(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _add_input(client, pid, SAMPLE_CONTENT)
        resp = client.post(f"/api/v1/projects/{pid}/risks/generate")
        assert resp.status_code == 201
        items = resp.json()
        titles = [r["title"] for r in items]
        assert "数据安全与权限合规风险" in titles
        assert "多系统集成复杂度风险" in titles
        assert "私有化部署与基础设施风险" in titles
        assert "交付周期与里程碑风险" in titles
        assert "预算范围不明确风险" in titles
        severity = {r["title"]: r["severity"] for r in items}
        assert severity["数据安全与权限合规风险"] == "critical"
        assert severity["多系统集成复杂度风险"] == "high"
        for r in items:
            assert r["status"] == "open"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_risk_update_status(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        created = client.post(
            f"/api/v1/projects/{pid}/risks",
            json={"title": "手动风险", "severity": "medium"},
        ).json()
        resp = client.put(
            f"/api/v1/projects/{pid}/risks/{created['id']}",
            json={"status": "mitigated", "severity": "low"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "mitigated"
        assert body["severity"] == "low"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_cross_project_isolation(client: TestClient) -> None:
    pid_a = _make_project(client)
    pid_b = _make_project(client)
    try:
        created = client.post(
            f"/api/v1/projects/{pid_a}/requirements", json={"title": "A only"}
        ).json()
        resp = client.get(f"/api/v1/projects/{pid_b}/requirements/{created['id']}")
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid_a}")
        client.delete(f"/api/v1/projects/{pid_b}")
