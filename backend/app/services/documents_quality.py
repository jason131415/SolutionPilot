"""Document quality checks (Sprint 35B).

Pure functions — no DB access. Operate on already-loaded data structures.
"""
import json
import re

from app.services.tender_response import check_tender_response

_NUM_UNIT = re.compile(r"\d+(?:\.\d+)?\s*(?:并发|秒|分钟|天|周|月|%|万元|人|台|次|GB|TB|张|年|倍|小时)")

# ---------------------------------------------------------------------------
# R01: structured metrics (name + comparison direction + value + unit).
# ---------------------------------------------------------------------------
_METRIC_UNITS = r"并发|秒|分钟|小时|天|周|个月|月|年|%|万元|元|人|名|台|次|份|GB|TB|张|倍|字"

# Narrative document types: they must preserve the *numeric* constraints of
# confirmed P0 requirements (not every requirement's quote — that is the
# inventory document's job). Single source of truth, also consumed by the
# deterministic appendix in `documents._inject_requirement_details`.
NARRATIVE_DOC_TYPES = (
    "solution_proposal",
    "technical_proposal",
    "executive_summary",
    "poc_proposal",
    "implementation_plan",
)
_OP_WORDS = {
    "≤": "le", "<=": "le", "<": "le", "不超过": "le", "不大于": "le",
    "不多于": "le", "不高于": "le", "不得高于": "le", "至多": "le", "以内": "le",
    "以下": "le", "小于": "le", "低于": "le",
    "≥": "ge", ">=": "ge", ">": "ge", "不低于": "ge", "不少于": "ge",
    "不得低于": "ge", "至少": "ge", "以上": "ge", "大于": "ge", "高于": "ge",
    "=": "eq", "==": "eq", "等于": "eq",
}
_OP_LABEL = {"le": "≤", "ge": "≥", "eq": "="}
# verbs/qualifiers that separate a metric value from its real name
_FILLER_WORDS = (
    "持续", "保持", "达到", "满足", "要求", "需要", "保证", "确保", "提供",
    "实现", "支持", "完成", "进行", "保留", "为", "以", "在", "由", "至",
)

_PERIOD_RE = re.compile(
    r"(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>周|天|个月|月|年|小时)"
)
_ORDINAL_RE = re.compile(r"第\s*(\d+(?:\.\d+)?)\s*(?:周|天)")

_TRACE_CATS = {
    "性能": ("延迟", "并发", "秒", "吞吐", "响应", "性能", "分钟", "耗时", "P95", "QPS"),
    "身份认证": ("ADFS", "SSO", "单点登录", "登录", "认证", "身份"),
    "数据安全": ("越权", "泄露", "隔离", "权限", "安全", "脱敏", "加密", "TLS", "审计"),
    "准确性": ("准确率", "召回", "正确", "精确"),
}

_GAP_MARKERS = (
    "无法覆盖", "不能覆盖", "不足以覆盖", "尚未覆盖", "没有覆盖", "未覆盖",
    "缺少", "缺失", "未包含", "未含", "无延迟", "无并发", "无对应",
    "需补充", "需要补充", "需增加", "需新增", "待补充", "须补充", "不满足",
)

_NORM_PUNCT = re.compile(r"[\s\[\]：:——、;；,，。.()（）“”\"'《》「」\-]+")

_FRAG_STOP = (
    "人工确认", "人工定稿", "已确认", "客户已确认", "不得", "需另行", "另行",
    "采用", "使用", "以及", "并且", "且", "并", "与", "和", "加", "及", "需", "每",
)


def _extract_metrics(text: str) -> list[dict]:
    """Parse 'name ≤ 2.5 秒'-style metrics out of free text. Each entry is
    {name, op, value, unit}; name is None for bare numbers like '80并发'."""
    text = text or ""
    out: list[dict] = []
    for m in re.finditer(
        rf"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>{_METRIC_UNITS})", text
    ):
        value = float(m.group("value"))
        unit = m.group("unit")
        seg = max(
            text.rfind(ch, 0, m.start()) for ch in ("，", "。", "；", "、", "\n", "（", "）", "|")
        )
        ctx = re.sub(r"\s+", "", text[seg + 1:m.start()]) if seg >= 0 else re.sub(r"\s+", "", text[:m.start()])
        op = None
        for tok in sorted(_OP_WORDS, key=len, reverse=True):
            if ctx.endswith(tok):
                op = _OP_WORDS[tok]
                ctx = ctx[:-len(tok)]
                break
        changed = True
        while changed:
            changed = False
            for fw in sorted(_FILLER_WORDS, key=len, reverse=True):
                if ctx.endswith(fw):
                    ctx = ctx[:-len(fw)]
                    changed = True
        name = ctx if ctx and not re.match(r"^\d", ctx) else None
        out.append({"name": name, "op": op, "value": value, "unit": unit})
    return out


