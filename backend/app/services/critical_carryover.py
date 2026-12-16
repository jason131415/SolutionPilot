"""D-05: a critical requirement must be *carried over*, not merely linked.

Why UUID linkage is not enough
------------------------------
The ledger already proves that a requirement was received, processed and given a
legal destination. None of that says the solution actually *contains* it. Run 04
requirement #30 ("项目团队不少于 17 人，项目经理须具备 PMP 证书") is the
canonical failure: the requirement was linked, the generation reported success,
and the document still said the team size was 尚未明确 — a number the customer
had stated explicitly.

So for the critical set, carry-over is mandatory and is checked by fact, not by
association:

    linked by UUID           -> says the pipeline remembered the id
    fact reappears in output -> says the solution actually carries the content

Only the second counts. A requirement that lands somewhere but drops its
quantified facts is reported as NOT carried over, and because it is critical
that blocks FULL (see `solution_integrity_v2.ledger_proof`).

What is checked
---------------
Facts are extracted deterministically — no LLM — from the requirement text:

* quantities      "17 人", "3 套", "8 核"
* durations/SLA   "10 分钟", "30 分钟", "2 小时", "7x24"
* availability    "99.9%", "99.99%"
* certifications  "PMP", "CISP", "ITIL", "信息系统项目管理师"
* levels/standards "等保三级", "ISO 27001", "CMMI 3 级"

A fact counts as carried over only when its number appears in the landing text
**near a word from the requirement's domain theme**. Requiring the theme word
within a bounded window is what stops an unrelated "17" or "10 分钟" elsewhere in
a long document from silently satisfying the check — a plain substring search
would be trivially gameable and would recreate the very bug this module exists
to catch.

Known limits (stated, not hidden)
---------------------------------
* Numerals written differently downstream ("17" -> "十七") will not match. The
  check therefore errs towards reporting NOT carried over, which is the safe
  direction: it degrades to PARTIAL, never to a false FULL.
* This proves the fact is present, not that the surrounding claim is correct.
  "团队 17 人" appearing under a different requirement is still possible; that
  is a semantic-review (Gate-Q) concern and must not be substituted for this one.
"""
from __future__ import annotations

import re

from app.services.integration_scope import AFFIRMATIVE_INTEGRATION_EXECUTION, NEGATED_INTEGRATION_EXECUTION

# Window (chars) around a matched fact in which a theme word must also appear.
_THEME_WINDOW = 150

_QUANTITY_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:亿\s*条|人|名|位|个|台|套|节点|核|路|次|年|月|天|工作日|小时|分钟|秒|%)"
)
_DURATION_RE = re.compile(r"\d+\s*(?:分钟|小时|天|工作日|秒)")
_AVAILABILITY_RE = re.compile(r"\d{2}(?:\.\d+)?\s*%|7\s*[x×*]\s*24|7\s*[x×*]\s*12|5\s*[x×*]\s*8")
_CERTIFICATION_RE = re.compile(
    r"PMP|信息系统项目管理师|系统集成项目管理工程师|CISP|CISSP|ITIL|"
    r"高级项目经理|注册信息安全工程师|系统架构师|网络工程师",
    re.IGNORECASE,
)
_LEVEL_RE = re.compile(
    r"等保\s?[一二三四1-4]\s?级|[一二三四]\s?级\s?等保|ISO\s?\d{4,5}|CMMI\s?[1-5]\s?级?",
    re.IGNORECASE,
)

_FACT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("quantity", _QUANTITY_RE),
    ("duration", _DURATION_RE),
    ("availability", _AVAILABILITY_RE),
    ("certification", _CERTIFICATION_RE),
    ("level", _LEVEL_RE),
)

