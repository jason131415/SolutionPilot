"""B2-01 (P1-08) — Requirement analyze concurrency idempotency verification.

RC4 Exit Review P1-08: "Requirement 二跑并发竞态未验证". These tests drive TWO
REAL overlapping executions of Requirement analysis on the same project (fresh
project, identical customer inputs, zero initial requirements). A threading
barrier parks both executions inside their LLM call AFTER each has read the
(pre-run, empty) existing list, so the persist critical sections overlap for
real — never a sequential A-then-B run.

Test matrix (task §14):
  TEST-CONC-01  two concurrent analyzes from an empty project do not pile up
                duplicate logical requirements
  TEST-CONC-02  DB count == API list count (and == coverage's requirement set)
  TEST-CONC-03  Requirement.code stays globally unique and gap-free
  TEST-CONC-04  a sequential analyze after the concurrent pair adds nothing
  TEST-CONC-05  two legitimate atomic siblings are never merged by dedupe
  TEST-CONC-06  a concurrent run whose dedupe yields created=0 is a normal
                idempotent outcome — no 500, no freshness/epoch anomaly
  TEST-CONC-07  semantic paraphrase race: two concurrent runs whose LLM returns
                different wordings of the SAME customer fact must not both
                persist (deterministic fuzzy dedupe cannot catch the pair)
  TEST-CONC-08  a third concurrent writer changing the snapshot DURING the
                semantic recheck: bounded retry, no duplicate, no deadlock
"""
import json
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.project import Project
from app.models.requirement import Requirement
from app.services.requirements import is_duplicate_title

