"""Deterministic rule-based extraction engine (MVP substitute for the LLM agents).

The spec describes AI agents (Requirement Analyst, Clarification Agent). This MVP
implements a local, auditable rule engine that produces structured candidates for
human confirmation; the AgentRun hook (Sprint 10) can replace it with real model
calls without changing the output schema.
"""

import re
from types import SimpleNamespace

from app.services.priority_semantics import apply_priority_semantics
from app.services.text_similarity import normalize_text

# --- requirement heuristics -------------------------------------------------

REQ_VERB_KEYWORDS = [
    "需要", "要求", "希望", "支持", "必须", "集成", "连接", "对接",
    "实现", "提供", "评估", "覆盖", "包含", "建立", "建设", "接入",
    "具备", "确保", "满足", "允许",
]

CATEGORY_RULES = [
    ("non_functional",
     ["安全", "合规", "权限", "性能", "可用性", "审计", "不出域", "加密", "备份", "恢复", "SLA", "响应时间"]),
    ("constraint",
     ["预算", "时间", "周期", "上线", "部署", "私有化", "限制", "范围", "期限", "节点", "环境", "网络"]),
    ("business",
     ["员工", "效率", "降低成本", "降本", "覆盖", "目标用户", "业务目标", "营收", "客户数"]),
    ("functional",
     ["集成", "连接", "对接", "接入", "支持", "实现", "提供", "问答", "搜索", "推荐",
      "建立", "建设", "系统", "平台", "界面", "流程", "自动化"]),
]

PRIORITY_RULES = [
    ("P0", ["必须", "核心", "首要", "最高", "强制", "立即"]),
    ("P2", ["建议", "可以", "可选", "关注", "考虑", "希望有"]),
    ("P3", ["暂不", "以后", "未来"]),
]
# 需要/要求/希望/支持 → P1 (default)


def split_sentences(text: str) -> list[str]:
    """Split raw text into candidate requirement sentences."""
    text = re.sub(r"[\u3000 \t]+", " ", text)
    parts = re.split(r"[。；;\n]+", text)
    sentences = []
    for part in parts:
        # keep bullet markers but strip leading markers for matching
        for piece in re.split(r"(?=[•·\-*])", part):
            piece = piece.strip(" \t\r\n•·-*")
            if len(piece) >= 4:
                sentences.append(piece)
    return sentences


def classify_category(sentence: str) -> str:
    for category, keywords in CATEGORY_RULES:
        if any(k in sentence for k in keywords):
            return category
    return "functional"


def classify_priority(sentence: str, source_content: str | None = None) -> str:
    for priority, keywords in PRIORITY_RULES:
        if any(k in sentence for k in keywords):
            break
    else:
        priority = "P1"
    corrected = apply_priority_semantics(
        {"title": sentence, "description": sentence, "source_quote": sentence, "priority": priority},
        [SimpleNamespace(content=source_content or sentence)],
    )
    return corrected["priority"]


def is_requirement_candidate(sentence: str) -> bool:
    return any(k in sentence for k in REQ_VERB_KEYWORDS)


# --- RC4-B1 P0-Q3: requirement atomicity ------------------------------------
#
# A procurement sentence can carry **several independently trackable objects**:
# "采购 2 套管理中心、34 套交换节点" is two purchase lines with two quantities,
# and the second must not survive only inside some other requirement's
# source_quote. The rule engine used to emit one candidate whose title was the
# whole sentence, so the 34 nodes were invisible to every downstream artifact
# (coverage, delivery, acceptance).
#
# The split is deliberately conservative: it requires an explicit quantity +
# unit + object phrase, at least two of them, and **different** object nouns.
# Enumerations without quantities ("支持的 OS：麒麟、统信 UOS") are therefore
# never split — mechanically splitting on separators or sentence-count is
# explicitly rejected (P0-Q3 §8).
#
# The unit list and the object-length cap are both kept narrow on purpose: the
# regex is also what tells "this is a procurement line" from "this is a
# sentence that happens to contain a number". Widening either one misfires on
# scale prose — "支持约1000份多格式资料的接入与增量更新" is a *scale statement*,
# not a purchase of 1000 objects, and with 份/张/册/人/种/类 in the unit list
# (plus a 16-char object cap) it parsed as one, which in turn made two genuine
# rephrased duplicates look like distinct purchase objects.
# NOTE: this is a *capturing* group on purpose — both patterns below index it as
# their unit group (1/2/3), so ``(?:...)`` would shift ``m.group(3)`` off the end.
_QUANTITY_UNITS = r"(套|台|个|件|套件|节点|台套|路|间|块|组)"