# Theme words per domain. A fact must appear near one of these to count as
# carried over for that requirement.
_THEME_WORDS: dict[str, tuple[str, ...]] = {
    "SECURITY": ("等保", "加密", "安全", "审计", "漏洞", "脱敏", "权限", "防护"),
    "SLA_OPS": ("响应", "到场", "故障", "恢复", "SLA", "可用", "运维", "巡检", "值守"),
    "ORG_DELIVERY": ("团队", "人员", "项目经理", "驻场", "资质", "组织", "角色", "岗位"),
    "INTEGRATION": ("对接", "集成", "接口", "单点", "SSO", "认证", "网关", "平台"),
    "DATA": ("迁移", "备份", "数据", "同步", "清洗", "归档", "容灾"),
    "INFRASTRUCTURE": ("算力", "集群", "服务器", "部署", "容器", "网络", "存储", "资源"),
    "AI": ("模型", "推理", "知识库", "大模型", "训练", "向量", "检索", "算法"),
    "COMPLIANCE": ("信创", "国产化", "合规", "认证", "标准", "规范", "要求"),
}

# Union of every domain's vocabulary, used only as a fallback when a
# requirement's own domain yields nothing (see `theme_terms_for`).
_ALL_THEMES: tuple[str, ...] = tuple(
    dict.fromkeys(word for words in _THEME_WORDS.values() for word in words)
)


def _needle_pattern(token: str) -> str:
    """Regex source for `token`, tolerant of spacing between number and unit.

    "17 人" must still match when the solution writes "17人".
    """
    match = re.match(r"^(\d+(?:\.\d+)?)\s*(\S.*)$", token)
    if match:
        return re.escape(match.group(1)) + r"\s*" + re.escape(match.group(2))
    return re.escape(token)


def _requirement_text(requirement) -> str:
    return "\n".join(
        part for part in (
            getattr(requirement, "title", "") or "",
            getattr(requirement, "description", "") or "",
            getattr(requirement, "source_quote", "") or "",
        ) if part
    )


def theme_terms_for(requirement, domain: str | None) -> list[dict]:
    """Fallback vocabulary facts for requirements with no number to check.

    "与统一身份认证平台 SSO 对接" states no quantity, so quantity matching
    would leave it unevaluated — and unevaluated must not be able to masquerade
    as carried-over. For such requirements the domain vocabulary the
    requirement itself uses ("对接", "单点", "认证") becomes the check: it is
    weaker than a number, but it still fails when the solution talks about
    something else entirely.
    """
    themes = _THEME_WORDS.get(domain or "", ())
    text = _requirement_text(requirement)
    if not text.strip():
        return []
    hits = [theme for theme in themes if theme.lower() in text.lower()]
    if not hits:
        # A mis-classified requirement would otherwise end up with no
        # vocabulary at all and be reported as "not checkable" — which reads
        # like a pass. Fall back to any domain vocabulary the requirement
        # itself actually uses.
        hits = [theme for theme in _ALL_THEMES if theme.lower() in text.lower()]
    return [
        {"kind": "term", "token": theme, "pattern": re.escape(theme)}
        for theme in hits
    ]


def extract_critical_facts(requirement) -> list[dict]:
    """Deterministic fact list for one requirement. Empty when nothing checkable."""
    text = _requirement_text(requirement)
    if not text.strip():
        return []

    facts: list[dict] = []
    seen: set[str] = set()
    for kind, pattern in _FACT_PATTERNS:
        for match in pattern.finditer(text):
            token = match.group(0).strip()
            key = re.sub(r"\s+", "", token).lower()
            if not token or key in seen:
                continue
            seen.add(key)
            facts.append({
                "kind": kind,
                "token": token,
                "pattern": _needle_pattern(token),
            })
    return facts


def _theme_near(text: str, start: int, end: int, themes: tuple[str, ...]) -> bool:
    if not themes:
        # No theme vocabulary for this domain: fall back to the bare match
        # rather than failing every requirement of an unknown domain.
        return True
    low = max(0, start - _THEME_WINDOW)
    high = min(len(text), end + _THEME_WINDOW)
    window = text[low:high].lower()
    return any(theme.lower() in window for theme in themes)


