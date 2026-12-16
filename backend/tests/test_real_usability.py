import io
import pytest
import json
from uuid import uuid4
from openpyxl import Workbook
from app.services.matrix_import import parse
from fastapi import HTTPException

API = "/api/v1"


def test_matrix_atomic_mapping_duplicate_provenance_and_auth(client):
    pid = client.post(API + "/projects", json={"name": str(uuid4())}).json()["id"]
    url = f"{API}/projects/{pid}/inputs/matrix"
    wb = Workbook()
    ws = wb.active
    ws.title = "业务需求"
    ws.append(["模块", "标题", "需求正文"])
    ws.append(["检索", "业务查询", "提供业务列表查询与关键词过滤功能。"])
    buff = io.BytesIO()
    wb.save(buff)
    data = buff.getvalue()
    preview = client.post(url, files={"file": ("矩阵.xlsx", data)})
    assert preview.status_code == 200, preview.text
    assert preview.json()["sheets"][0]["rows"][0]["row"] == 2
    wrong = {"业务需求": {"title": 0, "description": 0}}
    assert (
        client.post(
            url, files={"file": ("矩阵.xlsx", data)}, data={"mapping": json.dumps(wrong)}
        ).status_code
        == 422
    )
    assert client.get(f"{API}/projects/{pid}/requirements").json() == []
    mapping = {"业务需求": {"title": 1, "description": 2, "module": 0}}
    response = client.post(
        url, files={"file": ("矩阵.xlsx", data)}, data={"mapping": json.dumps(mapping)}
    )
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1
    again = client.post(
        url, files={"file": ("矩阵.xlsx", data)}, data={"mapping": json.dumps(mapping)}
    )
    assert again.json()["created"] == 0
    row = client.get(f"{API}/projects/{pid}/requirements").json()[0]
    assert (
        row["source_id"] == response.json()["source_id"]
        and "业务需求" in row["source_quote"]
        and '"row": 2' in row["source_quote"]
    )
    source = client.get(f"{API}/projects/{pid}/inputs/{row['source_id']}").json()
    assert row["source_quote"] in source["content"]


def test_matrix_formula_and_csv():
    wb = Workbook()
    wb.active.append(["标题", "正文"])
    wb.active.append(["查询", "=1+1"])
    b = io.BytesIO()
    wb.save(b)
    try:
        parse("bad.xlsx", b.getvalue())
        assert False
    except HTTPException as e:
        assert e.status_code == 422
    parsed = parse(
        "需求.csv", "标题,正文\n查询,提供业务列表查询与关键词过滤功能。".encode("utf-8-sig")
    )
    assert parsed["sheets"][0]["rows"][0]["row"] == 2


def test_group_fingerprint_and_high_risk_protection(client):
    pid = client.post(API + "/projects", json={"name": str(uuid4())}).json()["id"]
    prefix = f"{API}/projects/{pid}"
    source = client.post(
        prefix + "/inputs",
        json={
            "title": "原始材料",
            "content": "尽量提供业务列表查询与关键词过滤功能。\n必须满足SLA十五分钟响应。",
            "source": "customer",
        },
    ).json()
    ids = []
    for title, text in [
        ("业务列表查询", "尽量提供业务列表查询与关键词过滤功能。"),
        ("SLA", "必须满足SLA十五分钟响应。"),
    ]:
        ids.append(
            client.post(
                prefix + "/requirements",
                json={
                    "title": title,
                    "description": text,
                    "source_id": source["id"],
                    "source_quote": text,
                },
            ).json()["id"]
        )
    risks = client.get(prefix + "/requirements/review-report").json()
    assert risks[ids[0]]["obligation_types"] == ["general"]
    assert risks[ids[1]]["obligation_types"] == ["sla"]
    assert [risks[i]["risk"] for i in ids] == ["medium", "high"]
    payload = {
        "request_id": str(uuid4()),
        "requirement_ids": ids,
        "action": "confirm",
        "group_reviewed": True,
        "fingerprints": {i: risks[i]["fingerprint"] for i in ids},
    }
    result = client.post(prefix + "/requirements/batch-review", json=payload)
    assert result.json()["succeeded"] == 1 and result.json()["failed"] == 1
    assert client.post(prefix + "/requirements/batch-review", json=payload).json() == result.json()
    history = client.get(prefix + "/requirements/review-history").json()
    assert len([h for h in history if h["action"] == "group_item_review"]) == 1