# The same procurement fact is written either way round in real material:
#   quantity-first:  "2 套管理中心软件"
#   object-first:    "管理中心软件 2 套"
# Both must parse. In the RC4-B1 real-material run the RFP said
# "数据共享交换平台管理中心软件 2 套和数据共享交换平台交换节点软件 34 套";
# only the quantity-first form was recognised, so the object-first sibling
# carried no parsed object, `_distinct_purchase_objects` could not exempt it,
# and the digit-collapsing dedupe silently dropped the 34 exchange nodes.
_QUANTITY_FIRST = re.compile(
    r"(\d+(?:\.\d+)?)\s*" + _QUANTITY_UNITS + r"\s*"
    r"([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9]{1,7})"
)
_OBJECT_FIRST = re.compile(
    r"([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9]{1,9})\s*"
    r"(\d+(?:\.\d+)?)\s*" + _QUANTITY_UNITS
)

# The object-first pattern reads whatever noun sits *before* the quantity — and
# in "需要采购 2 套管理中心" that noun is the verb itself. Such a "line" is a
# parse artefact: it would surface as a phantom requirement titled
# "2 套需要采购". A line is dropped when its object is nothing but procurement
# verbs/auxiliaries (no residual noun).
_VERB_ONLY_OBJECT = re.compile(
    r"^(?:需要|拟|计划|准备|申请|完成|负责|进行)*"
    r"(?:采购|购置|购买|招标|建设|部署|配置|扩容|新增|引入|选用|实施)*"
    r"(?:的|了)?$"
)


def _is_verb_only_object(obj: str) -> bool:
    return bool(_VERB_ONLY_OBJECT.match(obj)) and obj.strip() != ""


def _procurement_lines(text: str) -> list[dict]:
    """Every ``<quantity> <unit><object>`` / ``<object> <quantity> <unit>``
    phrase in ``text``, in document order."""
    lines = [
        {
            "quantity": m.group(1),
            "unit": m.group(2),
            "object": m.group(3),
            "start": m.start(),
        }
        for m in _QUANTITY_FIRST.finditer(text)
        if not _is_verb_only_object(m.group(3))
    ]
    lines += [
        {
            "quantity": m.group(2),
            "unit": m.group(3),
            "object": m.group(1),
            "start": m.start(),
        }
        for m in _OBJECT_FIRST.finditer(text)
        if not _is_verb_only_object(m.group(1))
    ]
    lines.sort(key=lambda item: item["start"])
    return lines


def purchase_objects(text: str) -> set[str]:
    """Object nouns of every procurement phrase in ``text``.

    P0-Q3: shared with the requirement dedupe so two procurement lines that
    name *different* objects ("2 套管理中心" / "34 套交换节点") are never
    collapsed just because normalising the digits makes them look alike.
    """
    return {line["object"] for line in _procurement_lines(text)}


def split_atomic_objects(sentence: str) -> list[dict]:
    """Split a multi-object procurement sentence into atomic purchase items.

    Returns [] when the sentence is not a multi-object purchase (so the caller
    falls back to the whole sentence). Each item is
    ``{"title": ..., "quantity": ..., "unit": ..., "object": ...}``.
    """
    lines = _procurement_lines(sentence)
    # Both written orders can fire on one phrase; keep the first hit per
    # (quantity, object) pair.
    unique: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()
    for line in lines:
        key = (line["quantity"], line["object"])
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        unique.append(line)
    if len(unique) < 2:
        return []
    objects = [line["object"] for line in unique]
    # Same noun twice ("2 套节点与 4 套节点") is one object family, not a
    # multi-object purchase: the quantities belong to one line.
    if len(set(objects)) < 2:
        return []

    prefix = sentence[: unique[0]["start"]].strip(" ，,、和及与的")
    if not prefix or len(prefix) > 10:
        prefix = ""

    items: list[dict] = []
    seen_titles: set[str] = set()
    for line in unique:
        title = f"{prefix}{line['quantity']} {line['unit']}{line['object']}".strip()
        if title in seen_titles:
            continue
        seen_titles.add(title)
        items.append(
            {
                "title": title,
                "quantity": line["quantity"],
                "unit": line["unit"],
                "object": line["object"],
            }
        )
    # A single surviving item means the sentence was not actually multi-object.
    return items if len(items) >= 2 else []