def verify_carryover(requirement, landing_text: str, *, domain: str | None = None,
                     facts: list[dict] | None = None) -> tuple[bool | None, list[dict]]:
    """Did the requirement's facts survive into the solution text?

    Returns ``(carryover_ok, missing_facts)``:

    * ``(None, [])``  — nothing checkable in this requirement; not a pass, just
      not applicable, and callers must not read NULL as "fine".
    * ``(True, [])``  — every extracted fact reappeared near its theme.
    * ``(False, [...])`` — at least one fact was dropped.

    A requirement with no quantity/certification/level fact falls back to its
    domain vocabulary (see `theme_terms_for`) so that "not checkable" cannot
    quietly become "carried over".
    """
    # The platform in this contract is the delivery subject, not an external
    # integration object. Check its concrete obligations instead of requiring
    # every incidental domain word (notably 平台) to recur verbatim. Explicit
    # fact lists still keep their caller-defined meaning.
    if facts is None:
        staff = _staff_contract(requirement, landing_text)
        if staff is not None:
            return staff
        contract = _qualitative_contract(requirement, landing_text)
        if contract is not None:
            # The profile replaces only the vocabulary fallback. Quantities,
            # certifications and other explicit facts retain the original gate.
            explicit = extract_critical_facts(requirement)
            if explicit:
                _, extra = verify_carryover(requirement, landing_text, domain=domain, facts=explicit)
                return contract[0] and not extra, contract[1] + extra
            return contract
    extracted = facts if facts is not None else extract_critical_facts(requirement)
    if not extracted:
        extracted = theme_terms_for(requirement, domain)
    if not extracted:
        return None, []

    haystack = landing_text or ""
    themes = _THEME_WORDS.get(domain or "", ())
    missing: list[dict] = []
    for fact in extracted:
        match = re.search(fact.get("pattern") or re.escape(fact["token"]), haystack)
        if match is None or not _theme_near(haystack, match.start(), match.end(), themes):
            missing.append(fact)
    if missing:
        return False, missing
    return True, []


def _staff_contract(requirement, landing_text: str) -> tuple[bool, list[dict]] | None:
    """Staffing roles are independent of the keyword-based domain classifier."""
    source = re.sub(r"\s+", "", _staff_source_text(requirement))
    team = re.search(r"项目团队[^。；，]{0,16}?(\d+)人", source)
    onsite = re.search(r"驻场实施人员[^。；，]{0,12}?(\d+)人", source)
    if not (team and onsite):
        return None
    lines = [line for line in (landing_text or "").splitlines()
             if not re.search(r"^\s*>|来源[：:]|来源引用[：:]|原文[：:]|客户原文", line)]
    output = re.sub(r"[‘“\"'].+?[’”\"']", "", "\n".join(lines))
    clauses = [re.sub(r"\s+", "", c) for c in re.split(r"[。；;\n，,]", output)]
    missing = []
    for label, subject, patterns, expected in (
        ("项目团队人数", r"(?:专职)?项目团队|专职团队|团队(?:总人数|规模)",
         (r"(?:项目团队|团队(?:总人数|规模))[^\d驻场]{0,12}(\d+)人",
          r"(?<!\d)(\d+)人(?:的)?(?:专职)?项目团队",
          r"(?:配置|组建)(?:不少于|至少|不低于)?(?<!\d)(\d+)人(?:的)?专职团队"), team[1]),
        ("驻场实施人数", r"驻场(?:实施)?(?:人员)?",
         (r"驻场(?:实施)?(?:人员)?[^\d]{0,12}(\d+)人",
          r"(?<!\d)(\d+)人驻场(?:实施)?"), onsite[1]),
    ):
        observed = []
        for clause in clauses:
            if not re.search(subject, clause):
                continue
            values = [v for pattern in patterns for v in re.findall(pattern, clause)]
            if re.search(r"不配置|不安排|无需|待确认|示例|假设|第三方|客户(?:的)?(?:专职)?团队|不承诺", clause):
                observed.append("INVALID")
            else:
                observed.extend(values)
        if expected not in observed or any(v != expected for v in observed):
            missing.append({"kind": "staffing", "token": label + "=" + expected})
    for role in _CERTIFICATION_RE.findall(source):
        if role not in re.sub(r"\s+", "", output):
            missing.append({"kind": "staffing", "token": role})
    # The personnel profile must not discard additional explicit obligations.
    extra = [f for f in extract_critical_facts(requirement)
             if not (f["kind"] == "quantity" and f["token"].endswith("人"))
             and f["kind"] != "certification"]
    if extra:
        _, extra_missing = verify_carryover(requirement, landing_text,
                                            domain="ORG_DELIVERY", facts=extra)
        missing.extend(extra_missing)
    return not missing, missing


