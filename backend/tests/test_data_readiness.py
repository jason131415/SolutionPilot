"""Sprint 64c: GET /projects/{id}/data-readiness — per-step data counts.

The overview summary card switched from *run progress* to *data readiness*:
green when a pipeline step has produced any data, grey when it has none.
These tests pin the counts contract (empty project all-zero; counts move as
requirement analysis and solution generation produce rows).
"""
import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient, name: str = "DataReadiness") -> str:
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


def test_data_readiness_empty_project_all_zero(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.get(f"/api/v1/projects/{pid}/data-readiness")
        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == pid
        for key in (
            "requirements",
            "clarifications",
            "risks",
            "blueprint",
            "components",
            "ai_design",
            "reviews",
            "poc",
            "delivery",
            "documents",
            "requirements_pending",
            "clarifications_pending",
            "risks_pending",
            "components_pending",
            "poc_pending",
            "delivery_pending",
        ):
            assert body[key] == 0, f"{key} should be 0 on a fresh project"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_data_readiness_counts_track_produced_data(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={"title": "source", "content": SAMPLE, "source": "customer"},
        )
        # requirements/analyze 回 201（Sprint 64 E2E 已知行为）。
        assert client.post(f"/api/v1/projects/{pid}/requirements/analyze").status_code in (200, 201)
        after_req = client.get(f"/api/v1/projects/{pid}/data-readiness").json()
        assert after_req["requirements"] > 0
        assert after_req["clarifications"] == 0  # 未生成的环节保持 0
        # Sprint 66: 新生成的需求全是 proposed → pending 与总数一致。
        assert after_req["requirements_pending"] == after_req["requirements"]

        assert client.post(f"/api/v1/projects/{pid}/solution/generate").status_code in (200, 201)
        after_sol = client.get(f"/api/v1/projects/{pid}/data-readiness").json()
        assert after_sol["blueprint"] == 1
        assert after_sol["components"] > 0
        assert after_sol["components_pending"] == after_sol["components"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")