def _normalize(title: str) -> str:
    return re.sub(r"\s+", "", title)


def extract_requirement_candidates(inputs) -> list[dict]:
    """Build proposed Requirement candidates from customer inputs.

    P0-Q3: a sentence carrying several independently trackable purchase objects
    is emitted as one requirement **per object** (each keeping the original
    sentence as source_quote and description, so enumerated compatibility lists
    and other detail are preserved). Everything else keeps the previous
    one-requirement-per-sentence behaviour.
    """
    candidates: list[dict] = []
    for item in inputs:
        for sentence in split_sentences(item.content):
            if not is_requirement_candidate(sentence):
                continue
            sentence = sentence.rstrip("。；;")
            if not sentence:
                continue
            confidence = 0.75
            hits = sum(1 for k in REQ_VERB_KEYWORDS if k in sentence)
            confidence = min(0.95, confidence + 0.05 * min(hits, 4))
            category = classify_category(sentence)
            priority = classify_priority(sentence, item.content)

            atomic = split_atomic_objects(sentence)
            if atomic:
                titles = [a["title"] for a in atomic]
                # P0-Q3: the siblings of one atomic split are *distinct purchase
                # objects*, so the generic near-duplicate dedupe must not merge
                # them. It would otherwise: normalize_text collapses digits to
                # '#', so "采购 2 套管理中心、34 套交换节点" turns both siblings
                # into the same shape and SequenceMatcher scores them ≈0.67 (well
                # over the 0.50 threshold). Carrying a shared group id lets
                # analyze_requirements exempt these siblings from *fuzzy* dedupe
                # while still rejecting a genuinely exact repeat.
                group: str | None = f"{item.id}:{sentence}"
            else:
                titles = [sentence]
                group = None
            for title in titles:
                candidate = {
                        "title": title,
                        # The original sentence stays attached: atomic titles are
                        # short, the surrounding constraints (compatibility
                        # enumerations, ★/▲ markers, quantities) live here.
                        "description": sentence if atomic else None,
                        "category": category,
                        "priority": priority,
                        "confidence": round(confidence, 2),
                        "source_type": "customer_input",
                        "source_id": item.id,
                        "source_quote": sentence,
                        "status": "proposed",
                        "atomic_group": group,
                    }
                candidates.append(apply_priority_semantics(candidate, [item]))
    return candidates


# --- clarification heuristics ----------------------------------------------

CLARIFICATION_TEMPLATES = [
    {
        "key": "budget",
        "keywords": ["预算", "金额", "cost", "budget", "投入"],
        "question": "项目的预算范围是多少（含一次性建设与年度运维）？",
        "why": "预算直接决定 Solution Blueprint 的组件选型（商业 vs 开源）与部署规模（§6.1）。",
        "priority": "high",
    },
    {
        "key": "timeline",
        "keywords": ["时间", "周期", "上线", "deadline", "里程碑", "月份"],
        "question": "期望的上线时间与关键里程碑是什么？",
        "why": "交付节奏影响 PoC 范围、实施分期与项目计划（§6.1）。",
        "priority": "high",
    },
    {
        "key": "integrations",
        "keywords": ["集成", "系统", "SharePoint", "Confluence", "ERP", "CRM", "接口"],
        "question": "需要集成的系统清单、数量与接口要求（读/写、同步频率）？",
        "why": "集成范围决定 Solution Component 的 Integration 设计（表 11 Integration）。",
        "priority": "critical",
    },
    {
        "key": "scale",
        "keywords": ["用户", "规模", "并发", "人数", "5000", "employee"],
        "question": "目标用户规模与预期并发量是多少？",
        "why": "规模影响架构的容量规划、性能目标与可用性设计（§5.1 non-functional）。",
        "priority": "medium",
    },
    {
        "key": "deployment",
        "keywords": ["私有化", "部署", "云", "数据中心", "网络", "环境"],
        "question": "部署环境要求是什么（私有化 / 公有云 / 混合，网络与安全边界）？",
        "why": "部署形态决定 Security Approach 与 Deployment Approach（§7）。",
        "priority": "critical",
    },
    {
        "key": "security",
        "keywords": ["权限", "安全", "合规", "审计", "数据", "不出域"],
        "question": "数据安全与合规的具体要求（数据不出域、权限模型、审计）是什么？",
        "why": "安全与合规是 non-functional 需求的最高优先级输入（§5.1 / §7 Security Approach）。",
        "priority": "critical",
    },
]


