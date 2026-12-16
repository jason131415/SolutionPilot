"""RC4-A — consistency / freshness tests.

Covers (RC4 spec §15):
- dependency matrix (requirement / clarification / risk / blueprint /
  component / ai_design change → conservative downstream invalidation)
- clarification answer invalidation + rerun → fresh (§7 acceptance)
- requirement modify / confirm / reject invalidation (§8)
- risk update invalidation
- solution manual edit invalidation
- stale → recompute → fresh
- human-edited blueprint protection across recompute (§9)
- project isolation / RBAC
- Document stale/fingerprint behaviour unchanged
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionLocal
from app.main import app
from app.models.ai_design import AIDesign
from app.models.clarification import Clarification
from app.models.customer_input import CustomerInput
from app.models.delivery import DeliveryPlan
from app.models.document import Document
from app.models.poc import PoC, PoCTestCase
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.review import Review
from app.models.risk import Risk
from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import SolutionComponent
from app.services import jobs as jobs_service
from app.services.context_revision import (
    current_context_revision,
    stamp_context_rows,
)
from app.services.extraction import CLARIFICATION_TEMPLATES

API = "/api/v1"


@pytest.fixture()
def db():
    """Direct DB session for deterministic timestamp backdating."""
    with SessionLocal() as session:
        yield session

SEED_INPUT = (
    "构建智能客服系统，支持多轮对话与知识库问答，私有化部署，与CRM集成，"
    "P95响应低于2秒，要求7x24可用，需要数据脱敏与审计日志，工期3个月。"
)


# ---- helpers ---------------------------------------------------------------


def _make_project(client: TestClient) -> str:
    resp = client.post(f"{API}/projects", json={"name": f"RC4-{uuid.uuid4().hex[:8]}"})
    assert resp.status_code == 201, resp.text[:300]
    return resp.json()["id"]


def _seed_input(client: TestClient, pid: str) -> None:
    resp = client.post(
        f"{API}/projects/{pid}/inputs",
        json={"title": "客户输入", "content": SEED_INPUT, "source": "other"},
    )
    assert resp.status_code == 201, resp.text[:300]


def _run(client: TestClient, pid: str, steps: list[str] | None = None) -> dict:
    """Enqueue a workflow_run job and execute it synchronously (test only)."""
    query = f"?steps={','.join(steps)}" if steps else ""
    resp = client.post(f"{API}/projects/{pid}/workflow/run{query}")
    assert resp.status_code == 202, resp.text[:300]
    job_id = resp.json()["job_id"]
    jobs_service._execute_job(job_id)
    body = client.get(f"{API}/projects/{pid}/jobs/{job_id}").json()
    assert body["status"] == "completed", body
    return body["result"]


def _consistency(client: TestClient, pid: str) -> dict:
    resp = client.get(f"{API}/projects/{pid}/consistency")
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


def _impacted_modules(state: dict) -> set[str]:
    return {item["module"] for item in state["impacted"]}


def _establish_requirement_baseline(client: TestClient, pid: str) -> None:
    """Run the requirement step so the project is in its steady state.

    RC4-B1 P0-2 makes "customer material present but zero requirements" an
    *incomplete* pipeline that must never report `fresh` (see
    `test_requirements_baseline_missing_after_material_is_not_fresh`). The three
    fixtures that only ever generated risks or clarifications therefore have to
    reach the ordinary state first — every real project that gets that far has a
    requirement baseline. Nothing these tests assert is affected: they are about
    source-orphan / revision detection for risks and clarifications, and the
    assertions themselves are untouched.
    """
    resp = client.post(f"{API}/projects/{pid}/requirements/analyze")
    assert resp.status_code == 201, resp.text[:300]
    assert client.get(f"{API}/projects/{pid}/requirements").json(), (
        "fixture needs a non-empty requirement baseline"
    )


def _generate_doc(client: TestClient, pid: str, doc_type: str = "solution_proposal") -> str:
    resp = client.post(
        f"{API}/projects/{pid}/documents/generate", json={"doc_type": doc_type}
    )
    assert resp.status_code == 201, resp.text[:300]
    return resp.json()["id"]


def _backdate(db, pid: str, *, models: tuple = (), hours: int = 2) -> None:
    """Push the given tables' timestamps into the past so a subsequent upstream
    edit deterministically post-dates them (independent of wall-clock races)."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    created_only = {Review, Document}
    for model in models:
        values = {"created_at": cutoff}
        if model not in created_only:
            values["updated_at"] = cutoff
        db.execute(update(model).where(model.project_id == pid).values(**values))
    db.commit()


def _backdate_entire_project(db, pid: str, hours: int = 2) -> None:
    """Freeze the WHOLE project (upstreams + downstream + documents) in the
    past, so that touching exactly one upstream afterwards isolates the edges
    under test from wall-clock noise.

    CustomerInput must be included: the extraction-stage modules
    (requirement / clarification / risk) are judged by raw row timestamps, so a
    live-dated input against backdated requirement rows would read as "the
    material changed after the extraction" and fire every edge.
    """
    _backdate(
        db,
        pid,
        models=(
            CustomerInput,
            Requirement,
            Clarification,
            Risk,
            SolutionBlueprint,
            SolutionComponent,
            AIDesign,
            Review,
            PoC,
            PoCTestCase,
            DeliveryPlan,
            Document,
        ),
        hours=hours,
    )


def _full_project(client: TestClient, db, with_doc: bool = True) -> str:
    """Project that has run the whole pipeline (+ one document). The whole
    state is then backdated so matrix tests can isolate a single upstream
    change."""
    pid = _make_project(client)
    _seed_input(client, pid)
    result = _run(client, pid)
    assert result["overall"] == "completed", result
    if with_doc:
        _generate_doc(client, pid)
    _backdate_entire_project(db, pid)
    return pid


def _first_open_clarification(client: TestClient, pid: str) -> str:
    resp = client.get(f"{API}/projects/{pid}/clarifications")
    opens = [c for c in resp.json() if c["status"] == "open"]
    if opens:
        return opens[0]["id"]
    # Fallback: create a manual open clarification, then answer it.
    created = client.post(
        f"{API}/projects/{pid}/clarifications",
        json={"question": "请确认部署环境与并发规模？", "why": "影响架构", "priority": "high"},
    )
    assert created.status_code == 201, created.text[:300]
    return created.json()["id"]