def _staff_source_text(requirement) -> str:
    return "\n".join(str(getattr(requirement, f, None) or "")
                     for f in ("title", "description", "source_quote"))


def _contract_clauses(text: str, *, integration: bool = False) -> list[str]:
    """Only adopted output; scope predicates to clauses, never the word 平台.

    Source quotations, examples and other systems cannot establish delivery.
    Keep negative clauses: a later contradiction must veto an earlier promise.
    """
    lines = [line for line in text.splitlines()
             if not re.search(r"^\s*>|来源(?:引用)?[：:]|原文(?:摘录)?[：:]|客户原文", line)]
    output = re.sub(r"[‘“\"'].+?[’”\"']", "", "\n".join(lines))
    boundary = (r"[。；;\n]|[，,](?=(?:与)?(?:城市大脑|SSO|统一身份认证|数据交换))"
                if integration else r"[。；;\n，,]")
    return [re.sub(r"\s+", "", c) for c in re.split(
        boundary + r"|但是|但|并(?=不|拒绝|无需|不能)", output)
        if c.strip() and not re.search(r"第三方|旧系统|既有|现有|[仅只].*背景|示例|假设|仅供参考", c)]


def _obligation_result(clauses: list[str], obligations: list[tuple[str, str, str]]) -> tuple[bool, list[dict]]:
    """Each sourced subject/action needs positive evidence and no local veto."""
    missing = []
    for label, positive, conflict in obligations:
        if not any(re.search(positive, c) for c in clauses) or any(
            re.search(conflict, c) for c in clauses
        ):
            missing.append({"kind": "obligation", "token": label})
    return not missing, missing


def is_deployment_migration_contract(source: str) -> bool:
    source = re.sub(r"\s+", "", source)
    return all(s in source for s in ("部署形态", "资源规格", "采购人", "最终确认", "不新增机房建设",
                                    "不新增外购硬件", "迁移窗口", "停机安排", "协商确认"))