def _parse_target(target: str) -> dict | None:
    """Parse a test-case target like '≥85%' / '0' / '≤2.5秒' into
    {op, value, unit} (op/unit may be None)."""
    m = re.match(
        rf"^\s*(?P<op>{'|'.join(sorted(_OP_WORDS, key=len, reverse=True))})?"
        rf"\s*(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>{_METRIC_UNITS})?\s*$",
        target or "",
    )
    if not m:
        return None
    return {
        "op": _OP_WORDS[m.group("op")] if m.group("op") else None,
        "value": float(m.group("value")),
        "unit": m.group("unit"),
    }


def _classify_metric(met: dict, found: dict) -> str:
    """Tri-state judgement for a doc-side metric candidate against a source
    metric (F01): 'match' (same unit, same value, compatible direction),
    'conflict' (same unit but different value / incompatible direction), or
    'unrelated' (different unit — cannot confirm or deny the target).

    'unrelated' must never be treated as a match: e.g. a query count '200次'
    must not verify a percentage target '≥85%'."""
    if found["unit"] != met["unit"]:
        return "unrelated"
    if found["value"] != met["value"]:
        return "conflict"
    if met["op"] is None or found["op"] is None:
        return "match"
    if found["op"] == met["op"]:
        return "match"
    if met["op"] == "eq" and found["op"] in ("le", "ge"):
        return "match"
    return "conflict"


def _check_test_case_target(compact, tc, missing: list[dict[str, str]], has) -> None:
    """R01: a test-case target must survive with its metric name, direction
    and value; a zero target must not be contradicted by an allowance clause
    ('允许越权泄露5次')."""
    if not tc.target:
        return
    tm = _parse_target(tc.target)
    name = (getattr(tc, "metric", None) or "").strip()
    if tm is None:
        if tc.target and not has(tc.target):
            missing.append({"fact": f"{tc.code} 目标值「{tc.target}」缺失", "target": "poc"})
        return
    if tm["value"] == 0:
        allow = re.search(
            r"(?:允许|可以|放行|容忍)[^。；\n]{0,12}?[1-9]\d*\s*次", compact
        )
        if allow:
            missing.append(
                {"fact": f"{tc.code} 目标为 0，正文出现允许泄露「{allow.group(0)[:18]}」", "target": "poc"}
            )
    if not name:
        if tc.target and not has(tc.target):
            missing.append({"fact": f"{tc.code} 目标值「{tc.target}」缺失", "target": "poc"})
        return
    # compact strips ALL whitespace; a metric name with internal whitespace
    # ("P95 响应时间") could never match verbatim and was flagged '缺失' in
    # every round (deterministic false positive on enterprise TC-003) — normalize
    # the same way before searching.
    name_c = re.sub(r"\s+", "", name)
    pos = compact.find(name_c)
    if pos < 0:
        missing.append({"fact": f"{tc.code} 指标「{name}」缺失", "target": "poc"})
        return
    win = compact[max(0, pos - 30):pos + 80]
    met = {"name": name, "op": tm["op"], "value": tm["value"], "unit": tm["unit"]}
    # F01: a unit-less zero target ('0') — the bare '0' is invisible to
    # _extract_metrics, so anchor on the metric name itself: '=0'/'为0' is a
    # match, any nonzero value for the same metric is a contradiction.
    if tm["value"] == 0 and tm["unit"] is None:
        nums = re.findall(
            rf"{re.escape(name_c)}\s*(?:[=＝:：为是])?\s*(\d+(?:\.\d+)?)(?:\s*次)?", win
        )
        if nums:
            vals = [float(n) for n in nums]
            if any(v != 0 for v in vals):
                bad = next(n for n in nums if float(n) != 0)
                missing.append(
                    {"fact": f"{tc.code} 指标「{name}」方向/数值冲突：{bad}（目标 0）", "target": "poc"}
                )
            return
    found = _extract_metrics(win)
    if not found:
        missing.append(
            {"fact": f"{tc.code} 指标「{name}」未含数值（{tm['value']:g}{tm['unit'] or ''}）", "target": "poc"}
        )
        return
    if any(_classify_metric(met, f) == "match" for f in found):
        return
    c = next((f for f in found if _classify_metric(met, f) == "conflict"), None)
    if c:
        missing.append(
            {"fact": f"{tc.code} 指标「{name}」方向/数值冲突：{c['value']:g}{c['unit']}"
             f"（目标 {_OP_LABEL.get(tm['op'], '')}{tm['value']:g}{tm['unit'] or ''}）", "target": "poc"}
        )
    else:
        missing.append(
            {"fact": f"{tc.code} 指标「{name}」未含与目标一致的数值（{tm['value']:g}{tm['unit'] or ''}）", "target": "poc"}
        )