def generate_clarification_candidates(inputs) -> list[dict]:
    """Detect coverage gaps and build open questions (default: one per dimension)."""
    corpus = "\n".join(i.content for i in inputs)
    covered = clarification_dimensions_covered(corpus)
    candidates = []
    for template in CLARIFICATION_TEMPLATES:
        if template["key"] in covered:
            continue
        candidates.append(
            {
                "question": template["question"],
                "why": template["why"],
                "priority": template["priority"],
                "status": "open",
                "answer": None,
            }
        )
    return candidates


def clarification_dimensions_covered(corpus: str) -> set[str]:
    """Dimension keys the given material already talks about.

    Single source of truth for "which gaps are still open", shared by
    ``generate_clarification_candidates`` (absence ⇒ ask) and the reverse
    reconciliation (presence ⇒ a question derived from that absence is no longer
    warranted). Both directions must use the same predicate or a re-run would
    disagree with the reconciliation about the same corpus.
    """
    low = corpus.lower()
    return {
        str(template["key"])
        for template in CLARIFICATION_TEMPLATES
        if any(str(k).lower() in low for k in template["keywords"])
    }


# Exact (normalized) question → dimension key. The generator writes
# ``question = template["question"]`` verbatim, so an exact normalized match is
# a *proof* that a row came from that template. Similarity matching is
# deliberately not used: it would let a human-typed question be judged as
# template-derived, and human questions must never be guessed at.
_TEMPLATE_QUESTION_SHAPES: dict[str, str] = {
    normalize_text(str(template["question"])): str(template["key"])
    for template in CLARIFICATION_TEMPLATES
}


def clarification_template_key_of(question: str) -> str | None:
    """Dimension key when the question is verbatim one of the templates."""
    return _TEMPLATE_QUESTION_SHAPES.get(normalize_text(question))


# --- claim reconciliation vocabulary ----------------------------------------
#
# Reconciliation compares an artifact's claim against the material as it stands
# now. Two mutually comparable signals are needed, and both are reused from what
# already exists rather than invented:
#   * the *dimension* a statement talks about — the clarification vocabulary
#     above, an existing closed list;
#   * the *numeric literals* it states — the only "key fact" a deterministic
#     layer can compare without a semantic judge.

_NUMBER_NOISE = re.compile(r"[,\s\u3000]")
_DIGIT_RE = re.compile(r"\d+")


def dimensions_in(text: str) -> set[str]:
    """Dimensions (closed vocabulary) the text talks about."""
    return clarification_dimensions_covered(text)


def numbers_in(text: str) -> set[str]:
    """Numeric literals, insensitive to thousands separators and spacing."""
    return set(_DIGIT_RE.findall(_NUMBER_NOISE.sub("", text)))


# --- risk heuristics ---------------------------------------------------------

# Known-fact guard for the budget rule (RC4-B1 P1-1 / B1-Q03).
#
# The old rule fired on the keyword 预算 alone and asserted "未明确预算范围"
# even when the material states the figure outright — B1's announcement says
# "预算金额：人民币249万元；最高限价为人民币249万元", and the Risk output still
# claimed the budget was unclear. That is a KNOWN fact downgraded to an unknown
# one: a factual-consistency defect (the mirror image of HG-4), and it is
# generic — nothing here is specific to one tender, the figure comes from the
# material.
#
# PDF extracts wrap mid-sentence, so the text is re-flowed (line breaks inside a
# sentence removed) before looking for "term ... figure" in either order.
_BUDGET_TERMS = ("预算", "最高限价", "限价", "报价", "采购金额", "控制价", "合同金额")
_MONEY = r"(?:人民币)?\s*(?:￥|¥)?\s*\d[\d,，]*(?:\.\d+)?\s*(?:万元|亿元|万|亿|元|美元|USD|RMB)"
_BUDGET_KNOWN_RE = re.compile(
    r"(?:%s)[^。；;！!\n]{0,30}?%s" % ("|".join(_BUDGET_TERMS), _MONEY)
)
_BUDGET_KNOWN_REVERSED = re.compile(
    r"%s[^。；;！!\n]{0,30}?(?:%s)" % (_MONEY, "|".join(_BUDGET_TERMS))
)


def _reflowed(corpus: str) -> str:
    """Re-join PDF line wraps inside a sentence (keeps clause punctuation)."""
    return re.sub(r"[ \t]*\n[ \t]*", "", corpus or "")


