"""确定性风险筛查与可追溯人工批量操作，机器检查不确认需求。"""
import hashlib
import json
import re
from difflib import SequenceMatcher
from collections import Counter
from functools import lru_cache

from fastapi import HTTPException
from sqlalchemy import select

from app.models.customer_input import CustomerInput
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.requirement_review import RequirementReviewEvent
from app.services.context_revision import touch_project_context

CRITICAL = re.compile(r"SLA|ISO|CMMI|资格|安全|合规|验收|交付|期限|集成|对接|排除|不纳入|不属于|预留|价格|成本|预算|必须|不得|至少|不超过|\d+\s*(?:秒|分钟|小时|天|年|%|元)", re.I)
AMBIGUOUS = re.compile(r"尽量|适当|可能|待定|待确认|视情况|若干|等功能|较快|友好")


def scope_position(text):
    # 对同一明确命名对象比对纳入/排除；不把不同系统的动作混为一项。
    subjects = set(re.findall(r"([\w\u4e00-\u9fff]{2,24}?)(?:整体)?(?:集成|对接|新建|采购)", text))
    excluded = bool(re.search(r"不属于本期|不纳入本期|不包含|不在本期|排除(?!条款|清单)|仅预留接口|不得纳入", text))
    positive = re.sub(r"不属于|不纳入|不得纳入|不包含", "", text)
    included = bool(re.search(r"纳入本期|属于本期|本期交付|本期实施", positive)) and not excluded
    return subjects, excluded, included


def validate_source(db, project_id, source_id, quote):
    if not source_id:
        return
    source = db.get(CustomerInput, source_id)
    if source is None or source.project_id != project_id:
        raise HTTPException(422, "来源不存在或不属于当前项目")
    if quote and quote not in source.content:
        raise HTTPException(422, "原文摘录不在所选来源中，请重新绑定")


def fingerprint(req, source=None):
    fields = ("title", "description", "category", "priority", "source_id", "source_quote", "assumption")
    data = {k: getattr(req, k) for k in fields}
    data["source_content"] = source.content if source else None
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@lru_cache(maxsize=2)
def _relations(snapshot):
    """Bounded immutable cache; source validation and fingerprints are never cached.

    A status-only review can reuse pair analysis. Text, identity or code edits
    change the key automatically. Return tuples so callers cannot poison it.
    """
    texts = {rid: text for rid, _code, text in snapshot}
    normalized = {rid: re.sub(r"\d+", "#", text) for rid, text in texts.items()}
    numbers = {rid: re.findall(r"\d+", text) for rid, text in texts.items()}
    scopes = {rid: scope_position(text) for rid, text in texts.items()}
    # Candidate index: normalize each distinct text once. Character multiset
    # overlap is the exact quick_ratio upper bound; rejecting below .93 cannot
    # hide a pair accepted by SequenceMatcher. Preserve ordered pairs because
    # matching can be asymmetric.
    unique = tuple(set(normalized.values()))
    histograms = {text: Counter(text) for text in unique}
    candidates = {text: set() for text in unique}
    for index, left in enumerate(unique):
        candidates[left].add(left)
        for right in unique[index + 1:]:
            length = len(left) + len(right)
            if not length or 2 * min(len(left), len(right)) < .93 * length:
                continue
            other_histogram = histograms[right]
            overlap = sum(min(count, other_histogram.get(char, 0)) for char, count in histograms[left].items())
            if 2 * overlap < .93 * length:
                continue
            if _similar(left, right):
                candidates[left].add(right)
            if _similar(right, left):
                candidates[right].add(left)
    result = {}
    for rid, _code, text in snapshot:
        related = []
        for oid, code, other_text in snapshot:
            if rid == oid:
                continue
            kind = None
            if text == other_text:
                kind = "重复"
            elif (scopes[rid][0] & scopes[oid][0] and
                  ((scopes[rid][1] and scopes[oid][2]) or (scopes[oid][1] and scopes[rid][2]))):
                kind = "范围冲突"
            else:
                if normalized[oid] in candidates[normalized[rid]]:
                    kind = "数值冲突" if numbers[rid] != numbers[oid] else "高度相似"
            if kind:
                related.append((oid, code, kind))
        result[rid] = tuple(related)
    return result


@lru_cache(maxsize=16384)
def _similar(left, right):
    # Collapse equal normalized candidates before expensive matching. Direction
    # stays in the key: SequenceMatcher can be asymmetric. This also incrementally
    # reuses unchanged pairs after a local edit, without changing the threshold.
    if left == right:
        return True
    matcher = SequenceMatcher(None, left, right)
    return matcher.real_quick_ratio() >= .93 and matcher.quick_ratio() >= .93 and matcher.ratio() >= .93


