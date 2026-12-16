"""Agent evaluation metrics (spec §19-21).

Metrics computed against gold fixtures:
- schema_validity           Agent output passed Pydantic schema validation
- requirement_recall        extracted requirements covering gold set
- duplicate_rate            duplicated extractions / total extractions
- hallucination_rate        extractions without input evidence / total
- clarification_relevance   generated clarifications related to inputs/requirements
- reviewer_finding_quality  findings hitting gold risks & severity weight
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from fastapi import HTTPException

from app.agents.clarification_agent import run_clarification_agent
from app.agents.requirement_agent import run_requirement_agent
from app.agents.review_agent import run_review_agent
from app.models.customer_input import CustomerInput
from app.models.user import User
from app.services.inputs import create_text_input
from app.schemas.customer_input import CustomerInputCreate, InputSource
from typing import cast

FIXTURES_DIR = Path(__file__).resolve().parent.parent.parent / "tests" / "fixtures"

STOPWORDS = {"需要", "支持", "要求", "以及", "并且", "系统", "客户", "实现", "提供", "满足"}


def load_fixture(name: str) -> dict:
    path = FIXTURES_DIR / f"{name}.json"
    if not path.exists():
        raise HTTPException(status_code=422, detail=f"Evaluation fixture not found: {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def list_fixtures() -> list[str]:
    if not FIXTURES_DIR.exists():
        return []
    return sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))


def _tokens(text: str) -> set[str]:
    if not text:
        return set()
    zh = {w for w in re.split(r"\s+", re.sub(r"[a-zA-Z0-9]+", " ", text)) if len(w) >= 2 and w not in STOPWORDS}
    en = {w.lower() for w in re.findall(r"[a-zA-Z]{3,}", text or "")}
    return zh | en


def _title_tokens(title: str) -> set[str]:
    return _tokens(title)


def _zh_ngrams(text: str, n: int = 3) -> set[str]:
    """Chinese char n-grams (no word segmentation): captures paraphrase evidence."""
    chars = re.sub(r"[a-zA-Z0-9\s]+", "", text or "")
    if len(chars) < n:
        return {chars} if chars else set()
    return {chars[i : i + n] for i in range(len(chars) - n + 1)}


def _gold_hit(extracted_title: str, gold_title: str) -> bool:
    """Substring, token-overlap, or char n-gram match (paraphrase tolerant)."""
    a, b = extracted_title.strip(), gold_title.strip()
    if not a or not b:
        return False
    if b in a or a in b:
        return True
    ta, tb = _title_tokens(a), _title_tokens(b)
    if tb and len(ta & tb) / len(tb) >= 0.4:
        return True
    # Chinese 3-gram overlap: LLM paraphrases usually keep key phrases
    na, nb = _zh_ngrams(a), _zh_ngrams(b)
    if nb:
        return len(na & nb) / len(nb) >= 0.35
    return False


def _evidence(title: str, corpus: str) -> bool:
    """A title has input evidence when its tokens or any char 3-gram appear in the corpus.

    Paraphrased LLM titles keep key phrases from the input, so 3-gram hits count
    as evidence; only content with no traceable input basis is a hallucination.
    """
    corpus_lower = corpus.lower()
    if any(tok.lower() in corpus_lower for tok in _title_tokens(title)):
        return True
    return any(gram in corpus_lower for gram in _zh_ngrams(title))


DOMAIN_WORDS = {
    "用户", "规模", "并发", "部署", "环境", "集成", "安全", "预算", "时间", "上线",
    "范围", "权限", "数据", "渠道", "周期", "培训", "运维", "客户", "系统", "平台",
    "员工", "文档", "检索", "问答", "助手", "渠道", "考核", "验收",
}

RISK_WORDS = {
    "风险", "安全", "合规", "性能", "权限", "数据", "集成", "延迟", "可用性",
    "成本", "预算", "上线", "运维", "培训", "验收", "并发", "容量", "备份",
    "恢复", "容灾", "日志", "审计", "加密", "单点", "隔离", "治理", "响应",
    "扩展", "隐私", "合规性", "故障",
}


def _overlap(a: str, b: str) -> bool:
    ta, tb = _title_tokens(a), _title_tokens(b)
    return bool(ta & tb)


def _domain_relevant(text: str) -> bool:
    return any(w in text for w in DOMAIN_WORDS)


def _project_inputs(db: Session, project_id: str) -> list[CustomerInput]:
    return list(
        db.scalars(
            select(CustomerInput)
            .where(CustomerInput.project_id == project_id)
            .order_by(CustomerInput.created_at.asc())
        ).all()
    )


def _normalize_source(raw: str | None) -> InputSource:
    """Map fixture source labels to the CustomerInputCreate enum."""
    return cast(InputSource, {"rfp": "other"}.get(raw or "", raw or "other"))


def evaluate_agents(
    db: Session,
    project_id: str,
    user: User,
    fixture: str | None = None,
    gold_requirements: list[str] | None = None,
    gold_clarifications: list[str] | None = None,
    gold_risks: list[str] | None = None,
) -> dict:
    """Run the agent evaluation on an ISOLATED throwaway project (A10).

    Previously the evaluation wrote fixture inputs / risks / requirements /
    clarifications / reviews into the caller's project, polluting real business
    data. Now every run happens inside a temporary `__eval__` project which is
    deleted afterwards (DB-level CASCADE cleans all children), and
    `schema_validity` is computed from the actual AgentRun statuses instead of
    being hard-coded to 100.
    """
    from app.services import projects as project_service
    from app.schemas.project import ProjectCreate
    from app.models.project import Project

    # 1) isolate: create a throwaway evaluation project
    eval_project = project_service.create_project(
        db,
        user,
        ProjectCreate(name=f"__eval__{uuid.uuid4().hex[:8]}"),
    )
    eval_id = eval_project.id
    try:
        return _evaluate_in_project(
            db, eval_id, fixture, gold_requirements, gold_clarifications, gold_risks
        )
    finally:
        # 2) teardown: remove the throwaway project (CASCADE deletes all children)
        try:
            project = db.get(Project, eval_id)
            if project is not None:
                project_service.delete_project(db, project)
        except Exception:
            db.rollback()


def _evaluate_in_project(
    db: Session,
    eval_id: str,
    fixture: str | None,
    gold_requirements: list[str] | None,
    gold_clarifications: list[str] | None,
    gold_risks: list[str] | None,
) -> dict:
    fixture_data = load_fixture(fixture) if fixture else None
    if fixture_data:
        gold_requirements = list(fixture_data.get("gold_requirements", []))
        gold_clarifications = fixture_data.get("gold_clarifications", [])
        gold_risks = fixture_data.get("gold_risks", [])
        # seed inputs (dedupe by content)
        existing = {i.content for i in _project_inputs(db, eval_id)}
        for inp in fixture_data.get("inputs", []):
            if inp["content"] not in existing:
                create_text_input(
                    db,
                    eval_id,
                    CustomerInputCreate(
                        title=inp.get("title", "input"),
                        content=inp["content"],
                        source=_normalize_source(inp.get("source")),
                    ),
                )
                existing.add(inp["content"])

    gold_requirements = gold_requirements or []
    gold_clarifications = gold_clarifications or []
    gold_risks = gold_risks or []

    # seed risk register so the Review Agent has preset risk topics to audit
    # against (otherwise findings are only state audits: no confirmed RQ etc.)
    from app.services.risks import generate_risks, list_risks

    if not list_risks(db, eval_id):
        generate_risks(db, eval_id)

    # ---- run agents (each records an AgentRun: success/fallback/failed) ----
    req_result = run_requirement_agent(db, eval_id)
    cla_result = run_clarification_agent(db, eval_id)
    rev_result = run_review_agent(db, eval_id)

    # metrics measure the agent's full extraction state for the project
    # (stable across repeated runs; AgentRun audit is per-run above)
    from app.services.clarifications import list_clarifications
    from app.services.requirements import list_requirements
    from app.services.reviews import list_reviews

    all_requirements = list_requirements(db, eval_id)
    all_clarifications = list_clarifications(db, eval_id)
    reviews = list_reviews(db, eval_id)

    extracted = [r.title for r in all_requirements]
    cla_pool = all_clarifications
    review = reviews[0] if reviews else None
    gold_lower = {g.lower() for g in gold_requirements}

    # ---- requirement metrics ----
    unique = len({e.lower() for e in extracted})
    n = len(extracted)
    hit_gold = [g for g in gold_requirements if any(_gold_hit(e, g) for e in extracted)]
    recall = (len(hit_gold) / len(gold_requirements) * 100) if gold_requirements else 0.0
    duplicate_rate = (1 - unique / n) * 100 if n else 0.0
    input_corpus = "\n".join((i.content or "") for i in _project_inputs(db, eval_id))
    hallucinated = [t for t in extracted if not _evidence(t, input_corpus)]
    hallucination_rate = (len(hallucinated) / n * 100) if n else 0.0
    # A10: schema_validity is measured from the actual AgentRun statuses
    # (success/fallback = schema-validated output; failed = validation failure).
    run_records = [
        {"agent": "requirement", "status": req_result.status},
        {"agent": "clarification", "status": cla_result.status},
        {"agent": "review", "status": rev_result.status},
    ]
    passed = sum(1 for r in run_records if r["status"] in ("success", "fallback"))
    schema_validity = passed / len(run_records) * 100.0

    # ---- clarification relevance ----
    cla_texts = [c.question for c in cla_pool]
    relevant = 0
    cla_detail: list[dict] = []
    for c in cla_pool:
        text = f"{c.question} {c.why or ''}"
        hit = (
            _domain_relevant(text)
            or any(_overlap(text, g) for g in gold_clarifications)
            or any(_overlap(text, r) for r in extracted)
            or any(_overlap(text, r) for r in gold_requirements)
        )
        if hit:
            relevant += 1
        cla_detail.append({"title": c.question[:60], "question": c.question, "relevant": hit})
    clarification_relevance = (relevant / len(cla_texts) * 100) if cla_texts else 0.0

    # ---- reviewer finding quality ----
    # Note on calibration (Sprint 16): gold_risks are business risk topics
    # (交付周期/合规要求…), while review findings are project-state audits
    # (需求未确认/风险未识别/组件缺失…). They sit on different semantic
    # dimensions, so FQ is inherently low for both rule-engine and LLM output.
    # RISK_WORDS co-occurrence rescues paraphrase matches; the score should be
    # read as "audit findings that also hit preset business risk topics".
    findings = review.findings if review else []
    severity_weight = {"critical": 1.0, "high": 0.8, "medium": 0.5, "low": 0.2}
    hit_count = 0
    finding_detail: list[dict] = []
    for f in findings:
        title = f.get("title", "")
        desc = f.get("description", "") or ""
        text = f"{title} {desc}".lower()
        hit = False
        hit_via = ""
        if gold_risks:
            for r in gold_risks:
                if _gold_hit(title, r) or _gold_hit(desc, r):
                    hit = True
                    hit_via = "ngram"
                    break
                # domain-word co-occurrence: LLM phrasing differs from gold,
                # but same risk domain words (安全/合规/性能/数据…) count as a hit
                words_f = {w for w in RISK_WORDS if w in title or w in desc}
                words_g = {w for w in RISK_WORDS if w in r}
                if words_f & words_g:
                    hit = True
                    hit_via = "domain-word:" + ",".join(sorted(words_f & words_g))
                    break
        if hit:
            hit_count += 1
        finding_detail.append(
            {
                "severity": f.get("severity"),
                "title": title,
                "hit_gold_risk": hit,
                "hit_via": hit_via,
            }
        )
    if findings:
        severity_score = min(
            100.0,
            sum(severity_weight.get(f.get("severity", "low"), 0.2) for f in findings)
            / len(findings)
            * 100,
        )
        # risk_hit_score caps at 100: multiple findings can hit the same gold
        # risk theme, so hit_count / len(gold_risks) alone may exceed 100.
        risk_hit_score = (
            min(100.0, hit_count / len(gold_risks) * 100) if gold_risks else 50.0
        )
        reviewer_finding_quality = 0.6 * risk_hit_score + 0.4 * severity_score
    else:
        reviewer_finding_quality = 0.0

    metrics = {
        "schema_validity": round(schema_validity, 1),
        "requirement_recall": round(recall, 1),
        "duplicate_rate": round(duplicate_rate, 1),
        "hallucination_rate": round(hallucination_rate, 1),
        "clarification_relevance": round(clarification_relevance, 1),
        "reviewer_finding_quality": round(reviewer_finding_quality, 1),
    }

    return {
        "fixture": fixture,
        "isolated": True,
        "gold_counts": {
            "requirements": len(gold_requirements),
            "clarifications": len(gold_clarifications),
            "risks": len(gold_risks),
        },
        "metrics": metrics,
        "detail": {
            "requirements": [
                {"title": t, "in_gold": t.lower() in gold_lower, "has_evidence": _evidence(t, input_corpus)}
                for t in extracted
            ],
            "clarifications": cla_detail,
            "review_findings": finding_detail,
        },
        "runs": run_records,
    }
