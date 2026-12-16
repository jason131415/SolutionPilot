"""文档新版本保存及原文重验；导出不改变核验状态。"""
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select

from app.models.document import Document
from app.models.project import Project
from app.services import documents as docs
from app.services.document_state import DocumentFactSnapshot, check_document_state_consistency
from app.services.review_gate import gate_status


def owned(db, project_id, doc_id):
    doc = docs.get_document(db, doc_id)
    if doc.project_id != project_id:
        raise HTTPException(404, "Document not found")
    return doc


def save(db, project_id, doc_id, content, actor_id, expected_hash):
    db.scalar(select(Project).where(Project.id == project_id).with_for_update().execution_options(populate_existing=True))
    old = owned(db, project_id, doc_id)
    from app.services.proposal_diagram import MARK
    original_diagram = MARK.search(old.content or '')
    content = MARK.sub('', content)
    if original_diagram:
        content += '\n\n' + original_diagram.group(0)
    current = docs.compute_source_fingerprint(db, project_id)
    if expected_hash != current:
        raise HTTPException(409, "项目来源已变化，请刷新并核对来源后保存")
    versions = db.scalars(select(Document.version).where(Document.project_id == project_id,
                                                        Document.doc_type == old.doc_type)).all()
    version = str(max(Decimal(v) for v in versions) + Decimal("0.1"))
    doc = Document(project_id=project_id, doc_type=old.doc_type, title=old.title,
                   content=content, source_type="manual", version=version,
                   source_hash=current, verification_status="pending", missing_facts=[],
                   generation_audit={"source": "manual", "actor_id": actor_id, "parent_id": old.id,
                                     "parent_version": old.version})
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def verify(db, project_id, doc_id):
    db.scalar(select(Project).where(Project.id == project_id).with_for_update().execution_options(populate_existing=True))
    doc = owned(db, project_id, doc_id)
    current = docs.compute_source_fingerprint(db, project_id)
    requirements = docs.list_requirements(db, project_id)
    inputs = docs.list_inputs(db, project_id)
    clarifications = docs.list_clarifications(db, project_id)
    risks = docs.list_risks(db, project_id)
    blueprint = docs.get_blueprint(db, project_id)
    reviews = docs.list_reviews(db, project_id)
    review = reviews[0] if reviews else None
    poc = docs.get_poc(db, project_id)
    cases = docs.list_test_cases(db, project_id) if poc else []
    delivery = docs.get_delivery(db, project_id)
    state = DocumentFactSnapshot.from_loaded(requirements, clarifications, risks, blueprint, review, poc, cases, delivery)
    basis = docs.build_delivery_basis(inputs, requirements, clarifications, blueprint, delivery)
    ok, facts, targets = docs._quality_check_detailed(
        doc.doc_type, doc.content, requirements, review, poc, cases, delivery, blueprint, risks,
        project=db.get(Project, project_id), tender=docs.build_tender_response_index(inputs, requirements),
        basis=basis, clarifications=clarifications, state=state)
    conflicts, omissions = check_document_state_consistency(doc.doc_type, doc.content, state, clarifications, risks)
    if doc.doc_type in docs.DEPLOYMENT_DOC_TYPES:
        conflicts += docs.deployment_grounding_violations(doc.content, basis["deployment"])
    missing = [{"fact": f, "target": t} for f, t in zip(facts, targets)]
    missing += [{"fact": f, "target": "solution"} for f in conflicts + omissions]
    gate = gate_status(db, project_id)
    if not gate["formally_releasable"]:
        missing.append({"fact": "当前方案未满足正式下游资格，请在方案问题清单修正后重验", "target": "solution"})
    if any(r.status != "confirmed" for r in requirements):
        missing.append({"fact": "存在未人工确认需求", "target": "requirements"})
    if doc.source_hash != current:
        missing.append({"fact": "来源版本已变化，请保存核对后的新版本", "target": "requirements"})
    doc.verification_status = "verified" if ok and not missing else "needs_review"
    doc.missing_facts = missing
    db.commit()
    db.refresh(doc)
    return doc