def _first_requirement(client: TestClient, pid: str) -> dict:
    resp = client.get(f"{API}/projects/{pid}/requirements")
    assert resp.json(), "project must have requirements"
    return resp.json()[0]


# ---- baseline ---------------------------------------------------------------


def test_empty_project_is_fresh(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        state = _consistency(client, pid)
        assert state["overall"] == "fresh"
        assert state["impacted"] == []
        assert state["recompute_from"] is None
        assert state["recompute_steps"] == []
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_fresh_pipeline_is_fresh(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        _run(client, pid)
        state = _consistency(client, pid)
        assert state["overall"] == "fresh", state["impacted"]
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_customer_input_add_update_delete_invalidates_chain(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        created = client.post(
            f"{API}/projects/{pid}/inputs",
            json={"title": "补充材料", "content": "新增合规与审计约束", "source": "customer"},
        )
        assert created.status_code == 201
        state = _consistency(client, pid)
        assert state["overall"] == "stale"
        assert {"solution", "ai_design", "review", "poc", "delivery", "documents"} <= _impacted_modules(state)

        updated = client.put(
            f"{API}/projects/{pid}/inputs/{created.json()['id']}",
            json={"content": "新增合规、审计与数据留存约束"},
        )
        assert updated.status_code == 200
        assert _consistency(client, pid)["overall"] == "stale"
        deleted = client.delete(f"{API}/projects/{pid}/inputs/{created.json()['id']}")
        assert deleted.status_code == 204
        assert _consistency(client, pid)["overall"] == "stale"
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_requirement_delete_is_detected_after_row_disappears(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        req = _first_requirement(client, pid)
        deleted = client.delete(f"{API}/projects/{pid}/requirements/{req['id']}")
        assert deleted.status_code == 204
        state = _consistency(client, pid)
        assert state["overall"] == "stale"
        assert "solution" in _impacted_modules(state)
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_child_timestamp_cannot_make_solution_look_fresh(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        # Freeze only the aggregate root and its children. A later component
        # edit must invalidate review/PoC, but cannot advance Solution's epoch.
        _backdate(db, pid, models=(SolutionBlueprint, SolutionComponent), hours=2)
        component = client.get(f"{API}/projects/{pid}/solution").json()["components"][0]
        resp = client.put(
            f"{API}/projects/{pid}/components/{component['id']}",
            json={"technology": "updated child only"},
        )
        assert resp.status_code == 200
        impacted = _impacted_modules(_consistency(client, pid))
        assert "solution" not in impacted
        assert {"review", "poc", "delivery", "documents"} <= impacted
    finally:
        client.delete(f"{API}/projects/{pid}")


# ---- dependency matrix ------------------------------------------------------


def test_requirement_change_invalidates_whole_chain(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        req = _first_requirement(client, pid)
        resp = client.put(
            f"{API}/projects/{pid}/requirements/{req['id']}",
            json={"title": req["title"] + "（变更：增加移动端支持）"},
        )
        assert resp.status_code == 200, resp.text[:300]
        state = _consistency(client, pid)
        assert state["overall"] == "stale"
        # RC4 final review §1: `requirement` is an upstream fact for the other
        # extraction-stage modules too — editing a requirement leaves the
        # clarification set and the risk register unverified, so both go stale
        # before the whole design chain.
        assert _impacted_modules(state) == {
            "clarification", "risk", "solution", "ai_design", "review", "poc",
            "delivery", "documents",
        }
        assert state["recompute_from"] == "clarification"
        assert state["recompute_steps"] == [
            "clarification", "risks", "solution", "ai_design", "review", "poc",
            "delivery",
        ]
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_clarification_answer_invalidates_whole_chain(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        cid = _first_open_clarification(client, pid)
        resp = client.post(
            f"{API}/projects/{pid}/clarifications/{cid}/answer",
            json={"answer": "部署在客户自有机房，支持 500 并发，已有 CRM 开放 REST API。"},
        )
        assert resp.status_code == 200, resp.text[:300]
        state = _consistency(client, pid)
        # An answered clarification also invalidates the risk register:
        # newly confirmed facts change which risks are real.
        assert _impacted_modules(state) == {
            "risk", "solution", "ai_design", "review", "poc", "delivery",
            "documents",
        }
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_risk_change_invalidates_review_and_downstream(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        resp = client.get(f"{API}/projects/{pid}/risks")
        risk = resp.json()[0]
        upd = client.put(
            f"{API}/projects/{pid}/risks/{risk['id']}",
            json={"title": risk["title"] + "（人工上调：需立即缓解）"},
        )
        assert upd.status_code == 200, upd.text[:300]
        state = _consistency(client, pid)
        impacted = _impacted_modules(state)
        # RC4 matrix: risk → review / poc / delivery / documents; risk also
        # genuinely feeds blueprint generation → solution included.
        assert {"review", "poc", "delivery", "documents", "solution"} <= impacted
        # RC4 final correction: risk changes invalidate the full design chain,
        # including AI design, because risk constraints are part of the design
        # context even when the generator receives them indirectly.
        assert "ai_design" in impacted
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_blueprint_edit_invalidates_ai_design_and_downstream(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        resp = client.put(
            f"{API}/projects/{pid}/solution",
            json={"solution_overview": "人工修订：采用事件驱动架构与统一网关。"},
        )
        assert resp.status_code == 200, resp.text[:300]
        state = _consistency(client, pid)
        assert _impacted_modules(state) == {
            "ai_design", "review", "poc", "delivery", "documents"
        }
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_component_edit_invalidates_review_and_downstream(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        resp = client.get(f"{API}/projects/{pid}/solution")
        component = resp.json()["components"][0]
        upd = client.put(
            f"{API}/projects/{pid}/components/{component['id']}",
            json={"technology": "Python 3.12 / FastAPI / PostgreSQL 16"},
        )
        assert upd.status_code == 200, upd.text[:300]
        state = _consistency(client, pid)
        assert _impacted_modules(state) == {
            "review", "poc", "delivery", "documents"
        }
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_ai_design_edit_invalidates_review_and_downstream(client: TestClient, db) -> None:
    pid = _full_project(client, db)
    try:
        resp = client.put(
            f"{API}/projects/{pid}/ai-design",
            json={"model_strategy": "人工修订：私有化开源 70B 模型 + 路由网关。"},
        )
        assert resp.status_code == 200, resp.text[:300]
        state = _consistency(client, pid)
        assert _impacted_modules(state) == {
            "review", "poc", "delivery", "documents"
        }
        assert state["recompute_from"] == "review"
    finally:
        client.delete(f"{API}/projects/{pid}")


# ---- §7 clarification acceptance end to end --------------------------------


def test_clarification_lifecycle_rerun_restores_freshness(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        # First run: requirement → clarification → solution (with an open
        # clarification recorded before the solution was generated).
        _run(client, pid, ["requirement", "clarification"])
        _run(client, pid, ["solution", "ai_design", "review", "poc", "delivery"])
        _generate_doc(client, pid)
        assert _consistency(client, pid)["overall"] == "fresh"

        # Answer the open clarification → everything downstream goes stale.
        cid = _first_open_clarification(client, pid)
        client.post(
            f"{API}/projects/{pid}/clarifications/{cid}/answer",
            json={"answer": "私有化部署，500 并发，CRM 提供 REST API。"},
        )
        state = _consistency(client, pid)
        assert state["overall"] == "stale"
        assert {
            "solution", "ai_design", "review", "poc", "delivery", "documents"
        } <= _impacted_modules(state)
        solution_generated_at = state["generated_at"]["solution"]

        # Rerun ONLY solution → solution fresh; later modules remain stale.
        _run(client, pid, ["solution"])
        state = _consistency(client, pid)
        assert "solution" not in _impacted_modules(state)
        assert {
            "ai_design", "review", "poc", "delivery", "documents"
        } <= _impacted_modules(state)
        assert state["recompute_from"] == "ai_design"
        # the solution timestamp actually moved
        assert state["generated_at"]["solution"] != solution_generated_at

        # One-click recompute: minimal suffix ai_design..delivery (documents
        # are deliberately not auto-regenerated).
        rec = client.post(f"{API}/projects/{pid}/consistency/recompute")
        assert rec.status_code == 202, rec.text[:300]
        jobs_service._execute_job(rec.json()["job_id"])
        state = _consistency(client, pid)
        assert {
            "solution", "ai_design", "review", "poc", "delivery"
        }.isdisjoint(_impacted_modules(state))
        assert state["documents_impacted"] is True
        assert state["stale_documents"][0]["doc_type"] == "solution_proposal"

        # Regenerate the document → whole project fresh again.
        _generate_doc(client, pid)
        final_state = _consistency(client, pid)
        assert final_state["overall"] == "fresh", final_state["impacted"]
    finally:
        client.delete(f"{API}/projects/{pid}")


# ---- §8 requirement modify / confirm / reject + change management -----------


@pytest.mark.parametrize(
    "action",
    ["modify", "confirm", "reject"],
)
def test_requirement_status_actions_invalidate(client: TestClient, db, action: str) -> None:
    pid = _full_project(client, db)
    try:
        req = _first_requirement(client, pid)
        if action == "modify":
            resp = client.put(
                f"{API}/projects/{pid}/requirements/{req['id']}",
                json={"description": (req.get("description") or "") + "；新增审计留存 3 年。"},
            )
        elif action == "confirm":
            resp = client.post(f"{API}/projects/{pid}/requirements/{req['id']}/confirm")
        else:
            resp = client.post(f"{API}/projects/{pid}/requirements/{req['id']}/reject")
        assert resp.status_code == 200, resp.text[:300]
        state = _consistency(client, pid)
        assert state["overall"] == "stale"
        # RC4 final review §1: a requirement change also invalidates the
        # extraction-stage siblings (clarification / risk), so the recompute
        # chain now starts at clarification rather than jumping to solution.
        assert state["recompute_from"] == "clarification"
        assert "documents" in _impacted_modules(state)
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_approved_change_request_invalidates(client: TestClient, db) -> None:
    """Change Management flow must keep working and invalidate downstream."""
    pid = _full_project(client, db)
    try:
        req = _first_requirement(client, pid)
        # confirm first so a CR can target it
        client.post(f"{API}/projects/{pid}/requirements/{req['id']}/confirm")
        created = client.post(
            f"{API}/projects/{pid}/changes",
            json={
                "title": "优先级调整",
                "change_type": "priority_change",
                "target_requirement_id": req["id"],
                "changes": [{"field": "priority", "new_value": "P0"}],
            },
        )
        assert created.status_code == 201, created.text[:300]
        cr_id = created.json()["id"]
        approved = client.post(f"{API}/projects/{pid}/changes/{cr_id}/approve")
        assert approved.status_code == 200, approved.text[:300]
        state = _consistency(client, pid)
        assert "solution" in _impacted_modules(state)
        assert "documents" in _impacted_modules(state)
    finally:
        client.delete(f"{API}/projects/{pid}")


# ---- §1B/§2 delete detection + §6 project business context ------------------


def test_deleting_consumed_customer_input_invalidates_extraction_chain(
    client: TestClient, db
) -> None:
    """A deleted input leaves no row behind, and the surviving rows pre-date the
    extraction, so no timestamp comparison can reveal the removal — only the
    project context clock can."""
    pid = _full_project(client, db)
    try:
        inputs = client.get(f"{API}/projects/{pid}/inputs").json()
        assert inputs, "seed input must exist"
        resp = client.delete(f"{API}/projects/{pid}/inputs/{inputs[0]['id']}")
        assert resp.status_code == 204, resp.text[:300]
        state = _consistency(client, pid)
        assert state["overall"] == "stale"
        upstreams = {"customer_input", "requirement", "clarification", "risk"}
        assert upstreams & _impacted_modules(state) == {"requirement", "clarification", "risk"}
        assert {"solution", "ai_design", "review", "poc", "delivery", "documents"} <= _impacted_modules(state)
        # Material is the root of the pipeline → recompute starts at extraction.
        assert state["recompute_from"] == "requirement"
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_project_business_context_change_invalidates_design_chain(
    client: TestClient, db
) -> None:
    """§6: goals / industry / background / customer do feed the generators."""
    pid = _full_project(client, db)
    try:
        resp = client.put(
            f"{API}/projects/{pid}",
            json={"goals": "把上线周期从 3 个月压缩到 6 周，预算不变"},
        )
        assert resp.status_code == 200, resp.text[:300]
        impacted = _impacted_modules(_consistency(client, pid))
        assert {"solution", "ai_design", "review", "poc", "delivery", "documents"} <= impacted
        # Requirement/risk extraction reads customer material only, so those
        # rows must NOT be dragged in — that is the field-level precision check.
        assert "requirement" not in impacted
        assert "risk" not in impacted
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_project_name_change_does_not_invalidate(client: TestClient, db) -> None:
    """Non-semantic fields must not perturb the design chain (no field-level
    engine, just a whitelist of the four business-context fields).

    Documents are exempt on purpose: their fingerprint covers the project name,
    which appears in the generated text, so a rename legitimately makes the
    existing document out of date without touching the design chain.
    """
    pid = _full_project(client, db)
    try:
        before = _impacted_modules(_consistency(client, pid))
        assert before == set(), before
        resp = client.put(
            f"{API}/projects/{pid}", json={"name": f"改名-{uuid.uuid4().hex[:6]}"}
        )
        assert resp.status_code == 200, resp.text[:300]
        impacted = _impacted_modules(_consistency(client, pid))
        assert impacted <= {"documents"}, impacted
    finally:
        client.delete(f"{API}/projects/{pid}")


# ---- §9 human edit protection ----------------------------------------------


def test_human_edited_blueprint_survives_recompute(client: TestClient, db) -> None:
    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        _run(client, pid)
        manual_overview = "人工定稿：事件驱动 + API 网关，禁止改型。"
        resp = client.put(
            f"{API}/projects/{pid}/solution",
            json={"solution_overview": manual_overview},
        )
        assert resp.status_code == 200
        assert resp.json()["human_edited"] is True

        # A new clarification answer makes the solution stale; recompute runs
        # the solution step again and must NOT silently overwrite the human edit.
        cid = _first_open_clarification(client, pid)
        client.post(
            f"{API}/projects/{pid}/clarifications/{cid}/answer",
            json={"answer": "500 并发，私有化，CRM 走 REST。"},
        )
        state = _consistency(client, pid)
        assert "solution" in _impacted_modules(state)
        rec = client.post(f"{API}/projects/{pid}/consistency/recompute")
        assert rec.status_code == 202, rec.text[:300]
        jobs_service._execute_job(rec.json()["job_id"])

        bp = client.get(f"{API}/projects/{pid}/solution").json()["blueprint"]
        assert bp["human_edited"] is True
        assert bp["solution_overview"] == manual_overview
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_human_edited_blueprint_requires_explicit_acknowledgement(
    client: TestClient, db
) -> None:
    pid = _full_project(client, db, with_doc=False)
    try:
        edited = client.put(
            f"{API}/projects/{pid}/solution",
            json={"solution_overview": "人工确认版方案"},
        )
        assert edited.status_code == 200
        # A later customer-input mutation makes the protected blueprint stale.
        client.put(
            f"{API}/projects/{pid}/inputs/{client.get(f'{API}/projects/{pid}/inputs').json()[0]['id']}",
            json={"content": SEED_INPUT + " 补充：必须支持审计留存。"},
        )
        state = _consistency(client, pid)
        assert "solution" in _impacted_modules(state)
        ack = client.post(f"{API}/projects/{pid}/consistency/acknowledge-current")
        assert ack.status_code == 200, ack.text[:300]
        after = _consistency(client, pid)
        assert "solution" not in _impacted_modules(after)
        assert {"ai_design", "review", "poc", "delivery"} <= _impacted_modules(after)
    finally:
        client.delete(f"{API}/projects/{pid}")


# ---- document fingerprint behaviour unchanged ------------------------------


def test_solution_recompute_llm_path_advances_timestamp(
    client: TestClient, db, monkeypatch
) -> None:
    """Regression found during RC4 E2E: the LLM success path in
    run_solution_agent re-applies an identical deterministic plan, so ORM
    change detection fires no UPDATE and blueprint.updated_at never moves —
    stale could never recover. A non-human-edited blueprint must bump its
    timestamp on every regeneration run; a human-edited one must not."""
    from app.agents import solution_agent as sa

    plan = {
        "business_goal": "统一库存与积分中台",
        "design_principles": ["分期交付", "API 优先"],
        "solution_overview": "轻量级可扩展库存管理系统",
        "key_integrations": [{"name": "CRM", "purpose": "会员同步"}],
        "security_approach": "数据脱敏与审计",
        "deployment_approach": "私有化",
        "ai_approach": "暂不引入",
        "key_assumptions": [],
        "open_decisions": [],
        "components": [
            {"name": "库存服务", "type": "backend", "related_requirement_ids": []},
            {"name": "积分服务", "type": "backend", "related_requirement_ids": []},
        ],
    }
    monkeypatch.setattr(
        sa.SolutionAgent,
        "run_llm",
        lambda self, *args, **kwargs: ("llm", plan, None),
    )

    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        _run(client, pid, ["requirement"])
        _run(client, pid, ["solution"])
        first_ts = _consistency(client, pid)["generated_at"]["solution"]
        assert first_ts

        # Freeze the solution in the past, then touch an upstream requirement.
        _backdate(db, pid, models=(SolutionBlueprint, SolutionComponent), hours=2)
        db.execute(
            update(Requirement)
            .where(Requirement.project_id == pid)
            .values(updated_at=func.now())
        )
        db.commit()
        assert "solution" in _impacted_modules(_consistency(client, pid))

        # Re-run solution with byte-identical LLM output → freshness recovers.
        _run(client, pid, ["solution"])
        state = _consistency(client, pid)
        assert "solution" not in _impacted_modules(state), state["impacted"]
        assert state["generated_at"]["solution"] != first_ts

        # Human-edited blueprint: the same run must NOT touch its timestamp.
        _backdate(db, pid, models=(SolutionBlueprint,), hours=2)
        bp = db.execute(
            select(SolutionBlueprint).where(SolutionBlueprint.project_id == pid)
        ).scalar_one()
        bp.human_edited = True
        db.commit()
        frozen_ts = bp.updated_at
        db.execute(
            update(Requirement)
            .where(Requirement.project_id == pid)
            .values(updated_at=func.now())
        )
        db.commit()
        _run(client, pid, ["solution"])
        db.expire_all()
        bp2 = db.execute(
            select(SolutionBlueprint).where(SolutionBlueprint.project_id == pid)
        ).scalar_one()
        assert bp2.updated_at == frozen_ts
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_document_stale_flag_tracks_fingerprint(client: TestClient, db) -> None:
    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        _run(client, pid)
        doc_id = _generate_doc(client, pid, "risk_register")
        docs = client.get(f"{API}/projects/{pid}/documents").json()
        before = next(d for d in docs if d["id"] == doc_id)
        assert before["stale"] is False

        req = _first_requirement(client, pid)
        client.put(
            f"{API}/projects/{pid}/requirements/{req['id']}",
            json={"title": req["title"] + "（新增合规要求）"},
        )
        docs = client.get(f"{API}/projects/{pid}/documents").json()
        after = next(d for d in docs if d["id"] == doc_id)
        assert after["stale"] is True
        state = _consistency(client, pid)
        assert "documents" in _impacted_modules(state)
        stale_types = {d["doc_type"] for d in state["stale_documents"]}
        assert "risk_register" in stale_types
    finally:
        client.delete(f"{API}/projects/{pid}")


# ---- recompute edge cases ---------------------------------------------------


def test_recompute_conflict_when_nothing_to_do(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(f"{API}/projects/{pid}/consistency/recompute")
        assert resp.status_code == 409, resp.text[:300]
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_recompute_only_documents_guides_to_document_center(client: TestClient, db) -> None:
    """Edit a delivery plan after generating a doc: pipeline artifacts stay
    consistent, only documents are stale → recompute 409 with guidance."""
    pid = _make_project(client)
    try:
        _seed_input(client, pid)
        _run(client, pid)
        _generate_doc(client, pid, "implementation_plan")
        _backdate(db, pid, models=(Document,), hours=2)
        resp = client.put(
            f"{API}/projects/{pid}/delivery",
            json={"status": "confirmed"},
        )
        assert resp.status_code == 200, resp.text[:300]
        state = _consistency(client, pid)
        assert _impacted_modules(state) == {"documents"}
        rec = client.post(f"{API}/projects/{pid}/consistency/recompute")
        assert rec.status_code == 409
        assert "文档" in rec.json()["detail"]
    finally:
        client.delete(f"{API}/projects/{pid}")


# ---- project isolation / RBAC ----------------------------------------------


SUPER_EMAIL = "pytest@solutionpilot.local"
SUPER_PASSWORD = os.environ["SP_TEST_PASSWORD"]


@pytest.fixture()
def anon_client() -> TestClient:
    return TestClient(app)


def _register(client: TestClient) -> dict:
    email = f"rc4-{uuid.uuid4().hex[:10]}@sptest.dev"
    resp = client.post(
        f"{API}/auth/register",
        json={
            "email": email,
            "password": "StrongPass!123",
            "display_name": "RC4 Tester",
            "organization_name": f"RC4 Org {uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 201, resp.text[:300]
    body = resp.json()
    body["email"] = email
    return body


def _headers(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_consistency_isolation_and_rbac(anon_client: TestClient) -> None:
    owner = _register(anon_client)
    other = _register(anon_client)
    project = anon_client.post(
        f"{API}/projects",
        json={"name": "RC4-RBAC"},
        headers=_headers(owner),
    ).json()
    pid = project["id"]
    try:
        # non-member: existence hidden (404) on both GET and recompute
        assert anon_client.get(
            f"{API}/projects/{pid}/consistency", headers=_headers(other)
        ).status_code == 404
        assert anon_client.post(
            f"{API}/projects/{pid}/consistency/recompute", headers=_headers(other)
        ).status_code == 404

        # viewer: may read freshness, may not recompute
        add = anon_client.post(
            f"{API}/projects/{pid}/members",
            json={"email": other["email"], "role": "viewer"},
            headers=_headers(owner),
        )
        assert add.status_code == 201, add.text[:300]
        assert anon_client.get(
            f"{API}/projects/{pid}/consistency", headers=_headers(other)
        ).status_code == 200
        assert anon_client.post(
            f"{API}/projects/{pid}/consistency/recompute", headers=_headers(other)
        ).status_code == 403

        # editor: recompute accepted (fresh project → 409 "nothing to do"
        # proves the authz gate passed)
        # promote via members PATCH
        from app.services.auth import get_user_by_email

        with SessionLocal() as db:
            user = get_user_by_email(db, other["email"])
            uid = user.id
        patch = anon_client.patch(
            f"{API}/projects/{pid}/members/{uid}",
            json={"role": "editor"},
            headers=_headers(owner),
        )
        assert patch.status_code == 200, patch.text[:300]
        promoted = anon_client.post(
            f"{API}/projects/{pid}/consistency/recompute", headers=_headers(other)
        )
        assert promoted.status_code == 409
    finally:
        anon_client.delete(
            f"{API}/projects/{pid}", headers=_headers(owner)
        )


def test_consistency_isolated_between_projects(client: TestClient, db) -> None:
    pid_a = _full_project(client, db)
    pid_b = _make_project(client)
    try:
        _seed_input(client, pid_b)
        _run(client, pid_b)
        # change an upstream only in A
        req = _first_requirement(client, pid_a)
        client.put(
            f"{API}/projects/{pid_a}/requirements/{req['id']}",
            json={"title": req["title"] + "（A 项目专属变更）"},
        )
        assert _consistency(client, pid_a)["overall"] == "stale"
        # B is untouched and must stay fresh
        assert _consistency(client, pid_b)["overall"] == "fresh"
    finally:
        client.delete(f"{API}/projects/{pid_a}")
        client.delete(f"{API}/projects/{pid_b}")


# ---- RC4 final closure: source integrity of derived rows --------------------
#
# Counterexample this round is built around:
#   Customer Input A → Requirement RQ-X (sourced only from A) → chain fresh
#   delete A          → RQ-X stale (context clock)
#   re-run extraction → RQ-X must NOT come back as fresh
# Before this round the re-run stamped the whole table, promoting RQ-X back to
# "fresh": the evidence was gone while the artifact still read as current.


def _add_input(client: TestClient, pid: str, content: str, title: str = "材料") -> str:
    resp = client.post(
        f"{API}/projects/{pid}/inputs",
        json={"title": title, "content": content, "source": "other"},
    )
    assert resp.status_code == 201, resp.text[:300]
    return resp.json()["id"]


def _requirements(client: TestClient, pid: str) -> list[dict]:
    resp = client.get(f"{API}/projects/{pid}/requirements")
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


def _orphan_ids(state: dict) -> set[str]:
    return {item["id"] for item in state["source_orphans"]}


REQ_ONLY_INPUT = "需要构建智能客服系统，支持多轮对话与知识库问答。"
RISK_ONLY_INPUT = "项目必须满足数据安全、权限管控与合规审计要求。"


def test_source_deletion_cannot_leave_a_fresh_requirement(client: TestClient, db) -> None:
    """The full counterexample, asserted against the forbidden end state."""
    pid = _make_project(client)
    try:
        a_id = _add_input(client, pid, REQ_ONLY_INPUT, title="客户材料 A")
        resp = client.post(f"{API}/projects/{pid}/requirements/analyze")
        assert resp.status_code == 201, resp.text[:300]
        reqs = _requirements(client, pid)
        assert len(reqs) == 1, reqs
        rq = reqs[0]
        assert rq["source_id"] == a_id and rq["status"] == "proposed"
        assert _consistency(client, pid)["overall"] == "fresh"

        # 1) delete the material this requirement was extracted from
        assert client.delete(f"{API}/projects/{pid}/inputs/{a_id}").status_code == 204
        assert "requirement" in _impacted_modules(_consistency(client, pid))

        # 2) re-run the extraction stage
        resp = client.post(f"{API}/projects/{pid}/requirements/analyze")
        assert resp.status_code == 201, resp.text[:300]
        state = _consistency(client, pid)

        # FORBIDDEN END STATE: input A is gone but RQ-X exists and reads fresh.
        after = {item["id"] for item in _requirements(client, pid)}
        assert rq["id"] in after, "an unreviewed proposal must not be silently deleted"
        assert "requirement" in _impacted_modules(state), state["impacted"]
        assert state["overall"] == "stale"
        assert rq["id"] in _orphan_ids(state)
        # the impacted reason names the row, so the existing banner is already
        # actionable without a new UI surface
        reason = next(
            m["reason"] for m in state["impacted"] if m["module"] == "requirement"
        )
        assert rq["code"] in reason and "人工复核" in reason, reason

        # the invariant itself: the row's epoch still trails the input clock
        db.expire_all()
        row = db.get(Requirement, rq["id"])
        project = db.get(Project, pid)
        assert row is not None and project is not None
        assert row.freshness_epoch < (project.context_revisions or {})["customer_input"]
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_bound_confirmation_is_invalidated_after_source_deletion(
    client: TestClient, db
) -> None:
    """SP-FIRST-USABLE: 来源删除保留需求 UUID，但撤回受影响确认；按钮不能替代来源。"""
    pid = _make_project(client)
    try:
        a_id = _add_input(client, pid, REQ_ONLY_INPUT, title="客户材料 A")
        client.post(f"{API}/projects/{pid}/requirements/analyze")
        rq = _requirements(client, pid)[0]
        assert client.post(
            f"{API}/projects/{pid}/requirements/{rq['id']}/confirm"
        ).status_code == 200

        client.delete(f"{API}/projects/{pid}/inputs/{a_id}")
        client.post(f"{API}/projects/{pid}/requirements/analyze")

        after = {item["id"]: item for item in _requirements(client, pid)}
        assert rq["id"] in after
        assert after[rq["id"]]["status"] == "proposed", "source deletion invalidates only bound confirmations"
        state = _consistency(client, pid)
        assert state["overall"] == "stale"
        entry = next(o for o in state["source_orphans"] if o["id"] == rq["id"])
        assert entry["human_decided"] is False

        # 来源不存在时人工按钮不能使来源证明恢复。
        assert client.post(
            f"{API}/projects/{pid}/requirements/{rq['id']}/confirm"
        ).status_code == 422
        assert "requirement" in _impacted_modules(_consistency(client, pid))
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_rule_derived_risk_is_not_fresh_after_its_material_is_deleted(
    client: TestClient, db
) -> None:
    """Same failure class as the requirement counterexample, for risks."""
    pid = _make_project(client)
    try:
        a_id = _add_input(client, pid, RISK_ONLY_INPUT, title="材料 A")
        _establish_requirement_baseline(client, pid)
        resp = client.post(f"{API}/projects/{pid}/risks/generate")
        assert resp.status_code == 201, resp.text[:300]
        risks = client.get(f"{API}/projects/{pid}/risks").json()
        assert len(risks) == 1, risks
        rid = risks[0]["id"]
        assert risks[0]["status"] == "open"
        assert _consistency(client, pid)["overall"] == "fresh"

        client.delete(f"{API}/projects/{pid}/inputs/{a_id}")
        assert "risk" in _impacted_modules(_consistency(client, pid))

        # re-run: the material no longer entails the rule, so the run produces
        # nothing new — the surviving row must not be restamped as fresh
        assert client.post(f"{API}/projects/{pid}/risks/generate").status_code == 201
        state = _consistency(client, pid)
        still = {item["id"] for item in client.get(f"{API}/projects/{pid}/risks").json()}
        assert rid in still, "an unreviewed risk must not be silently deleted"
        assert "risk" in _impacted_modules(state), state["impacted"]
        assert state["overall"] == "stale"
        assert rid in _orphan_ids(state)
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_human_authored_rows_are_never_flagged_as_source_orphans(
    client: TestClient, db
) -> None:
    """Zero false positives. Only rows with a provable evidence link are judged:
    human-authored rows carry none, and the clarification templates fire on the
    *absence* of a dimension, so a deletion can only make more of them warranted
    — a rule-derived question can never be orphaned by a deletion."""
    pid = _make_project(client)
    try:
        a_id = _add_input(client, pid, REQ_ONLY_INPUT, title="材料 A")
        client.post(f"{API}/projects/{pid}/clarifications/generate")
        client.post(f"{API}/projects/{pid}/risks/generate")

        manual_c = client.post(
            f"{API}/projects/{pid}/clarifications",
            json={"question": "客户侧接口文档由谁在何时提供？", "priority": "high"},
        )
        assert manual_c.status_code == 201, manual_c.text[:300]
        manual_c_id = manual_c.json()["id"]
        manual_r = client.post(
            f"{API}/projects/{pid}/risks",
            json={"title": "客户侧接口文档交付延迟", "severity": "medium"},
        )
        assert manual_r.status_code == 201, manual_r.text[:300]
        manual_r_id = manual_r.json()["id"]

        client.delete(f"{API}/projects/{pid}/inputs/{a_id}")
        client.post(f"{API}/projects/{pid}/clarifications/generate")
        client.post(f"{API}/projects/{pid}/risks/generate")

        state = _consistency(client, pid)
        orphans = state["source_orphans"]
        assert all(o["module"] != "clarification" for o in orphans), orphans
        assert manual_c_id not in _orphan_ids(state)
        assert manual_r_id not in _orphan_ids(state)
        # the rule-derived risk whose material vanished IS flagged (same class)
        assert "多系统集成复杂度风险" in {o["ref"] for o in orphans}, orphans
        # nothing was removed
        assert manual_c_id in {
            item["id"]
            for item in client.get(f"{API}/projects/{pid}/clarifications").json()
        }
        assert manual_r_id in {
            item["id"] for item in client.get(f"{API}/projects/{pid}/risks").json()
        }
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_stamp_context_rows_never_flushes_pending_inserts(client: TestClient, db) -> None:
    """RC4 closure §7: the helper must not emit this transaction's pending
    INSERTs. A duplicate RQ code therefore surfaces from the caller's commit —
    where the 409 translation lives — instead of escaping as an unhandled 500."""
    pid = _make_project(client)
    try:
        created = client.post(
            f"{API}/projects/{pid}/requirements", json={"title": "第一条需求"}
        )
        assert created.status_code == 201, created.text[:300]
        taken_code = created.json()["code"]

        colliding = Requirement(
            project_id=pid,
            code=taken_code,
            title="编号冲突的需求",
            category="functional",
            priority="P1",
            source_type="manual",
            status="proposed",
        )
        db.add(colliding)
        # Must not raise: nothing is flushed inside the helper.
        stamp_context_rows(
            db, Requirement, pid, "requirement", changed=True, new_rows=[colliding]
        )
        assert colliding.freshness_epoch > 0
        with pytest.raises(IntegrityError):
            db.commit()
    finally:
        db.rollback()
        client.delete(f"{API}/projects/{pid}")


# ---- RC4 incremental reconciliation closure ---------------------------------
#
# The previous round closed "the evidence is *gone* but the artifact still reads
# fresh". This round closes its sibling: "the evidence is *there* but it no
# longer says what the artifact says".
#
#   Input A "系统必须支持 1000 并发" → RQ-001 → fresh
#   add Input B "最新确认：并发要求调整为 2000"   (A is NOT deleted)
#   re-run requirement extraction
#   → RQ-001 still reads "1000 并发" while the material says 2000.
#
# No orphan rule and no timestamp comparison can see this: the link is intact,
# the row exists, the run re-read all the material. Presence is not
# verification — `freshness_epoch` may only advance for rows this run actually
# re-verified against the current material.

_TEMPLATE_BY_KEY = {str(t["key"]): str(t["question"]) for t in CLARIFICATION_TEMPLATES}
DEPLOYMENT_QUESTION = _TEMPLATE_BY_KEY["deployment"]

CONCURRENCY_INPUT = "系统必须支持 1000 并发。"
CONCURRENCY_CORRECTION = "最新确认：并发要求调整为 2000。"
NO_DEPLOYMENT_INFO = "需要构建智能客服系统，支持多轮对话与知识库问答。"


def _unvalidated_ids(state: dict) -> set[str]:
    return {item["id"] for item in state["unvalidated"]}


def _clarifications(client: TestClient, pid: str) -> list[dict]:
    resp = client.get(f"{API}/projects/{pid}/clarifications")
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


def test_requirement_fact_correction_cannot_leave_old_value_fresh(
    client: TestClient, db
) -> None:
    """Case A — the material is *added*, nothing is deleted, and the surviving
    row still quotes the superseded figure. A re-run must not restamp it."""
    pid = _make_project(client)
    try:
        a_id = _add_input(client, pid, CONCURRENCY_INPUT, title="客户材料 A")
        assert client.post(
            f"{API}/projects/{pid}/requirements/analyze"
        ).status_code == 201
        reqs = _requirements(client, pid)
        assert len(reqs) == 1, reqs
        rq = reqs[0]
        assert rq["source_id"] == a_id and rq["status"] == "proposed"
        assert "1000" in rq["title"]
        assert _consistency(client, pid)["overall"] == "fresh"

        # A input is deliberately NOT deleted: a second input revises the figure.
        _add_input(client, pid, CONCURRENCY_CORRECTION, title="客户材料 B")
        state = _consistency(client, pid)
        assert "requirement" in _impacted_modules(state), state["impacted"]
        assert state["overall"] == "stale"

        assert client.post(
            f"{API}/projects/{pid}/requirements/analyze"
        ).status_code == 201
        state = _consistency(client, pid)
        after = {item["id"]: item for item in _requirements(client, pid)}
        assert rq["id"] in after, "an existing row must not be silently deleted"
        assert "1000" in after[rq["id"]]["title"], (
            "a deterministic re-run must not silently rewrite the fact either"
        )

        # FORBIDDEN END STATE: the row still claims 1000 while the module is fresh.
        assert "requirement" in _impacted_modules(state), state["impacted"]
        assert state["overall"] == "stale"
        assert rq["id"] in _unvalidated_ids(state)
        reason = next(
            m["reason"] for m in state["impacted"] if m["module"] == "requirement"
        )
        assert rq["code"] in reason and "人工复核" in reason, reason

        # the root invariant: the row's epoch still trails the material clock
        db.expire_all()
        row = db.get(Requirement, rq["id"])
        project = db.get(Project, pid)
        assert row is not None and project is not None
        assert row.freshness_epoch < (project.context_revisions or {})[
            "customer_input"
        ]
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_confirmed_requirement_is_not_silently_overwritten_by_new_material(
    client: TestClient, db
) -> None:
    """Case B — a human-confirmed row keeps its content and stays needs-review
    until the human acts again; re-confirming is the completion path."""
    pid = _make_project(client)
    try:
        _add_input(client, pid, CONCURRENCY_INPUT, title="客户材料 A")
        client.post(f"{API}/projects/{pid}/requirements/analyze")
        rq = _requirements(client, pid)[0]
        assert client.post(
            f"{API}/projects/{pid}/requirements/{rq['id']}/confirm"
        ).status_code == 200
        before = {item["id"]: item for item in _requirements(client, pid)}[rq["id"]]

        _add_input(client, pid, CONCURRENCY_CORRECTION, title="客户材料 B")
        assert client.post(
            f"{API}/projects/{pid}/requirements/analyze"
        ).status_code == 201

        after = {item["id"]: item for item in _requirements(client, pid)}
        row = after[rq["id"]]
        assert row["status"] == "confirmed", "a human decision must not be auto-rejected"
        assert row["title"] == before["title"], "human-confirmed content was rewritten"
        assert row["description"] == before["description"]
        assert row["priority"] == before["priority"]

        state = _consistency(client, pid)
        assert state["overall"] == "stale"
        assert "requirement" in _impacted_modules(state), state["impacted"]
        entry = next(o for o in state["unvalidated"] if o["id"] == rq["id"])
        assert entry["human_decided"] is True

        # the human re-confirms the current state → the only way out
        assert client.post(
            f"{API}/projects/{pid}/requirements/{rq['id']}/confirm"
        ).status_code == 200
        recovered = _consistency(client, pid)
        assert recovered["unvalidated"] == []
        assert "requirement" not in _impacted_modules(recovered)
        assert recovered["overall"] == "fresh"
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_new_input_answering_clarification_cannot_leave_question_fresh_open(
    client: TestClient, db
) -> None:
    """Case C — the reverse direction of a clarification template.

    Templates fire on the *absence* of a dimension, which is why a deletion can
    never orphan a question. An addition can: once the material covers the
    dimension the question asked about, the question is no longer warranted and
    a re-run must not restamp it as a current open question."""
    pid = _make_project(client)
    try:
        _add_input(client, pid, NO_DEPLOYMENT_INFO, title="客户材料 A")
        _establish_requirement_baseline(client, pid)
        assert client.post(
            f"{API}/projects/{pid}/clarifications/generate"
        ).status_code == 201
        asked = next(
            item
            for item in _clarifications(client, pid)
            if item["question"] == DEPLOYMENT_QUESTION
        )
        assert asked["status"] == "open"
        assert _consistency(client, pid)["overall"] == "fresh"

        _add_input(client, pid, "系统必须部署在客户内网私有化环境。", title="客户材料 B")
        assert "clarification" in _impacted_modules(_consistency(client, pid))

        assert client.post(
            f"{API}/projects/{pid}/clarifications/generate"
        ).status_code == 201
        state = _consistency(client, pid)
        after = {item["id"]: item for item in _clarifications(client, pid)}
        assert asked["id"] in after, "an open question must not be silently closed"
        assert after[asked["id"]]["status"] == "open"
        assert not after[asked["id"]]["answer"], "an answer must not be fabricated"

        # FORBIDDEN END STATE: the material already answers it, yet it reads fresh.
        assert "clarification" in _impacted_modules(state), state["impacted"]
        assert state["overall"] == "stale"
        assert asked["id"] in _unvalidated_ids(state)
        entry = next(o for o in state["unvalidated"] if o["id"] == asked["id"])
        assert entry["kind"] == "answered_by_material"
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_revised_risk_material_cannot_leave_risk_fresh(client: TestClient, db) -> None:
    """Case D — risk sibling, via a rewrite rather than a deletion."""
    pid = _make_project(client)
    try:
        a_id = _add_input(client, pid, RISK_ONLY_INPUT, title="材料 A")
        _establish_requirement_baseline(client, pid)
        assert client.post(f"{API}/projects/{pid}/risks/generate").status_code == 201
        risks = client.get(f"{API}/projects/{pid}/risks").json()
        assert len(risks) == 1, risks
        rid = risks[0]["id"]
        assert _consistency(client, pid)["overall"] == "fresh"

        # rewrite — not delete — the input so the rule no longer fires
        assert client.put(
            f"{API}/projects/{pid}/inputs/{a_id}",
            json={"content": "实施范围包含知识库问答、工单流转与运营看板。"},
        ).status_code == 200
        assert "risk" in _impacted_modules(_consistency(client, pid))

        assert client.post(f"{API}/projects/{pid}/risks/generate").status_code == 201
        state = _consistency(client, pid)
        still = {
            item["id"] for item in client.get(f"{API}/projects/{pid}/risks").json()
        }
        assert rid in still, "an unreviewed risk must not be silently deleted"
        assert "risk" in _impacted_modules(state), state["impacted"]
        assert state["overall"] == "stale"
        assert rid in _orphan_ids(state)
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_stamp_context_rows_only_advances_validated_rows(
    client: TestClient, db
) -> None:
    """§8 — the positive-set contract. A row the caller did not list keeps its
    epoch even though it is neither deleted nor an orphan."""
    pid = _make_project(client)
    try:
        first = client.post(
            f"{API}/projects/{pid}/requirements", json={"title": "手工需求一"}
        )
        second = client.post(
            f"{API}/projects/{pid}/requirements", json={"title": "手工需求二"}
        )
        assert first.status_code == 201 and second.status_code == 201
        first_id, second_id = first.json()["id"], second.json()["id"]
        db.execute(
            update(Requirement)
            .where(Requirement.id == second_id)
            .values(freshness_epoch=0)
        )
        db.commit()

        stamp_context_rows(
            db,
            Requirement,
            pid,
            "requirement",
            changed=False,
            validated_ids=[first_id],
        )
        db.commit()
        db.expire_all()
        current = current_context_revision(db, pid)
        stamped = db.get(Requirement, first_id)
        untouched = db.get(Requirement, second_id)
        assert stamped is not None and stamped.freshness_epoch == current
        assert untouched is not None, "the row must still exist"
        assert untouched.freshness_epoch == 0, (
            "a row outside validated_ids must keep its epoch"
        )
    finally:
        db.rollback()
        client.delete(f"{API}/projects/{pid}")

# ---- §9/R02 document fingerprint order stability ---------------------------


def test_document_fingerprint_is_independent_of_row_order(
    client: TestClient, db, monkeypatch
) -> None:
    """A tied ORDER BY must not change the document fingerprint.

    Every fact list that feeds the fingerprint orders by created_at alone,
    and rows written in one transaction share that timestamp (Postgres
    now() is the transaction clock). The array order - and with it the hash
    - was therefore at the mercy of physical row order, so a freshly generated
    document could be reported stale ("来源数据已变化") although not a single
    fact had changed. Permuting every list must leave the hash identical.
    """
    from app.services import documents as documents_service

    pid = _full_project(client, db)
    try:
        baseline = documents_service.compute_source_fingerprint(db, pid)
        for name in (
            "list_inputs",
            "list_requirements",
            "list_clarifications",
            "list_risks",
            "list_components",
            "list_reviews",
            "list_test_cases",
        ):
            original = getattr(documents_service, name)
            monkeypatch.setattr(
                documents_service,
                name,
                lambda *a, _orig=original, **kw: list(reversed(_orig(*a, **kw))),
            )
        assert documents_service.compute_source_fingerprint(db, pid) == baseline, (
            "the fingerprint must identify the fact set, never the row order"
        )
        assert "documents" not in _impacted_modules(_consistency(client, pid)), (
            "a pristine document must not be reported stale on a tie reorder"
        )
    finally:
        client.delete(f"{API}/projects/{pid}")
