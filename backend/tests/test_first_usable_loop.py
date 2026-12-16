"""产品闭环安全契约：风险不是确认，版本不是发布资格。"""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.demo_scenarios import dataset

API = "/api/v1"


def project(client):
    return client.post(f"{API}/projects", json={"name": f"usable-{uuid4()}"}).json()["id"]


def test_batch_risk_idempotence_and_local_invalidation(client, monkeypatch):
    monkeypatch.setattr("app.services.demo_scenarios.get_settings", lambda: type("S", (), {"app_env": "test", "llm_provider": "fake"})())
    pid = project(client)
    prefix = f"{API}/projects/{pid}/requirements"
    assert client.post(prefix + "/demo-import/qinglan").status_code == 200
    rows = client.get(prefix).json()
    report = client.get(prefix + "/review-report").json()
    assert all(r["status"] == "proposed" for r in rows)
    assert all(r["risk"] == "high" for r in report.values())
    payload = {"request_id": str(uuid4()), "requirement_ids": [r["id"] for r in rows], "action": "confirm",
               "fingerprints": {rid: r["fingerprint"] for rid, r in report.items()}}
    result = client.post(prefix + "/batch-review", json=payload)
    assert result.status_code == 200
    assert result.json()["succeeded"] == 0 and result.json()["failed"] == 9
    assert client.post(prefix + "/batch-review", json=payload).json() == result.json()
    first, second = rows[:2]
    assert client.post(prefix + f"/{first['id']}/confirm").status_code == 200
    assert client.post(prefix + f"/{second['id']}/confirm").status_code == 200
    edited = client.put(prefix + f"/{first['id']}", json={"description": first["description"] + " 请核对。"})
    assert edited.json()["status"] == "proposed"
    assert client.get(prefix + f"/{second['id']}").json()["status"] == "confirmed"
    other = project(client)
    foreign = client.post(f"{API}/projects/{other}/inputs", json={"title": "other", "content": "外部来源", "source": "customer"}).json()
    assert client.put(prefix + f"/{first['id']}", json={"source_id": foreign["id"]}).status_code == 422
    assert len(client.get(prefix + "/review-history").json()) == 5


def test_low_risk_batch_stale_snapshot_and_restore(client):
    pid = project(client)
    prefix = f"{API}/projects/{pid}"
    source = client.post(prefix + "/inputs", json={"title": "客户原文", "source": "customer", "content": "提供业务列表查询与关键词过滤功能。"}).json()
    payload = {"title": "业务查询", "description": source["content"], "source_id": source["id"], "source_quote": source["content"], "category": "functional"}
    req = client.post(prefix + "/requirements", json=payload).json()
    report = client.get(prefix + "/requirements/review-report").json()
    assert report[req["id"]]["risk"] == "low"
    action = {"request_id": str(uuid4()), "requirement_ids": [req["id"]], "action": "confirm", "fingerprints": {req["id"]: report[req["id"]]["fingerprint"]}}
    assert client.post(prefix + "/requirements/batch-review", json=action).json()["succeeded"] == 1
    action.update(request_id=str(uuid4()), action="return")
    assert client.post(prefix + "/requirements/batch-review", json=action).json()["succeeded"] == 1
    assert client.get(prefix + "/requirements").json()[0]["status"] == "proposed"
    client.put(prefix + f"/requirements/{req['id']}", json={"description": "修改过的正文"})
    action.update(request_id=str(uuid4()), action="confirm")
    assert client.post(prefix + "/requirements/batch-review", json=action).json()["failed"] == 1


def test_new_routes_require_authentication():
    # 不使用绕过鉴权的 client fixture。
    with TestClient(app) as raw:
        for path in ("requirements/review-report", "requirements/review-history", "solution/recovery"):
            assert raw.get(f"{API}/projects/{uuid4()}/{path}").status_code == 401


def test_scale_dataset_has_300_and_source_gaps():
    rows = dataset("scale300")
    assert len(rows) == 300
    assert sum(bool(r.get("missing_source")) for r in rows) == 1


@pytest.fixture
def db():
    from app.core.database import SessionLocal
    with SessionLocal() as session:
        assert str(session.bind.url.database).endswith("_test")
        yield session