def _qualitative_contract(requirement, landing_text: str) -> tuple[bool, list[dict]] | None:
    """Recognize sourced obligations before the conservative vocabulary fallback.

    Profiles are selected by subjects/actions/boundaries, never requirement IDs.
    Unrecognized or conflicting source contracts do not acquire these meanings.
    Explicit quantified facts are additionally checked by verify_carryover.
    """
    xin = _xinchuang_contract(requirement, landing_text)
    if xin is not None:
        return xin
    source = re.sub(r"\s+", "", _staff_source_text(requirement))
    clauses = _contract_clauses(landing_text or "")
    if is_deployment_migration_contract(source):
        # This contract is to preserve undecided deployment and migration
        # choices, not to manufacture a confirmed environment or hardware buy.
        if re.search(r"无需确认|无需协商|已确认|不迁移|不属于本期", source):
            return False, [{"kind": "obligation", "token": "部署迁移来源冲突或不明"}]
        # A named party is not an adopted responsibility when it is explicitly
        # replaced/negated, and mentioning migration does not prove its delivery.
        veto = r"不承诺|不支持|不提供|不负责|不承担|不确认|不协商|未经|未获|非采购人|无需|不必|拒绝|取消|后续可选"
        obligations = [
            ("部署形态采购人确认", r"部署形态.*采购人.*确认|采购人.*确认.*部署形态",
             rf"{veto}.*部署形态|部署形态.*(?:{veto}|已确定|已确认|自行确定)"),
            ("资源规格采购人确认", r"资源规格.*采购人.*确认|采购人.*确认.*资源规格",
             rf"{veto}.*资源规格|资源规格.*(?:{veto}|已确定|已确认|自行确定)"),
            ("不新增机房建设报价边界", r"不新增机房建设",
             r"(?<!不)新增机房建设|取消不新增机房|不承诺不新增机房"),
            ("不新增外购硬件报价边界", r"不新增外购硬件",
             r"(?<!不)新增外购硬件|取消不新增外购硬件|不承诺不新增外购硬件"),
            ("历史数据迁移", r"历史数据.*迁移|迁移.*历史数据",
             rf"{veto}.*历史数据.*迁移|历史数据.*(?:不迁移|不在本期|不纳入)"),
            ("迁移窗口与停机采购人协商", r"迁移窗口.*停机安排.*采购人.*协商|采购人.*协商.*迁移窗口.*停机安排",
             rf"{veto}.*(?:迁移窗口|停机安排)|(?:迁移窗口|停机安排).*(?:{veto}|已确定|已确认|自行确定)"),
        ]
        volume = re.search(r"历史数据[（(]?约?(\d+(?:\.\d+)?)亿条", source)
        if volume:
            amount = re.escape(volume[1]) + r"亿条"
            obligations.append(("历史数据迁移规模=" + volume[1] + "亿条",
                                rf"{amount}历史数据.*迁移|历史数据.*{amount}.*迁移",
                                rf"历史数据.*(?<!\d)(?!{amount})\d+(?:\.\d+)?亿条"))
        return _obligation_result(clauses, obligations)
    # Mixed integration scope requires entity-specific evidence: one generic
    # occurrence of 接口/平台 cannot prove both included and excluded entities.
    if all(s in source for s in ("统一身份认证平台", "SSO", "数据交换平台", "城市大脑",
                                  "整体集成不在本期范围", "仅预留标准接口")):
        if any(re.search(r"SSO.*不在本期|数据交换平台对接不在本期|是否.*整体集成|城市大脑.*(?:整体集成纳入本期|纳入本期整体集成|本期实施整体集成)", c)
               for c in re.split(r"[。；;\n]", source)):
            return False, [{"kind": "obligation", "token": "集成来源冲突或不明"}]
        # Existing external systems are valid integration objects; unlike
        # delivered infrastructure, their existing ownership is intentional.
        integration_text = re.sub(r"[‘“\"']城市大脑[’”\"']", "城市大脑", landing_text or "")
        clauses = _contract_clauses(integration_text.replace("既有", "").replace("现有", ""), integration=True)
        negative = r"不对接|不集成|不实施|不纳入|不在本期|不承诺|无需|待确认是否|是否对接"
        return _obligation_result(clauses, [
            ("统一身份认证SSO对接", r"(?:统一身份认证|SSO).*(?:对接|统一登录)|对接.*(?:统一身份认证|SSO)",
             rf"(?:统一身份认证|SSO).*(?:{negative})|(?:{negative}).*(?:统一身份认证|SSO)"),
            ("数据交换平台对接", r"数据交换(?:平台|系统)?.*(?:对接|数据接入)|对接.*数据交换(?:平台|系统)?",
             rf"数据交换(?:平台|系统)?.*(?:{negative})|(?:{negative}).*数据交换(?:平台|系统)?"),
            ("城市大脑仅预留标准接口", r"城市大脑.*预留标准接口|预留标准接口.*城市大脑",
             r"城市大脑.*(?:不预留|取消.*接口)|不预留.*城市大脑"),
            ("城市大脑整体集成排除", rf"城市大脑.*(?:{NEGATED_INTEGRATION_EXECUTION}整体集成|整体集成不在本期|不纳入.*整体集成)|{NEGATED_INTEGRATION_EXECUTION}(?:与)?城市大脑.*整体集成",
             rf"城市大脑.*{AFFIRMATIVE_INTEGRATION_EXECUTION}整体集成|城市大脑.*(?:纳入本期整体集成|整体集成待确认)|{AFFIRMATIVE_INTEGRATION_EXECUTION}(?:与)?城市大脑.*整体集成"),
        ])
    return None