def budget_figure(corpus: str) -> str | None:
    """The budget/price figure the material states, or None if it states none."""
    flowed = _reflowed(corpus)
    match = _BUDGET_KNOWN_RE.search(flowed) or _BUDGET_KNOWN_REVERSED.search(flowed)
    return match.group(0).strip() if match else None


def budget_is_specified(corpus: str) -> bool:
    """True when the material gives a budget/price figure, not merely the word."""
    return budget_figure(corpus) is not None


RISK_RULES = [
    {
        "keywords": ["权限", "安全", "合规", "审计", "不出域", "加密"],
        "title": "数据安全与权限合规风险",
        "description": "输入涉及权限/安全/合规要求，需确认数据不出域、权限模型与审计方案满足监管要求。",
        "category": "compliance",
        "severity": "critical",
    },
    {
        "keywords": ["集成", "SharePoint", "Confluence", "ERP", "CRM", "接口", "系统"],
        "title": "多系统集成复杂度风险",
        "description": "涉及多套外部系统集成，接口差异、数据同步与稳定性可能影响交付范围与工期。",
        "category": "integration",
        "severity": "high",
    },
    {
        "keywords": ["私有化", "部署", "网络", "数据中心"],
        "title": "私有化部署与基础设施风险",
        "description": "私有化/本地部署对硬件、网络与运维能力有要求，需提前评估交付与运维成本。",
        "category": "deployment",
        "severity": "high",
    },
    {
        "keywords": ["时间", "周期", "上线", "3 个月", "三个月", "里程碑"],
        "title": "交付周期与里程碑风险",
        "description": "输入包含时间/上线诉求，需确认里程碑与分阶段交付安排，避免范围蔓延。",
        "category": "delivery",
        "severity": "medium",
    },
    # Budget: two mutually exclusive variants, chosen by whether the material
    # actually states a figure. Both claim only what the material supports.
    {
        "keywords": ["预算", "金额", "cost", "budget", "限价"],
        "title": "预算约束风险",
        "description": (
            "输入已明确预算/最高限价，风险来自预算约束下的资源分配与选型取舍"
            "（商业授权 vs 开源方案、实施规模与人员投入），不是预算缺失。"
        ),
        "category": "budget",
        "severity": "medium",
        "when": "budget_known",
    },
    {
        "keywords": ["预算", "金额", "cost", "budget"],
        "title": "预算范围不明确风险",
        "description": "未明确预算范围，可能影响组件选型（商业 vs 开源）与实施规模。",
        "category": "budget",
        "severity": "medium",
        "when": "budget_unknown",
    },
]


def risk_rules_entailed_by(corpus: str) -> set[str]:
    """Titles of the deterministic risk rules the given material entails.

    Single source of truth for "which risks does this material support": used by
    ``generate_risk_candidates`` and by the source-integrity check
    (``app.services.source_integrity``), so the two cannot drift apart.

    A rule with a ``when`` guard only counts when the material supports that
    variant — the budget rule can therefore never claim "预算不明确" about a
    material that states the figure (B1-Q03).
    """
    budget_known = budget_is_specified(corpus)
    entailed: set[str] = set()
    for rule in RISK_RULES:
        if not any(k in corpus for k in rule["keywords"]):
            continue
        guard = rule.get("when")
        if guard == "budget_known" and not budget_known:
            continue
        if guard == "budget_unknown" and budget_known:
            continue
        entailed.add(str(rule["title"]))
    return entailed


def generate_risk_candidates(inputs) -> list[dict]:
    corpus = "\n".join(i.content for i in inputs)
    entailed = risk_rules_entailed_by(corpus)
    figure = budget_figure(corpus)
    candidates = []
    for rule in RISK_RULES:
        if rule["title"] not in entailed:
            continue
        description = rule["description"]
        if rule.get("when") == "budget_known" and figure:
            # Quote the figure the material actually gives, so the risk states
            # the known fact instead of an unavailable one.
            description = (
                f"输入已明确预算/最高限价（原文：「{figure}」）；"
                "风险来自预算约束下的资源分配与选型取舍（商业授权 vs 开源方案、"
                "实施规模与人员投入），不是预算缺失。"
            )
        candidates.append(
            {
                "title": rule["title"],
                "description": description,
                "category": rule["category"],
                "severity": rule["severity"],
                "status": "open",
            }
        )
    return candidates
