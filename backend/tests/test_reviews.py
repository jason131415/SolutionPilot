import uuid

from fastapi.testclient import TestClient


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"RevTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> None:
    client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )


SAMPLE_CONTENT = (
    "客户需要建立企业级 AI 知识助手，覆盖 5000 名员工。\n"
    "必须集成 SharePoint、Confluence、ERP、CRM 系统。\n"
    "需要支持内部知识问答与文档检索。\n"
    "要求数据不出域，符合安全合规要求。\n"
    "关注私有化部署，预算有限，希望在 3 个月内上线。"
)


def _prepare_full(client: TestClient, pid: str) -> None:
    _add_input(client, pid, SAMPLE_CONTENT)
    client.post(f"/api/v1/projects/{pid}/requirements/analyze")
    client.post(f"/api/v1/projects/{pid}/clarifications/generate")
    client.post(f"/api/v1/projects/{pid}/risks/generate")
    client.post(f"/api/v1/projects/{pid}/solution/generate")
    client.post(f"/api/v1/projects/{pid}/ai-design/generate")


# ---- structured output (spec §10.1) ---------------------------------------


def test_review_structured_output_shape(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare_full(client, pid)
        resp = client.post(f"/api/v1/projects/{pid}/review")
        assert resp.status_code == 201
        r = resp.json()
        assert 0 <= r["overall_score"] <= 100
        scores = r["scores"]
        assert set(scores) == {"requirement_coverage", "security", "delivery_feasibility"}
        for v in scores.values():
            assert 0 <= v <= 100
        # overall = weighted average of the three dimensions
        expected = round(
            scores["requirement_coverage"] * 0.4
            + scores["security"] * 0.3
            + scores["delivery_feasibility"] * 0.3
        )
        assert r["overall_score"] == expected
        assert r["status"] == "open"
        assert r["findings"]
        for f in r["findings"]:
            assert f["severity"] in {"high", "medium", "low"}
            assert f["title"] and f["description"] and f["recommendation"]
        # findings ordered high → low
        order = {"high": 0, "medium": 1, "low": 2}
        sevs = [order[f["severity"]] for f in r["findings"]]
        assert sevs == sorted(sevs)
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_review_flags_missing_requirements(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        r = client.post(f"/api/v1/projects/{pid}/review").json()
        assert r["scores"]["requirement_coverage"] == 40
        titles = [f["title"] for f in r["findings"]]
        assert any("缺少已提取需求" in t for t in titles)
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_review_flags_open_clarifications_and_risks(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        # security dimension covered (→ critical compliance risk) but budget /
        # timeline / integrations / scale uncovered (→ open clarifications)
        _add_input(
            client,
            pid,
            "客户需要建立企业级 AI 知识助手，需要支持内部知识问答，要求数据不出域、符合合规要求。",
        )
        client.post(f"/api/v1/projects/{pid}/requirements/analyze")
        clars = client.post(f"/api/v1/projects/{pid}/clarifications/generate").json()
        assert clars, "fixture must leave open clarifications"
        client.post(f"/api/v1/projects/{pid}/risks/generate")
        r = client.post(f"/api/v1/projects/{pid}/review").json()
        titles = " ".join(f["title"] for f in r["findings"])
        assert "澄清问题未回答" in titles
        assert "Critical 风险" in titles
        assert any("Blueprint" in f["title"] for f in r["findings"])
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- history / lifecycle --------------------------------------------------


def test_review_history_newest_first(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare_full(client, pid)
        r1 = client.post(f"/api/v1/projects/{pid}/review").json()
        r2 = client.post(f"/api/v1/projects/{pid}/review").json()
        listed = client.get(f"/api/v1/projects/{pid}/reviews").json()
        assert [r["id"] for r in listed] == [r2["id"], r1["id"]]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_acknowledge_review(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare_full(client, pid)
        rid = client.post(f"/api/v1/projects/{pid}/review").json()["id"]
        resp = client.post(f"/api/v1/reviews/{rid}/acknowledge")
        assert resp.status_code == 200
        assert resp.json()["status"] == "acknowledged"
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_clarify_finding_creates_clarification(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        review = client.post(f"/api/v1/projects/{pid}/review").json()
        idx = next(
            i for i, f in enumerate(review["findings"]) if "缺少已提取需求" in f["title"]
        )
        resp = client.post(
            f"/api/v1/projects/{pid}/reviews/{review['id']}/clarify",
            json={"finding_index": idx},
        )
        assert resp.status_code == 201
        clar = resp.json()
        assert clar["status"] == "open"
        assert review["findings"][idx]["title"] in clar["question"]
        assert clar["priority"] == "critical"  # high severity → critical
        listed = client.get(f"/api/v1/projects/{pid}/clarifications").json()
        assert any(c["id"] == clar["id"] for c in listed)
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_clarify_finding_index_out_of_range_422(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare_full(client, pid)
        rid = client.post(f"/api/v1/projects/{pid}/review").json()["id"]
        resp = client.post(
            f"/api/v1/projects/{pid}/reviews/{rid}/clarify",
            json={"finding_index": 99},
        )
        assert resp.status_code == 422
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_review_project_not_found_404(client: TestClient) -> None:
    assert client.post("/api/v1/projects/nope/review").status_code == 404


def test_dashboard_includes_latest_review_score(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _prepare_full(client, pid)
        review = client.post(f"/api/v1/projects/{pid}/review").json()
        overview = client.get("/api/v1/dashboard/overview").json()
        # the project row carries its latest review score
        row = next(p for p in overview["projects"] if p["id"] == pid)
        assert row["latest_review_score"] == review["overall_score"]
        # avg is a number in [0, 100] (other projects may exist in the shared DB)
        assert overview["stats"]["avg_review_score"] is not None
        assert 0 <= overview["stats"]["avg_review_score"] <= 100
    finally:
        client.delete(f"/api/v1/projects/{pid}")