def _xinchuang_contract(requirement, landing_text: str) -> tuple[bool, list[dict]] | None:
    """Recognize only the sourced OS/DB/middleware + deployment-proof contract.

    This is not a synonym for every occurrence of 信创 or 平台. An excluded or
    background source cannot authorize delivery. Negative predicates are local
    to their clause; quoted source text never proves an output commitment.
    """
    trusted = "\n".join(str(getattr(requirement, field, None) or "")
                        for field in ("title", "description", "source_quote"))
    source = re.sub(r"\s+", "", trusted)
    subjects = ("国产操作系统", "国产数据库", "国产中间件")
    if not (all(s in source for s in subjects) and "信创" in source
            and "兼容" in source and "部署运行证明" in source
            and re.search(r"须|必须|应当|应满足", source)):
        return None
    source_clauses = re.split(r"[。；;\n]", trusted)
    if any(re.search(r"不在本期|不纳入本期|仅.*背景|不属于本期|不予适配", c)
           and re.search(r"信创|国产|部署运行证明", c) for c in source_clauses):
        return False, [{"kind": "obligation", "token": "来源未授权本期信创交付"}]
    clauses = _contract_clauses(landing_text or "")
    # Background ownership does not establish THIS project's implementation.
    clauses = [c for c in clauses if not re.search(r"第三方|旧系统|既有|现有|[仅只]对接|[仅只].*背景", c)]
    negative = re.compile(r"不兼容|不适配|不提供|无需|不必|不能|拒绝|不承诺|不纳入|不在本期|不属于|不予|不实施|不包含|不支持|仅供参考|示例|假设|可选|后续|未来")
    missing = []
    for subject in subjects:
        relevant = [c for c in clauses if subject in c]
        # Coordinated subjects share their predicate within this clause. A
        # negative about another system in another clause has no such scope.
        if (not any(re.search(r"兼容|适配|部署运行", c) and not negative.search(c)
                    and not re.search(r"待确认|另议|是否", c) for c in relevant)
                or any(negative.search(c) for c in relevant)):
            missing.append({"kind": "obligation", "token": subject + "兼容适配"})
    proof = [c for c in clauses if "部署运行证明" in c]
    if (not any(re.search(r"国产(?:化)?(?:环境|软硬件环境).{0,45}部署运行证明", c)
                and re.search(r"提供|产出|出具|输出|交付", c) and not negative.search(c)
                and not re.search(r"待确认|另议|是否", c) for c in proof)
            or any(negative.search(c) for c in proof)):
        missing.append({"kind": "obligation", "token": "国产化环境部署运行证明"})
    return not missing, missing


def component_contract_text(component) -> str:
    """Resolve an explicit entity/category relation inside ONE component only.

    This is a proof view, never persisted output or a source quotation. Do not
    infer aliases from UUIDs, other components, or blueprint narrative.
    """
    def value(key):
        return component.get(key) if isinstance(component, dict) else getattr(component, key, None)

    text = "\n".join(str(value(k) or "") for k in
                     ("name", "description", "responsibility", "purpose", "technology"))
    text += "\n" + "\n".join(value("capabilities") or [])
    # Explicit class membership makes the category-wide exclusion applicable
    # to the named member. Preserve every predicate, including contradictions.
    if re.search(r"[‘“\"']?城市大脑[’”\"']?等市级平台", text):
        text = text.replace("市级平台", "城市大脑等市级平台")
        text = re.sub(r"[‘“\"']城市大脑[’”\"']", "城市大脑", text)
    return text


def landing_text_for(requirement_id: str, *, component_ref: str | None,
                     components: list[dict], narrative: str = "") -> str:
    """The text this requirement actually landed in.

    Aggregate every UUID-linked component. A global, unattributed batch narrative
    cannot fill gaps in a component's obligations. Non-component destinations
    retain their narrative path.
    """
    parts: list[str] = []
    if component_ref:
        for component in components:
            links = [str(x) for x in component.get("related_requirement_ids") or []]
            if requirement_id not in links:
                continue
            parts.append(component_contract_text(component))
    if narrative and not parts:
        parts.append(narrative)
    return "\n".join(part for part in parts if part)
