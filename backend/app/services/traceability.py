"""Full-chain traceability (spec §13): Requirement → Component → ADR → PoC Test → Delivery Task.

Requirement → Component uses the persisted related_requirement_ids on components
(Sprint 4). The remaining links are derived deterministically at read time via a
capability keyword map, so no migration of existing PoC/Delivery data is needed.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.requirement import Requirement
from app.schemas.adr import TraceabilityNode, TraceabilityResponse
from app.services.adrs import list_adrs
from app.services.deliveries import get_delivery
from app.services.pocs import get_poc, list_test_cases
from app.services.solution import get_blueprint, list_components

CAPABILITY_KEYWORDS = {
    "知识问答": ["问答", "知识", "检索", "文档", "rag", "RAG"],
    "权限控制": ["权限", "授权", "越权", "role", "角色"],
    "数据安全合规": ["安全", "合规", "数据不出域", "审计", "不出域"],
    "私有化部署": ["私有化", "本地部署", "不出域", "部署", "docker", "k8s"],
    "系统集成": ["集成", "sharepoint", "confluence", "erp", "crm", "api", "连接"],
    "性能": ["性能", "响应", "延迟", "并发", "p95"],
    "部署运维": ["部署", "运维", "监控", "上线", "环境"],
    "预算成本": ["预算", "成本", "有限"],
}


def _capabilities(text: str) -> set[str]:
    result = set()
    lowered = text.lower()
    for cap, keywords in CAPABILITY_KEYWORDS.items():
        if any(k.lower() in lowered for k in keywords):
            result.add(cap)
    return result


def _requirement_caps(req: Requirement) -> set[str]:
    return _capabilities(f"{req.title or ''} {req.description or ''}")


def build_traceability(db: Session, project_id: str) -> TraceabilityResponse:
    from app.services.requirements import list_requirements

    requirements = list_requirements(db, project_id)
    blueprint = get_blueprint(db, project_id)
    components = list_components(db, project_id) if blueprint else []
    adrs = list_adrs(db, project_id)
    poc = get_poc(db, project_id)
    test_cases = list_test_cases(db, project_id) if poc else []
    delivery = get_delivery(db, project_id)

    rq_caps = {r.id: _requirement_caps(r) for r in requirements}

    # requirements (upstream: source inputs, not part of chain)
    requirement_nodes = [
        TraceabilityNode(
            id=r.id,
            code=r.code,
            title=r.title,
            status=r.status,
            related=[c.name for c in components if r.id in (c.related_requirement_ids or [])],
        )
        for r in requirements
    ]

    # components
    component_nodes = [
        TraceabilityNode(
            id=c.id,
            code=c.name,
            title=f"{c.name}（{c.type}）",
            status=c.status,
            related=[
                r.code for r in requirements if r.id in (c.related_requirement_ids or [])
            ],
        )
        for c in components
    ]

    # adrs (related_components persisted; upstream requirements via components)
    comp_by_id = {c.id: c for c in components}
    adr_nodes = []
    for adr in adrs:
        linked_comp_codes = [
            comp_by_id[cid].name for cid in (adr.related_component_ids or []) if cid in comp_by_id
        ]
        linked_rq = sorted(
            {
                r.code
                for cid in (adr.related_component_ids or [])
                if cid in comp_by_id
                for r in requirements
                if r.id in (comp_by_id[cid].related_requirement_ids or [])
            }
        )
        adr_nodes.append(
            TraceabilityNode(
                id=adr.id,
                code=adr.code,
                title=adr.title,
                status=adr.status,
                related=linked_comp_codes + linked_rq,
            )
        )

    # poc test cases (derived by capability match)
    tc_nodes = []
    for tc in test_cases:
        tc_caps = _capabilities(f"{tc.scenario or ''} {tc.description or ''}")
        linked = [r.code for r in requirements if rq_caps[r.id] & tc_caps]
        tc_nodes.append(
            TraceabilityNode(
                id=tc.id,
                code=tc.code,
                title=tc.scenario or tc.code,
                status=tc.status,
                related=linked,
            )
        )

    # wbs tasks (derived by capability match)
    wbs_nodes = []
    if delivery:
        for w in delivery.wbs:
            caps = _capabilities(w.get("task", ""))
            linked = [r.code for r in requirements if rq_caps[r.id] & caps]
            wbs_nodes.append(
                TraceabilityNode(
                    id=w.get("code", ""),
                    code=w.get("code", ""),
                    title=w.get("task", ""),
                    status=f"P{w.get('phase', '?')}",
                    related=linked,
                )
            )

    from app.services.coverage import coverage_report

    return TraceabilityResponse(
        requirements=requirement_nodes,
        components=component_nodes,
        adrs=adr_nodes,
        poc_test_cases=tc_nodes,
        wbs=wbs_nodes,
        # P0-Q4: additive coverage dispositions + P0/P1 gate, so the UI and the
        # review step read the same numbers.
        coverage=coverage_report(db, project_id)["summary"],
    )