def assess(rows, sources):
    result = {}
    texts = {r.id: (r.title + " " + (r.description or "")).strip() for r in rows}
    relations = _relations(tuple(sorted((r.id, r.code, texts[r.id]) for r in rows)))
    order = {r.id: index for index, r in enumerate(rows)}
    for req in rows:
        source = sources.get(req.source_id)
        quote = req.source_quote or ""
        text = texts[req.id]
        reasons, related = [], []
        anchored = bool(source and quote.strip() and quote in source.content)
        if not anchored:
            reasons.append("缺失或未锚定可信来源")
        if CRITICAL.search(text) or req.category in ("security", "compliance", "integration", "constraint", "business") or req.priority == "P0":
            reasons.append("关键业务约束，需逐条人工审核")
        high = bool(reasons)
        title = re.sub(r"[\W_]", "", req.title).lower()
        pairs = {title[i:i+2] for i in range(max(0, len(title)-1))}
        if pairs and sum(p in quote.lower() for p in pairs) / len(pairs) < .5:
            reasons.append("标题与原文对应存疑，需人工复核")
        if AMBIGUOUS.search(text):
            reasons.append("表达含糊或待确认")
        if not req.description or len(req.description.strip()) < 8:
            reasons.append("正文不足，无法保守判为低风险")
        if req.category not in ("functional", "non_functional") and not high:
            reasons.append("分类需复核")
        # 仅完全有来源、标题与正文不矛盾且证据含完整正文才允许低风险。
        if anchored and req.description and req.description not in quote:
            reasons.append("结构化正文与原文存在差异，需对照")
        for oid, code, kind in sorted(relations[req.id], key=lambda item: order[item[0]]):
            related.append({"id": oid, "code": code, "kind": kind})
            if kind in ("范围冲突", "数值冲突"):
                high = True
        if related:
            reasons.append("发现重复、相似或数值差异；保留所有独立来源")
        level = "high" if high else "medium" if reasons else "low"
        result[req.id] = {
            "risk": level, "reasons": reasons, "related": related,
            "machine_validated": anchored, "human_confirmed": req.status == "confirmed",
            "fingerprint": fingerprint(req, source),
            "source_title": source.title if source else "未知 / 待绑定",
            "source_content": None,
            "source_location": "文本来源，无页码定位" if source else "来源未知",
        }
    return result


def report(db, project_id):
    rows = list(db.scalars(select(Requirement).where(Requirement.project_id == project_id)).all())
    sources = {s.id: s for s in db.scalars(select(CustomerInput).where(CustomerInput.project_id == project_id)).all()}
    result = assess(rows, sources)
    for req in rows:
        text = req.title + ' ' + (req.description or '')
        kinds = []
        for key, pattern in (
            ('sla', r'SLA|故障.{0,20}(?:响应|到场|解决)'),
            ('qualification', r'ISO|CMMI|资质|资格|加分|废标'),
            ('scope', r'排除|不纳入|不属于|不包含|预留|范围'),
            ('integration', r'SSO|集成|对接|接口|数据交换'),
            ('deployment', r'部署|拓扑|物理位置'),
        ):
            if re.search(pattern, text, re.I):
                kinds.append(key)
        result[req.id]['obligation_types'] = kinds or ['general']
    return result


def event_read(event):
    return {"id": event.id, "actor_id": event.actor_id, "action": event.action,
            "created_at": event.created_at.isoformat(), "details": event.details}


def history(db, project_id):
    return [event_read(e) for e in db.scalars(select(RequirementReviewEvent).where(
        RequirementReviewEvent.project_id == project_id).order_by(RequirementReviewEvent.created_at.desc())).all()]


def batch(db, project_id, actor_id, payload):
    # 项目行锁使重复请求和两个并发审核在同一事务内按序执行。
    db.scalar(select(Project).where(Project.id == project_id).with_for_update().execution_options(populate_existing=True))
    previous = db.scalar(select(RequirementReviewEvent).where(
        RequirementReviewEvent.project_id == project_id, RequirementReviewEvent.request_id == payload.request_id))
    if previous:
        if previous.actor_id != actor_id or previous.details.get("request") != payload.model_dump():
            raise HTTPException(409, "操作编号已用于不同请求")
        return previous.details
    risks = report(db, project_id)
    ids = list(dict.fromkeys(payload.requirement_ids))
    rows = {r.id: r for r in db.scalars(select(Requirement).where(
        Requirement.project_id == project_id, Requirement.id.in_(ids))).all()}
    changes, failures = [], []
    target = {"confirm": "confirmed", "return": "proposed", "clarify": "proposed"}[payload.action]
    for rid in ids:
        req = rows.get(rid)
        reason = None
        if req is None:
            reason = "需求不存在或不可访问"
        elif payload.fingerprints.get(rid) != risks[rid]["fingerprint"]:
            reason = "来源或需求已变化，请刷新后审核"
        elif payload.action == "confirm" and risks[rid]["risk"] != "low" and not (
            payload.group_reviewed and len(ids) <= 50 and risks[rid]["risk"] == "medium"
            and risks[rid]["machine_validated"]
        ):
            reason = "中高风险须对照原文人工审核，禁止普通批量确认"
        if reason:
            failures.append({"id": rid, "reason": reason})
            continue
        changes.append({"id": rid, "code": req.code, "before": req.status, "after": target,
                        "source_fingerprint": risks[rid]["fingerprint"]})
        req.status = target
    if any(c["before"] != c["after"] for c in changes):
        epoch = touch_project_context(db, project_id, "requirement")
        for c in changes:
            rows[c["id"]].freshness_epoch = epoch
    details = {"request": payload.model_dump(), "changes": changes, "failures": failures,
               "succeeded": len(changes), "failed": len(failures)}
    if payload.group_reviewed:
        from uuid import uuid5, NAMESPACE_URL
        for change in changes:
            db.add(RequirementReviewEvent(project_id=project_id, actor_id=actor_id,
                request_id=str(uuid5(NAMESPACE_URL, project_id + payload.request_id + change['id'])),
                action="group_item_review", details={"changes": [change], "succeeded": 1, "failed": 0,
                    "parent_request_id": payload.request_id, "explicit_group_review": True}))
    db.add(RequirementReviewEvent(project_id=project_id, request_id=payload.request_id,
           actor_id=actor_id, action=payload.action, details=details))
    db.commit()
    return details