def test_document_edit_versions_stale_fence_and_verify(client, db):
    from app.models.document import Document
    from app.services.documents import compute_source_fingerprint
    pid = project(client)
    prefix = f"{API}/projects/{pid}/documents"
    current = compute_source_fingerprint(db, pid)
    old = Document(project_id=pid, doc_type="technical_proposal", title="技术方案草案",
                   content="# 草案\n原始内容", version="1.0", source_type="manual",
                   source_hash=current, verification_status="needs_review", missing_facts=[])
    db.add(old)
    db.commit()
    db.refresh(old)
    saved = client.put(prefix + f"/{old.id}", json={"content": "# 技术方案\n人工修订内容", "source_hash": current})
    assert saved.status_code == 200, saved.text
    new = saved.json()
    assert new["id"] != old.id and new["version"] == "1.1" and new["verification_status"] == "pending"
    assert client.get(prefix + f"/{old.id}").json()["content"] == old.content
    assert client.post(prefix + f"/{new['id']}/verify").json()["verification_status"] == "needs_review"
    assert client.put(prefix + f"/{new['id']}", json={"content": "x", "source_hash": "stale"}).status_code == 409
    assert client.get(prefix + f"/{new['id']}/export?format=docx").status_code == 200
    assert client.get(prefix + f"/{new['id']}").json()["verification_status"] == "needs_review"


def test_batch_foreign_project_is_denied_with_real_tokens():
    # 注册得到的真实 JWT；不使用绕过鉴权的 client fixture。
    with TestClient(app) as raw:
        def token():
            response = raw.post(API + "/auth/register", json={"email": f"usable-{uuid4()}@example.com", "password": "Usable-Test-2026!", "display_name": "审核测试用户"})
            assert response.status_code in (200, 201), response.text
            return {"Authorization": "Bearer " + response.json()["access_token"]}
        owner, outsider = token(), token()
        pid = raw.post(API + "/projects", json={"name": "私有批量审核项目"}, headers=owner).json()["id"]
        req = raw.post(f"{API}/projects/{pid}/requirements", json={"title": "待绑定需求"}, headers=owner).json()
        payload = {"request_id": str(uuid4()), "requirement_ids": [req["id"]], "action": "confirm", "fingerprints": {}}
        assert raw.post(f"{API}/projects/{pid}/requirements/batch-review", json=payload, headers=outsider).status_code == 404
        assert raw.get(f"{API}/projects/{pid}/requirements/review-history", headers=outsider).status_code == 404
        assert raw.get(f"{API}/projects/{pid}/requirements", headers=owner).json()[0]["status"] == "proposed"


def test_concurrent_retry_and_source_edit_are_serialized(client):
    from concurrent.futures import ThreadPoolExecutor
    pid = project(client)
    prefix = f"{API}/projects/{pid}"
    source = client.post(prefix + "/inputs", json={"title": "原始来源", "content": "提供业务数据查询和列表展示功能。", "source": "customer"}).json()
    req = client.post(prefix + "/requirements", json={"title": "业务数据查询", "description": source["content"], "source_id": source["id"], "source_quote": source["content"]}).json()
    info = client.get(prefix + "/requirements/review-report").json()[req["id"]]
    payload = {"request_id": str(uuid4()), "requirement_ids": [req["id"]], "action": "confirm", "fingerprints": {req["id"]: info["fingerprint"]}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [f.result(timeout=15) for f in [pool.submit(client.post, prefix + "/requirements/batch-review", json=payload) for _ in range(2)]]
    assert all(r.status_code == 200 for r in results)
    assert results[0].json() == results[1].json()
    assert len(client.get(prefix + "/requirements/review-history").json()) == 1
    # 同时撤回重审和更新来源，无论谁先取锁，都不得留下旧来源的有效确认。
    payload["request_id"] = str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(client.post, prefix + "/requirements/batch-review", json=payload),
                   pool.submit(client.put, prefix + f"/inputs/{source['id']}", json={"content": "客户已修改要求，原业务查询范围待复核。"})]
        results = [f.result(timeout=15) for f in futures]
    assert all(r.status_code == 200 for r in results)
    assert client.get(prefix + "/requirements").json()[0]["status"] == "proposed"


def test_scope_conflicts_are_linked_to_the_same_named_system():
    from types import SimpleNamespace as N
    from app.services.requirement_review import assess
    texts = ["城市大脑整体集成不属于本期范围。", "城市大脑整体集成纳入本期交付，与排除条款存在冲突。", "SSO对接纳入本期交付。"]
    rows = [N(id=str(i), code=f"RQ-{i+1:03d}", title=t, description=t, category="integration", priority="P1", source_id="source", source_quote=t, assumption=None, status="proposed") for i,t in enumerate(texts)]
    result = assess(rows, {"source": N(title="客户材料", content="\n".join(texts))})
    assert any(r["id"] == "1" and r["kind"] == "范围冲突" for r in result["0"]["related"])
    assert any(r["id"] == "0" and r["kind"] == "范围冲突" for r in result["1"]["related"])
    assert not any(r["kind"] == "范围冲突" for r in result["2"]["related"])
