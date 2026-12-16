"""Project health score + release gate (Sprint 26, P4).

Deterministic derived computation over existing project data (requirements /
clarifications / risks / delivery plan / documents). No new table, no migration.

Dimensions (weight):
- requirements 25%: confirmed / total (total == 0 -> 0, not started)
- clarifications 15%: answered / total (no items -> 100, nothing pending)
- risks 20%: open critical -> 0; else max(40, 100 - 10 * open_non_critical)
- delivery 20%: confirmed 100 / proposed 60 / none 0
- documents 20%: (verified + 0.5 * needs_review distinct doc types) / 8 * 100;
  deduped across states — verified wins when a type has both

Score = round(sum(score * weight) / 100). Level: >=90 healthy / >=75 good /
>=60 needs work / <60 at risk.

Release gate (all must hold): requirements 100% confirmed, no open
clarifications, no open critical risks, delivery confirmed, documents >= 75.
Each dimension carries `blocking` = whether it is currently failing the gate.
"""

from typing import TypedDict

from sqlalchemy.orm import Session

from app.models.document import DOCUMENT_TYPES
from app.models.project import Project
from app.services import deliveries, requirements as req_svc
from app.services.clarifications import list_clarifications
from app.services.documents import list_documents
from app.services.risks import list_risks

DOCUMENT_COMPLETE_THRESHOLD = 0.75  # >= 6 of 8 doc types verified



class _Dimension(TypedDict):
    key: str
    label: str
    score: float
    weight: int
    detail: str
    status: str
    blocking: bool

def compute_project_health(db: Session, project: Project) -> dict:
    """Compute health + gate for a project. Pure derived, read-only."""

    reqs = req_svc.list_requirements(db, project.id)
    clars = list_clarifications(db, project.id)
    risks = list_risks(db, project.id)
    docs = list_documents(db, project.id)
    plan = deliveries.get_delivery(db, project.id)

    # ---- requirement dimension ---------------------------------------------
    total_reqs = len(reqs)
    confirmed = sum(1 for r in reqs if r.status == "confirmed")
    req_score = (confirmed / total_reqs * 100) if total_reqs else 0.0
    req_blocking = req_score < 100
    req_detail = f"{confirmed}/{total_reqs} 已确认" if total_reqs else "尚无需求"

    # ---- clarification dimension -------------------------------------------
    total_clars = len(clars)
    answered = sum(1 for c in clars if c.status == "answered")
    clar_score = (answered / total_clars * 100) if total_clars else 100.0
    clar_blocking = answered < total_clars
    clar_detail = f"{answered}/{total_clars} 已回答" if total_clars else "无待澄清问题"

    # ---- risk dimension -----------------------------------------------------
    open_critical = [r for r in risks if r.status == "open" and r.severity == "critical"]
    open_other = [r for r in risks if r.status == "open" and r.severity != "critical"]
    risk_score = 0.0 if open_critical else max(40.0, 100.0 - 10.0 * len(open_other))
    risk_blocking = bool(open_critical)
    if open_critical:
        risk_detail = f"{len(open_critical)} 个 Critical 风险未缓解"
    elif open_other:
        risk_detail = f"{len(open_other)} 个未缓解风险"
    else:
        risk_detail = "无未缓解风险"

    # ---- delivery dimension -------------------------------------------------
    delivery_score, delivery_detail, delivery_blocking = 0.0, "无交付计划", True
    if plan is not None:
        if plan.status == "confirmed":
            delivery_score, delivery_detail, delivery_blocking = 100.0, "交付计划已确认", False
        elif plan.status == "proposed":
            delivery_score, delivery_detail = 60.0, "交付计划待确认"

    # ---- document dimension -------------------------------------------------
    # Distinct doc types only, deduped across verification states: a type with
    # both verified and needs_review rows counts once, verified wins (a newer
    # regenerate may leave an older needs_review row behind — see Sprint 26 D1).
    verified_types = {d.doc_type for d in docs if d.verification_status == "verified"}
    review_only = {
        d.doc_type
        for d in docs
        if d.verification_status == "needs_review" and d.doc_type not in verified_types
    }
    doc_score = (
        (len(verified_types) + 0.5 * len(review_only)) / len(DOCUMENT_TYPES) * 100
    )
    doc_blocking = doc_score < DOCUMENT_COMPLETE_THRESHOLD * 100
    doc_detail = f"{len(verified_types)}/8 类文档已核验" + (
        f"，另有 {len(review_only)} 类待复核" if review_only else ""
    )

    dimensions: list[_Dimension] = [
        {
            "key": "requirements",
            "label": "需求确认率",
            "score": round(req_score, 1),
            "weight": 25,
            "detail": req_detail,
            "status": _status(req_score),
            "blocking": req_blocking,
        },
        {
            "key": "clarifications",
            "label": "澄清闭环率",
            "score": round(clar_score, 1),
            "weight": 15,
            "detail": clar_detail,
            "status": _status(clar_score),
            "blocking": clar_blocking,
        },
        {
            "key": "risks",
            "label": "风险管控",
            "score": round(risk_score, 1),
            "weight": 20,
            "detail": risk_detail,
            "status": _status(risk_score),
            "blocking": risk_blocking,
        },
        {
            "key": "delivery",
            "label": "交付就绪",
            "score": round(delivery_score, 1),
            "weight": 20,
            "detail": delivery_detail,
            "status": _status(delivery_score),
            "blocking": delivery_blocking,
        },
        {
            "key": "documents",
            "label": "文档完整度",
            "score": round(doc_score, 1),
            "weight": 20,
            "detail": doc_detail,
            "status": _status(doc_score),
            "blocking": doc_blocking,
        },
    ]

    # ---- release gate -------------------------------------------------------
    blocked_by: list[str] = []
    if req_blocking:
        blocked_by.append(f"需求未全部确认（{confirmed}/{total_reqs}）" if total_reqs else "尚无需求")
    if clar_blocking:
        blocked_by.append(f"存在未闭环澄清问题（{total_clars - answered}）")
    if risk_blocking:
        blocked_by.append(f"存在未缓解 Critical 风险（{len(open_critical)}）")
    if delivery_blocking:
        blocked_by.append("交付计划未确认")
    if doc_blocking:
        blocked_by.append(f"文档完整度不足（{len(verified_types)}/8 类已核验）")
    gate_passed = not blocked_by

    score = round(sum(d["score"] * d["weight"] for d in dimensions) / 100)
    level = (
        "健康" if score >= 90 else "良好" if score >= 75 else "待改进" if score >= 60 else "风险"
    )

    return {
        "score": score,
        "level": level,
        "gate": {"passed": gate_passed, "blocked_by": blocked_by},
        "dimensions": dimensions,
    }


def _status(score: float) -> str:
    return "ok" if score >= 90 else ("warn" if score >= 60 else "danger")