def _source_periods(*sources) -> tuple[set[str], set[float]]:
    """Collect periods ('3周') and ordinal anchors ('第6周' → 6) from source
    fields so unsourced periods in generated text can be flagged (R03)."""
    periods: set[str] = set()
    ordinals: set[float] = set()
    for s in sources:
        for p in _PERIOD_RE.finditer(s or ""):
            # F02: group('unit') is the named unit; group(1) is the same
            # capture as group('num') and would silently drop the unit.
            periods.add(f"{p.group('num')}{p.group('unit')}")
        for o in _ORDINAL_RE.finditer(s or ""):
            ordinals.add(float(o.group(1)))
    return periods, ordinals


def _trace_cats(text: str | None) -> set[str]:
    t = text or ""
    return {k for k, words in _TRACE_CATS.items() if any(w in t for w in words)}


def _check_traceability(compact, content, requirements, test_cases, missing) -> None:
    """R03: a traceability matrix must not claim coverage the mapped test
    cases cannot prove (e.g. accuracy cases mapped to a latency requirement).
    Only positive mapping claims are judged; text that itself acknowledges the
    gap (F03) is left alone."""
    req_by_code = {r.code: r for r in requirements}
    tc_by_code = {tc.code: tc for tc in (test_cases or [])}
    for line in (content or "").splitlines():
        if "RQ-" not in line or "TC-" not in line:
            continue
        for seg in re.split(r"[。；;]", line):
            rq = re.search(r"RQ-(\d+)", seg)
            if not rq:
                continue
            if any(m in seg for m in _GAP_MARKERS):
                continue
            req = req_by_code.get(f"RQ-{rq.group(1)}")
            if not req or getattr(req, "status", None) == "rejected":
                continue
            src_cats = _trace_cats(req.description) | _trace_cats(req.title)
            if not src_cats:
                continue
            tc_codes = re.findall(r"TC-\d{3}", seg)
            if not tc_codes:
                continue
            mapped_cats: set[str] = set()
            for code in dict.fromkeys(tc_codes):
                tc = tc_by_code.get(code)
                if not tc:
                    continue
                mapped_cats |= (
                    _trace_cats(getattr(tc, "metric", None))
                    | _trace_cats(getattr(tc, "scenario", None))
                    | _trace_cats(getattr(tc, "description", None))
                )
            if mapped_cats and src_cats.isdisjoint(mapped_cats):
                missing.append(
                    {"fact": f"「{req.code}」关联的测试用例无法覆盖其指标类别"
                     f"（{'、'.join(sorted(src_cats))}），需补充对应测试", "target": "requirements"}
                )


def _check_unsourced_periods(compact, missing: list[dict[str, str]], periods, ordinals) -> None:
    for m in re.finditer(
        r"(?:第)?\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>周|天|个月|月|年|小时)", compact
    ):
        num, unit = m.group("num"), m.group("unit")
        p = f"{num}{unit}"
        if unit in ("周", "天") and m.group(0).strip().startswith("第"):
            n = float(num)
            if ordinals and n <= max(ordinals):
                continue
        if p in periods:
            continue
        missing.append(
            {"fact": f"无来源期限「{p}」（来源未出现，须标注为建议/待确认）", "target": "requirements"}
        )