_LLM_CONTENT = (
    "客户需要建设企业统一知识库平台，沉淀产品资料与标准话术。"
    "支持客服来电实时检索产品信息与话术。"
    "要求私有化部署且数据不出内网。"
)


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"B2Concur-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _add_input(client: TestClient, pid: str, content: str) -> str:
    resp = client.post(
        f"/api/v1/projects/{pid}/inputs",
        json={"title": "source", "content": content, "source": "customer"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _db_requirements(pid: str) -> list[Requirement]:
    db = SessionLocal()
    try:
        return list(
            db.scalars(select(Requirement).where(Requirement.project_id == pid))
        )
    finally:
        db.close()


def _distinct_logical_titles(rows) -> list[str]:
    """Collapse rows the deterministic dedupe would consider the same."""
    kept: list[str] = []
    for row in rows:
        if any(is_duplicate_title(row.title, t) for t in kept):
            continue
        kept.append(row.title)
    return kept


class _FakeChatResult:
    prompt_tokens = 10
    completion_tokens = 10


def _configure_barrier_fake_llm(
    monkeypatch: pytest.MonkeyPatch, payload: dict, barrier: threading.Barrier
) -> None:
    """Fake LLM whose extraction call parks on ``barrier``.

    The barrier is the concurrency control: both executions reach it only after
    their first existing-requirements read, and are released together so the
    persist critical sections overlap. Without the barrier the test would be a
    coin flip about whether the two persists actually overlap.
    """
    from app.ai import llm_client as llm_mod

    def fake_chat_json(self, messages, max_tokens=2048, temperature=0.2, **kw):
        system = messages[0]["content"] if messages else ""
        if "语义去重" in system:
            return _FakeChatResult(), {"keep": list(range(len(payload["requirements"])))}
        barrier.wait(timeout=60)
        return _FakeChatResult(), payload

    monkeypatch.setattr(llm_mod.LLMClient, "configured", property(lambda self: True))
    monkeypatch.setattr(llm_mod.LLMClient, "chat_json", fake_chat_json)


def _run_concurrent(fn, n: int = 2) -> list[tuple[str, object]]:
    """Run ``fn(db)`` in n threads, each with its own session.

    Each thread mirrors one HTTP request / one workflow job: its own Session and
    its own execution path. Any exception (e.g. an IntegrityError from a code
    collision) is captured as ("exc", ...) instead of being swallowed.
    """
    results: list[tuple[str, object]] = []

    def worker() -> None:
        db = SessionLocal()
        try:
            created = fn(db)
            results.append(("ok", len(created)))
        except Exception as exc:  # noqa: BLE001 — surface any race as a failure
            results.append(("exc", f"{type(exc).__name__}: {exc}"))
        finally:
            db.close()

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def _llm_payload(input_id: str) -> dict:
    return {
        "requirements": [
            {
                "title": "建设企业统一知识库平台，沉淀产品资料与标准话术",
                "category": "functional",
                "priority": "P1",
                "description": "统一平台",
                "source_id": input_id,
                "source_quote": "建设企业统一知识库平台",
            },
            {
                "title": "支持客服来电实时检索产品信息与话术",
                "category": "functional",
                "priority": "P1",
                "description": "来电检索",
                "source_id": input_id,
                "source_quote": "支持客服来电实时检索产品信息与话术",
            },
            {
                "title": "私有化部署且数据不出内网",
                "category": "constraint",
                "priority": "P0",
                "description": "部署约束",
                "source_id": input_id,
                "source_quote": "私有化部署且数据不出内网",
            },
        ]
    }


# ---- TEST-CONC-01 / 02 / 03 ------------------------------------------------


def test_conc_01_concurrent_analyze_no_duplicate_requirements(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """Two overlapping analyzes from an empty project: no logical duplicates,
    no IntegrityError / 500, source fields intact (A, B, D, G)."""
    pid = _make_project(client)
    try:
        input_id = _add_input(client, pid, _LLM_CONTENT)
        payload = _llm_payload(input_id)
        barrier = threading.Barrier(2)
        _configure_barrier_fake_llm(monkeypatch, payload, barrier)

        from app.agents.requirement_agent import run_requirement_agent

        results = _run_concurrent(lambda db: run_requirement_agent(db, pid).created)

        # A: both executions end the way the product allows (no 500 / no
        # duplicate-key exception).
        assert all(r[0] == "ok" for r in results), results
        # Exactly one logical set persists: one run creates N, the other is an
        # idempotent no-op.
        assert sorted(int(r[1]) for r in results) == [0, len(payload["requirements"])]

        rows = _db_requirements(pid)
        titles = [r.title for r in rows]
        # B: no duplicate logical requirement accumulated.
        assert sorted(_distinct_logical_titles(rows)) == sorted(
            i["title"] for i in payload["requirements"]
        )
        for item in payload["requirements"]:
            assert titles.count(item["title"]) == 1, titles

        # G: source_id / source_quote survive the concurrent persist intact.
        for row in rows:
            assert row.source_id == input_id
            assert row.source_quote and row.source_quote in _LLM_CONTENT
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_conc_02_db_count_equals_api_count(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """API list count == DB count == coverage requirement set (E)."""
    pid = _make_project(client)
    try:
        input_id = _add_input(client, pid, _LLM_CONTENT)
        payload = _llm_payload(input_id)
        barrier = threading.Barrier(2)
        _configure_barrier_fake_llm(monkeypatch, payload, barrier)

        from app.agents.requirement_agent import run_requirement_agent

        results = _run_concurrent(lambda db: run_requirement_agent(db, pid).created)
        assert all(r[0] == "ok" for r in results), results

        rows = _db_requirements(pid)
        api = client.get(f"/api/v1/projects/{pid}/requirements").json()
        assert len(api) == len(rows)
        assert {r["id"] for r in api} == {r.id for r in rows}

        # Coverage dispositions read the same list_requirements() the API does.
        from app.services.coverage import coverage_report

        db = SessionLocal()
        try:
            cov_ids = {
                d["requirement_id"]
                for d in coverage_report(db, pid)["requirements"]
            }
        finally:
            db.close()
        assert cov_ids == {r.id for r in rows}
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_conc_03_requirement_codes_unique_under_concurrency(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """No max(code) race: codes stay unique and gap-free after the overlap (C)."""
    pid = _make_project(client)
    try:
        input_id = _add_input(client, pid, _LLM_CONTENT)
        payload = _llm_payload(input_id)
        barrier = threading.Barrier(2)
        _configure_barrier_fake_llm(monkeypatch, payload, barrier)

        from app.agents.requirement_agent import run_requirement_agent

        results = _run_concurrent(lambda db: run_requirement_agent(db, pid).created)
        assert all(r[0] == "ok" for r in results), results

        rows = _db_requirements(pid)
        codes = sorted(r.code for r in rows)
        assert len(set(codes)) == len(codes), codes
        assert codes == [f"RQ-{i:03d}" for i in range(1, len(codes) + 1)], codes
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- TEST-CONC-04 -----------------------------------------------------------


def test_conc_04_sequential_rerun_after_concurrency_adds_nothing(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """After the concurrent pair, one ordinary sequential analyze is a no-op:
    first logical set == concurrent set == post-sequential set."""
    pid = _make_project(client)
    try:
        input_id = _add_input(client, pid, _LLM_CONTENT)
        payload = _llm_payload(input_id)
        barrier = threading.Barrier(2)
        _configure_barrier_fake_llm(monkeypatch, payload, barrier)

        from app.agents.requirement_agent import run_requirement_agent

        results = _run_concurrent(lambda db: run_requirement_agent(db, pid).created)
        assert all(r[0] == "ok" for r in results), results
        concurrent_titles = _distinct_logical_titles(_db_requirements(pid))

        # Sequential third run without the barrier (the barrier is 2-party).
        monkeypatch.undo()
        from app.ai import llm_client as llm_mod

        def plain_chat_json(self, messages, max_tokens=2048, temperature=0.2, **kw):
            system = messages[0]["content"] if messages else ""
            if "语义去重" in system:
                return _FakeChatResult(), {"keep": []}
            return _FakeChatResult(), payload

        monkeypatch.setattr(llm_mod.LLMClient, "configured", property(lambda self: True))
        monkeypatch.setattr(llm_mod.LLMClient, "chat_json", plain_chat_json)

        db = SessionLocal()
        try:
            third = run_requirement_agent(db, pid)
            assert len(third.created) == 0, [r.title for r in third.created]
        finally:
            db.close()

        rows = _db_requirements(pid)
        assert len(rows) == len(concurrent_titles)
        assert _distinct_logical_titles(rows) == concurrent_titles
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- TEST-CONC-05 -----------------------------------------------------------


def test_conc_05_concurrent_rule_engine_keeps_atomic_siblings(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """Two concurrent rule-engine analyses: the atomic siblings ("2 套管理中
    心" / "34 套交换节点") must both survive exactly once — never merged by the
    fuzzy dedupe that digit-normalisation would otherwise trigger."""
    pid = _make_project(client)
    try:
        _add_input(client, pid, "需要采购 2 套管理中心、34 套交换节点，并完成部署实施。")

        from app.services import requirements as svc

        barrier = threading.Barrier(2)
        real_list_inputs = svc.list_inputs

        def synced_list_inputs(db, project_id):
            barrier.wait(timeout=60)
            return real_list_inputs(db, project_id)

        monkeypatch.setattr(svc, "list_inputs", synced_list_inputs)

        results = _run_concurrent(lambda db: svc.analyze_requirements(db, pid))
        assert all(r[0] == "ok" for r in results), results
        assert sorted(int(r[1]) for r in results) == [0, 2]

        rows = _db_requirements(pid)
        titles = [r.title for r in rows]
        assert len(rows) == 2, titles
        assert sum("2 套管理中心" in t for t in titles) == 1, titles
        assert sum("34 套交换节点" in t for t in titles) == 1, titles
        # source_quote stays the original sentence on both siblings
        assert all(
            r.source_quote
            == "需要采购 2 套管理中心、34 套交换节点，并完成部署实施"
            for r in rows
        )
        codes = [r.code for r in rows]
        assert len(set(codes)) == len(codes), codes
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- TEST-CONC-06 -----------------------------------------------------------


def test_conc_06_created_zero_path_no_freshness_epoch_anomaly(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """A concurrent run whose dedupe yields created=0 is a normal idempotent
    outcome: no exception, and the project context clock advances exactly once
    (the creating run) with every row stamped to the resulting value (H)."""
    pid = _make_project(client)
    try:
        input_id = _add_input(client, pid, _LLM_CONTENT)
        payload = _llm_payload(input_id)

        db = SessionLocal()
        try:
            project = db.get(Project, pid)
            assert project is not None
            pre_revision = int(project.context_revision or 0)
        finally:
            db.close()

        barrier = threading.Barrier(2)
        _configure_barrier_fake_llm(monkeypatch, payload, barrier)

        from app.agents.requirement_agent import run_requirement_agent

        results = _run_concurrent(lambda db: run_requirement_agent(db, pid).created)
        # created=0 is an outcome, not a failure — both must complete normally.
        assert all(r[0] == "ok" for r in results), results
        assert sorted(int(r[1]) for r in results) == [0, len(payload["requirements"])]

        db = SessionLocal()
        try:
            project = db.get(Project, pid)
            final_revision = int(project.context_revision or 0)
            rows = list(
                db.scalars(
                    select(Requirement).where(Requirement.project_id == pid)
                )
            )
            # exactly one creating run advanced the clock; the created=0 run
            # adopted the current value instead of double-advancing it
            assert final_revision == pre_revision + 1, (pre_revision, final_revision)
            # every row carries the stamped clock value — none left behind
            assert len(rows) == len(payload["requirements"])
            assert all(r.freshness_epoch == final_revision for r in rows), [
                (r.code, r.freshness_epoch) for r in rows
            ]
        finally:
            db.close()
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- TEST-CONC-07 / 08 (semantic paraphrase race) ----------------------------

# Two wordings of the SAME customer fact. The deterministic fuzzy dedupe CANNOT
# catch this pair (verified below as a test precondition): only the semantic
# LLM judge can. Wordings deliberately chosen from the Review's example.
_WORDING_A = "支持客服来电实时检索产品信息与话术"
_WORDING_B = "客服接听电话时可即时查询商品资料和标准答复"
_PARAPHRASE_CONTENT = f"客户要求{_WORDING_A}。"

# One semantic equivalence class: wordings of the same logical requirement.
_SEMANTIC_GROUPS = [
    frozenset({_WORDING_A, _WORDING_B}),
]


def _semantic_judge_keep(existing_titles: list[str], new_items: list[dict]) -> dict:
    """Deterministic stand-in for the semantic LLM judge.

    Keeps an item only if its wording is not the same as — and not semantically
    equivalent to — any already-existing requirement. The equivalence classes
    mirror what the LLM judge would recognize.
    """
    kept = []
    for item in new_items:
        title = item["title"]
        group = next((g for g in _SEMANTIC_GROUPS if title in g), None)
        if group is not None and any(t in group for t in existing_titles):
            continue
        kept.append(item["index"])
    return {"keep": kept}


def _paraphrase_payload(input_id: str, title: str) -> dict:
    return {
        "requirements": [
            {
                "title": title,
                "category": "functional",
                "priority": "P1",
                "description": "来电检索",
                "source_id": input_id,
                "source_quote": _WORDING_A,
            }
        ]
    }


def test_conc_07_semantic_paraphrase_race_is_deduped(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """Two overlapping runs return different wordings of the same fact.

    The deterministic layer must NOT be able to catch the pair (precondition);
    only the semantic judge can. After the overlap, exactly ONE wording may
    survive — never both.
    """
    # Precondition: the deterministic fuzzy dedupe genuinely cannot catch this
    # pair, otherwise the test would not prove the semantic layer is required.
    assert not is_duplicate_title(_WORDING_A, _WORDING_B)
    assert not is_duplicate_title(_WORDING_B, _WORDING_A)

    pid = _make_project(client)
    try:
        input_id = _add_input(client, pid, _PARAPHRASE_CONTENT)
        barrier = threading.Barrier(2)
        seq_lock = threading.Lock()
        extraction_seq = iter([_paraphrase_payload(input_id, _WORDING_A),
                               _paraphrase_payload(input_id, _WORDING_B)])

        from app.ai import llm_client as llm_mod

        def fake_chat_json(self, messages, max_tokens=2048, temperature=0.2, **kw):
            system = messages[0]["content"] if messages else ""
            if "语义去重" in system:
                payload = json.loads(messages[-1]["content"])
                return _FakeChatResult(), _semantic_judge_keep(
                    payload["existing"], payload["new"]
                )
            barrier.wait(timeout=60)
            with seq_lock:
                return _FakeChatResult(), next(extraction_seq)

        monkeypatch.setattr(llm_mod.LLMClient, "configured", property(lambda self: True))
        monkeypatch.setattr(llm_mod.LLMClient, "chat_json", fake_chat_json)

        from app.agents.requirement_agent import run_requirement_agent

        results = _run_concurrent(lambda db: run_requirement_agent(db, pid).created)
        assert all(r[0] == "ok" for r in results), results
        assert sorted(int(r[1]) for r in results) == [0, 1], results

        rows = _db_requirements(pid)
        titles = [r.title for r in rows]
        # The semantic pair must collapse to exactly one wording.
        assert len(rows) == 1, titles
        assert titles[0] in (_WORDING_A, _WORDING_B), titles
        # codes stay unique even in the collapsed world
        assert [r.code for r in rows] == ["RQ-001"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_conc_08_snapshot_change_during_recheck_bounded_retry(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """A third concurrent writer commits while the loser's semantic recheck is
    in flight, changing the snapshot AGAIN. The optimistic recheck must retry
    (bounded), end idempotently, and never duplicate / deadlock / loop."""
    pid = _make_project(client)
    try:
        input_id = _add_input(client, pid, _PARAPHRASE_CONTENT)
        barrier = threading.Barrier(2)
        seq_lock = threading.Lock()
        extraction_seq = iter([_paraphrase_payload(input_id, _WORDING_A),
                               _paraphrase_payload(input_id, _WORDING_B)])
        judge_recheck_started = threading.Event()
        third_writer_done = threading.Event()
        judge_lock = threading.Lock()
        judge_call_count = 0

        from app.ai import llm_client as llm_mod

        def fake_chat_json(self, messages, max_tokens=2048, temperature=0.2, **kw):
            nonlocal judge_call_count
            system = messages[0]["content"] if messages else ""
            if "语义去重" in system:
                payload = json.loads(messages[-1]["content"])
                with judge_lock:
                    judge_call_count += 1
                    first_judge = judge_call_count == 1
                if first_judge:
                    # This is the loser's recheck judge: park it until the third
                    # writer commits, so the snapshot changes again before the
                    # next lock verification.
                    judge_recheck_started.set()
                    assert third_writer_done.wait(timeout=60), "third writer timed out"
                return _FakeChatResult(), _semantic_judge_keep(
                    payload["existing"], payload["new"]
                )
            barrier.wait(timeout=60)
            with seq_lock:
                return _FakeChatResult(), next(extraction_seq)

        monkeypatch.setattr(llm_mod.LLMClient, "configured", property(lambda self: True))
        monkeypatch.setattr(llm_mod.LLMClient, "chat_json", fake_chat_json)

        from app.agents.requirement_agent import run_requirement_agent

        results: list[tuple[str, object]] = []
        threads: list[threading.Thread] = []

        def worker() -> None:
            db = SessionLocal()
            try:
                created = run_requirement_agent(db, pid).created
                results.append(("ok", len(created)))
            except Exception as exc:  # noqa: BLE001
                results.append(("exc", f"{type(exc).__name__}: {exc}"))
            finally:
                db.close()

        for _ in range(2):
            t = threading.Thread(target=worker)
            t.start()
            threads.append(t)

        # Third concurrent writer: waits for the loser's recheck judge to park,
        # then commits an unrelated requirement on its own session, then lets
        # the judge proceed.
        assert judge_recheck_started.wait(timeout=15), "recheck judge never ran"
        third_title = "第三方并发写入的新需求（人工）"
        resp = client.post(
            f"/api/v1/projects/{pid}/requirements",
            json={"title": third_title, "category": "functional", "priority": "P1"},
        )
        assert resp.status_code == 201, resp.text
        third_writer_done.set()

        for t in threads:
            t.join(timeout=60)
        assert not any(t.is_alive() for t in threads), "worker deadlock"
        # No exception / no IntegrityError, and the retry stayed bounded.
        assert all(r[0] == "ok" for r in results), results
        assert judge_call_count <= 8, judge_call_count

        rows = _db_requirements(pid)
        titles = [r.title for r in rows]
        # exactly one of the two wordings + the third writer's row; the loser
        # contributed nothing.
        assert len(rows) == 2, titles
        assert sum(t in (_WORDING_A, _WORDING_B) for t in titles) == 1, titles
        assert third_title in titles, titles
        codes = [r.code for r in rows]
        assert len(set(codes)) == len(codes), codes
    finally:
        client.delete(f"/api/v1/projects/{pid}")