def test_snapshot_restore_clears_provenance(client):
    pid = client.post(API + "/projects", json={"name": str(uuid4())}).json()["id"]
    prefix = f"{API}/projects/{pid}"
    # The test owns its input and does not depend on global Provider selection.
    source = client.post(
        prefix + "/inputs",
        json={
            "title": "来源",
            "content": "提供业务列表查询与关键词过滤功能。",
            "source": "customer",
        },
    ).json()
    client.post(
        prefix + "/requirements",
        json={
            "title": "业务查询",
            "description": source["content"],
            "source_id": source["id"],
            "source_quote": source["content"],
        },
    )
    assert client.post(prefix + "/solution/generate", json={}).status_code == 200
    assert (
        client.put(prefix + "/solution", json={"business_goal": "人工修订目标"}).status_code == 200
    )
    versions = client.get(prefix + "/solution/versions").json()
    assert versions
    target = versions[0]["id"]
    result = client.post(prefix + f"/solution/versions/{target}/restore")
    assert result.status_code == 200, result.text
    assert "重新核验" in result.json()["proof"]
    assert client.get(prefix + "/solution").json()["blueprint"]["business_goal"] != "人工修订目标"


def test_pending_cancel_scope_and_restore_guard(client, db):
    from app.models.background_job import BackgroundJob
    from app.models.solution_blueprint import SolutionBlueprint
    from app.services.solution_history import save

    pid = client.post(API + "/projects", json={"name": str(uuid4())}).json()["id"]
    db.add(SolutionBlueprint(project_id=pid, business_goal="原始目标"))
    db.commit()
    save(db, pid, "原始版本")
    db.commit()
    version = client.get(f"{API}/projects/{pid}/solution/versions").json()[0]["id"]
    pending = BackgroundJob(
        project_id=pid,
        job_type="solution_generate",
        status="pending",
        payload={},
        progress=0,
        message="等待调度",
    )
    db.add(pending)
    db.commit()
    assert (
        client.post(f"{API}/projects/{pid}/solution/versions/{version}/restore").status_code == 409
    )
    assert client.post(f"{API}/projects/{pid}/jobs/{pending.id}/cancel").status_code == 200
    assert client.post(f"{API}/projects/{pid}/jobs/{pending.id}/cancel").status_code == 409
    foreign = BackgroundJob(
        project_id=pid,
        job_type="workflow_run",
        status="pending",
        payload={},
        progress=0,
        message="等待调度",
    )
    db.add(foreign)
    db.commit()
    assert client.post(f"{API}/projects/{pid}/jobs/{foreign.id}/cancel").status_code == 409
    foreign.status = "failed"
    db.commit()
    assert (
        client.post(f"{API}/projects/{pid}/solution/versions/{version}/restore").status_code == 200
    )


def test_timed_report_preserves_existing_response(client):
    pid = client.post(API + "/projects", json={"name": str(uuid4())}).json()["id"]
    path = f"{API}/projects/{pid}/requirements/review-report"
    original = client.get(path).json()
    timed = client.get(path + "?compact=true&timed=true").json()
    assert timed["risks"] == original and timed["elapsed_ms"] >= 0


def test_candidate_upper_bound_preserves_directional_similarity():
    import random
    from difflib import SequenceMatcher
    from app.services.requirement_review import _relations

    rng = random.Random(20261025)
    texts = ["统一身份和事项协同服务提供查询筛选和接口鉴权能力"]
    for i in range(35):
        text = list(texts[0])
        for _ in range(i % 4):
            text[rng.randrange(len(text))] = rng.choice("事务组织人员资料事件")
        texts.append("".join(text))
    snapshot = tuple((str(i), f"RQ-{i}", text) for i, text in enumerate(texts))
    result = _relations(snapshot)
    for i, left in enumerate(texts):
        related = {oid for oid, _code, _kind in result[str(i)]}
        for j, right in enumerate(texts):
            if i != j:
                assert (str(j) in related) == (
                    left == right or SequenceMatcher(None, left, right).ratio() >= 0.93
                )


@pytest.fixture
def db():
    from app.core.database import SessionLocal

    with SessionLocal() as session:
        assert str(session.bind.url.database).endswith("_test")
        yield session


def test_document_edit_retains_only_its_own_architecture_snapshot(client, db):
    from app.models.document import Document
    from app.services.documents import compute_source_fingerprint
    from app.services.proposal_diagram import snapshot, MARK

    pid = client.post(API + "/projects", json={"name": str(uuid4())}).json()["id"]
    marker = snapshot([], [], [], pid)
    original = Document(
        project_id=pid,
        doc_type="technical_proposal",
        title="方案",
        content="# 方案\n" + marker,
        version="1.0",
        source_type="manual",
        source_hash=compute_source_fingerprint(db, pid),
        verification_status="pending",
        missing_facts=[],
    )
    db.add(original)
    db.commit()
    saved = client.put(
        f"{API}/projects/{pid}/documents/{original.id}",
        json={
            "content": "# 人工修改\n<!-- SP_ARCH:Zm9yZWlnbg== -->",
            "source_hash": original.source_hash,
        },
    )
    assert saved.status_code == 200, saved.text
    assert MARK.findall(saved.json()["content"]) == MARK.findall(original.content)