def _value_unit_present(compact: str, met: dict) -> bool:
    """True when the document carries the same value+unit for this metric.

    `_extract_metrics` derives `name` by slicing the source sentence before the
    number, so it is often a sentence fragment ("知识库需覆盖约" out of
    "知识库需覆盖约1000份资料") rather than a real metric label. Documents
    paraphrase such sentences all the time ("项目资料约1000份"), and demanding
    the fragment verbatim made every paraphrase a false 'needs_review' — measured
    on large enterprise projects, all six documents were flagged for
    "指标「知识库需覆盖约」缺失" while carrying "约1000份".

    When the value+unit is present the metric is treated as covered, unless the
    neighbouring text states the opposite direction (源 '≤2.5秒' vs 文档 '≥2.5秒'),
    which stays a genuine finding.
    """
    cand = f"{met['value']:g}{met['unit']}"
    idx = compact.find(cand)
    if idx < 0:
        return False
    if not met["op"]:
        return True
    win = compact[max(0, idx - 12): idx + len(cand) + 4]
    found = _extract_metrics(win)
    return not any(_classify_metric(met, f) == "conflict" for f in found)


def _check_requirement_metrics(compact, r, missing: list[dict[str, str]]) -> None:
    """R01: bind metric name + direction + value + unit instead of substring
    presence, so 'P95 ≥2.5秒' or '允许泄露5次' cannot verify as correct."""
    tag = f"{r.code} "
    for met in _extract_metrics(r.description):
        if not met["name"]:
            for cand in (f"{met['value']:g}{met['unit']}", f"{int(met['value'])}{met['unit']}"):
                if cand in compact:
                    break
            else:
                missing.append({"fact": f"{tag}数值「{met['value']:g}{met['unit']}」缺失", "target": "requirements"})
            continue
        name = met["name"]
        pos = compact.find(name)
        if pos < 0:
            if _value_unit_present(compact, met):
                continue
            missing.append({"fact": f"{tag}指标「{name}」缺失", "target": "requirements"})
            continue
        win = compact[max(0, pos - 30):pos + 80]
        found = _extract_metrics(win)
        if not found:
            missing.append(
                {"fact": f"{tag}指标「{name}」未含数值（{met['value']:g}{met['unit']}）", "target": "requirements"}
            )
            continue
        conflicts = [f for f in found if _classify_metric(met, f) == "conflict"]
        matches = [f for f in found if _classify_metric(met, f) == "match"]
        if matches:
            continue
        if conflicts:
            c = conflicts[0]
            missing.append(
                {"fact": f"{tag}指标「{name}」方向/数值冲突：{c['value']:g}{c['unit']}"
                 f"（源要求 {_OP_LABEL.get(met['op'], '')}{met['value']:g}{met['unit']}）", "target": "requirements"}
            )
        else:
            missing.append(
                {"fact": f"{tag}指标「{name}」未含与源一致的数值（{met['value']:g}{met['unit']}）", "target": "requirements"}
            )


def _norm(s: str) -> str:
    # drop markdown emphasis/heading/code/table markers before punctuation
    return _NORM_PUNCT.sub("", re.sub(r"[*_`#>|]+", "", s or ""))


def _fuzzy_in(compact: str, text: str, width: int = 12) -> bool:
    """Lenient containment used for free-text titles/fragments: split on
    separators, normalize punctuation, strip labels like F-009 / [风险] /
    人工确认, and check short distinctive spans. Stable IDs and numeric
    values are still matched exactly via has(); this only reduces false
    'needs_review' when the model paraphrases a title."""
    raw = text or ""
    cands: set[str] = set()
    for part in re.split(r"[：:——\-]+", raw):
        t = _norm(part)
        if not t:
            continue
        t = re.sub(r"^(?:F\s*\d+|\[?风险\]?|风险|人工确认|人工定稿|编号)\s*", "", t)
        if not t:
            continue
        cands.add(t[:width])
        cands.add(t[:8])
    tn = _norm(raw)
    if tn and len(tn) <= width:
        cands.add(tn)
    return any(c in compact for c in cands if c)


def _fragment_hits(compact: str, text: str, ratio: float = 0.7) -> bool:
    """Paraphrase-tolerant containment for human-confirmed decision
    fragments: strip Markdown emphasis, drop connector/particle words, split
    on sentence separators / hyphens / Latin-CJK boundaries into distinctive
    terms, and require most of them to appear. Each term may also match via a
    short head/tail window so word insertions (不允许**模型**自动执行写操作)
    and light reordering (尚未批准全员上线 ≈ 不承诺全员上线) do not create
    false 'needs_review'; very short fragments use a lower bar. Stable IDs
    and numbers are still matched exactly via has()."""
    t = re.sub(r"[*_`#>|]+", "", text or "")
    for s in _FRAG_STOP:
        t = t.replace(s, "|")
    terms = [
        p for p in re.split(
            r"[|，。；、：:——()（）\s\-]+|(?<=[A-Za-z])(?=[\u4e00-\u9fff])", t
        )
        if len(p) >= 2
    ]
    if not terms:
        return True

    def hit(term: str) -> bool:
        if term in compact:
            return True
        if len(term) >= 6 and term[:6] in compact:
            return True
        if len(term) >= 5 and term[-5:] in compact:
            return True
        return len(term) >= 4 and term[-4:] in compact

    hits = sum(1 for x in terms if hit(x))
    import math

    need = max(1, math.ceil(len(terms) * (ratio if len(terms) > 3 else 0.5)))
    return hits >= need


def _quality_check_detailed(
    doc_type: str,
    content: str,
    requirements,
    review,
    poc,
    test_cases,
    delivery,
    blueprint,
    risks,
    project=None,
    tender=None,
    basis=None,
    clarifications=None,
    state=None,
) -> tuple[bool, list[str], list]:
    """Minimal deterministic fact coverage, calibrated per document type:

    - requirement_analysis (the requirement inventory) must carry every
      non-rejected code, plus source quotes and numeric-with-unit values of
      confirmed requirements;
    - narrative documents must preserve confirmed P0 numeric constraints,
      unresolved blocking conditions, human-confirmed blueprint decisions,
      and (where applicable) stable test/WBS/milestone identifiers;
    - stable IDs and numbers are matched exactly; free-text titles are
      matched leniently so paraphrases do not create false 'needs_review'.

    B2-04 (RC4 Exit P1-04): when a project's customer material carries ★ / ▲
    marked clauses, the three tender documents must carry the full
    marker↔clause↔Requirement↔proof matrix; a missing row, a missing mapped
    code, an unmapped marked clause, or a missing proof mapping makes the
    document `needs_review` (document-integrity quality control — this never
    escalates to a Review Gate blocker).
    """
    missing: list[dict] = []
    if state is not None:
        from app.services.document_state import check_document_state_consistency

        conflicts, omissions = check_document_state_consistency(
            doc_type, content, state, clarifications or [], risks or []
        )
        missing.extend({"fact": f"structured_fact_contradiction: {item}", "target": "state"}
                       for item in conflicts)
        missing.extend({"fact": item, "target": "state"} for item in omissions)
    compact = re.sub(r"\s+", "", re.sub(r"[*_`#>|]+", "", content or ""))

    def has(text: str) -> bool:
        return bool(text) and re.sub(r"\s+", "", text) in compact

    is_inventory = doc_type == "requirement_analysis"
    narrative = doc_type in NARRATIVE_DOC_TYPES
    for r in requirements:
        if r.status == "rejected":
            continue
        if is_inventory and not has(r.code):
            missing.append({"fact": f"{r.code} 编号缺失", "target": "requirements"})
        if r.status != "confirmed":
            continue
        if is_inventory and r.source_quote and not has(r.source_quote):
            missing.append({"fact": f"{r.code} 来源引用缺失", "target": "requirements"})
        if r.description and (is_inventory or (narrative and r.priority == "P0")):
            _check_requirement_metrics(compact, r, missing)

    if review:
        blocking = [
            f for f in (review.findings or [])
            if f.get("severity") in ("high", "critical") and f.get("status") != "acknowledged"
        ]
        for f in blocking:
            title = (f.get("title") or "").strip()
            if title and not _fuzzy_in(compact, title):
                missing.append({"fact": f"阻塞条件「{_norm(title)[:22]}」缺失", "target": "review"})

    if doc_type == "poc_proposal":
        def tc_covered(code: str) -> bool:
            if not code:
                return True
            if has(code):
                return True
            m = re.match(r"^TC-(\d{3})$", code)
            if not m:
                return False
            n = int(m.group(1))
            return any(
                a <= n <= b
                for a, b in (
                    (int(x.group(1)), int(x.group(2)))
                    for x in re.finditer(
                        r"TC-(\d{3})\s*[~～\-至]\s*TC-(\d{3})", compact
                    )
                )
            )

        for tc in test_cases or []:
            if not tc_covered(tc.code):
                missing.append({"fact": f"{tc.code} 缺失", "target": "poc"})
            _check_test_case_target(compact, tc, missing, has)

    if doc_type == "poc_proposal" and poc:
        for d in poc.data or []:
            s = str(d)
            if s and len(s) >= 6 and not _fragment_hits(compact, s):
                missing.append({"fact": f"PoC 数据使用限制「{_norm(s)[:22]}…」缺失", "target": "poc"})

    if doc_type == "implementation_plan" and delivery:
        for m in delivery.milestones or []:
            if isinstance(m, dict) and m.get("name") and not has(m["name"]):
                code_m = re.match(r"^([A-Za-z]+-\d+)", m["name"])
                if not (code_m and has(code_m.group(1))):
                    missing.append({"fact": f"里程碑「{m['name']}」缺失", "target": "delivery"})
        for w in delivery.wbs or []:
            if isinstance(w, dict) and w.get("code") and not has(w["code"]):
                missing.append({"fact": f"{w['code']} 缺失", "target": "delivery"})
        for p in delivery.phases or []:
            if isinstance(p, dict) and p.get("duration") and not has(p["duration"]):
                missing.append({"fact": f"阶段工期「{p['duration']}」缺失", "target": "delivery"})

    if doc_type == "risk_register":
        for r in risks:
            if r.status == "open" and r.severity in ("critical", "high"):
                t = (r.title or "").strip()
                if t and not _fuzzy_in(compact, t):
                    missing.append({"fact": f"风险「{_norm(t)[:22]}」缺失", "target": "risks"})
        # R03: invented periods (e.g. '3周') must not appear without a source
        src_texts: list[str] = []
        for r in requirements:
            src_texts.append(r.description or "")
            src_texts.append(r.source_quote or "")
        for r in risks:
            src_texts.append((r.title or "") + " " + (getattr(r, "description", None) or ""))
        if blueprint:
            src_texts += [
                blueprint.security_approach or "",
                blueprint.deployment_approach or "",
                blueprint.ai_approach or "",
                blueprint.solution_overview or "",
                "; ".join(str(x) for x in (blueprint.open_decisions or [])),
            ]
        if delivery:
            src_texts += [
                json.dumps(delivery.phases or [], ensure_ascii=False, default=str),
                json.dumps(delivery.milestones or [], ensure_ascii=False, default=str),
                json.dumps(delivery.wbs or [], ensure_ascii=False, default=str),
            ]
        if poc:
            src_texts += [
                poc.objective or "",
                "; ".join(str(x) for x in (poc.scope or [])),
                "; ".join(str(x) for x in (poc.data or [])),
            ]
        src_texts.append(getattr(project, "background", None) or "")
        periods, ordinals = _source_periods(*src_texts)
        _check_unsourced_periods(compact, missing, periods, ordinals)

    if doc_type == "requirement_analysis":
        _check_traceability(compact, content, requirements, test_cases, missing)

    if doc_type in ("solution_proposal", "technical_proposal") and blueprint:
        for text in (
            blueprint.security_approach,
            blueprint.deployment_approach,
            blueprint.ai_approach,
            (blueprint.solution_overview or "").split("[requirement-dispositions/v1]")[0].strip(),
        ):
            if text and len(text) >= 8 and not _fragment_hits(compact, text):
                missing.append({"fact": f"人工定稿片段「{_norm(text)[:18]}…」缺失", "target": "solution"})
        for d in blueprint.open_decisions:
            s = str(d)
            if s and not _fuzzy_in(compact, s, width=8):
                missing.append({"fact": f"未决决策「{_norm(s)[:24]}…」缺失", "target": "solution"})

    # B2-04: deterministic tender-response completeness (no-op for ordinary
    # projects without ★ / ▲ clauses and for non-tender doc types).
    if tender is not None:
        missing.extend(check_tender_response(doc_type, content, tender))

    # B2-05 (P1-05/06/07): deterministic delivery-basis completeness — a
    # customer schedule period, migration/switch constraint or environment
    # coverage fact that the final document fails to carry is needs_review
    # (document quality, never a Review Gate blocker). No-op when the project
    # has no such facts.
    from app.services.delivery_basis import check_delivery_basis

    missing.extend(check_delivery_basis(doc_type, content, basis))

    from app.services.document_semantics import critical_document_issues
    missing.extend(critical_document_issues(doc_type, content, requirements))

    facts = [m["fact"] for m in missing]
    targets = [m.get("target") for m in missing]
    return (not missing), facts, targets


def _quality_check(*args, **kwargs) -> tuple[bool, list[str]]:
    """Legacy two-tuple wrapper kept for existing tests / callers."""
    ok, facts, _targets = _quality_check_detailed(*args, **kwargs)
    return ok, facts


