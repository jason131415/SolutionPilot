"""Deterministic Delivery Basis (B2-05 / RC4 Exit Review P1-05, P1-06, P1-07).

Audit-able fact boundary for three classes of content that a delivery artifact
may carry:

* **Schedule** (P1-05): every deadline in the plan must have an identity.
  A period that exists in the customer material (e.g. "项目实施周期 120 天")
  is a ``customer_constraint``; phase durations / milestone due weeks / WBS
  person-days produced by the planner are ``planning_estimate``; anything the
  material never states stays ``pending_confirmation``.

* **Migration / switch** (P1-06): 迁移 / 切换 / 割接 / 回退 / 应急 / 业务连续 /
  不丢数据 / 迁移工具 requirements found in the customer material become
  customer constraints. The layer NEVER invents switch windows, RTO / RPO,
  rollback thresholds, batch counts, CDC / Kafka / 双写 / 蓝绿 / 灰度 — those
  are only ever listed as pending confirmation or, when the system itself
  suggests an approach, as an explicit planning estimate.

* **Multi-region environment** (P1-07): "31 个省级区域 + 新疆生产建设兵团"
  is coverage scope and nothing more. The layer preserves the verbatim source
  sentence, records common constraints (国产 OS / DB / 芯片兼容) only when the
  source actually says so, and keeps per-region OS / DB / CPU / RAM / network /
  topology / capacity as pending confirmation. It never derives "32 套不同
  技术环境" from a coverage sentence.

Design invariants (mirroring B2-04 tender_response trust boundary):

1. **Customer material is source truth.** Facts are extracted from
   CustomerInput content, customer-input-grounded Requirements
   (``source_type == "customer_input"`` with an anchored ``source_quote``) and
   answered Clarifications only. Review findings are NEVER a source: review
   opinion can flag a gap but cannot vouch for a fact.
2. **No invention.** Server counts, CPU / RAM / GPU, bandwidth, data volume,
   TPS / QPS, RTO / RPO, SLA, Kubernetes / Redis / Kafka mandates and
   province-specific topology never enter a basis item unless the source
   sentence contains them.
3. **Deterministic rendering + injection.** The three sections are rendered
   and injected after document generation (LLM and template paths alike),
   idempotently, for solution_proposal / technical_proposal /
   implementation_plan (schedule section: implementation_plan only).
4. **Fail visible.** A customer schedule period, migration constraint or
   coverage sentence that the final document fails to carry makes the document
   ``needs_review`` (document quality — never a Review Gate blocker).
5. **No hardcoded formal project.** Detection is purely semantic (工期 / 天 /
   周 / 月, 迁移 / 切换 / 割接, 省 / 自治区 / 兵团 / 国产操作系统 …); no
   requirement code and no project name is ever matched.
"""
from __future__ import annotations

import re

from app.services.extraction import split_sentences

# ---------------------------------------------------------------------------
# Provenance semantics
# ---------------------------------------------------------------------------
CUSTOMER_CONSTRAINT = "customer_constraint"
PLANNING_ESTIMATE = "planning_estimate"
PENDING_CONFIRMATION = "pending_confirmation"
HUMAN_CONFIRMED_DECISION = "human_confirmed_decision"

PROVENANCE_LABELS: dict[str, str] = {
    CUSTOMER_CONSTRAINT: "客户要求",
    PLANNING_ESTIMATE: "规划估算",
    PENDING_CONFIRMATION: "待确认",
    HUMAN_CONFIRMED_DECISION: "人工确认",
}

# Document integration ------------------------------------------------------
SCHEDULE_BASIS_HEADING = "## 工期与排期依据"
DEPLOYMENT_BASIS_HEADING = "## 部署形态依据"
MIGRATION_BASIS_HEADING = "## 迁移与切换依据"
ENVIRONMENT_BASIS_HEADING = "## 多地域部署与环境依据"
DELIVERY_BASIS_DOC_TYPES = (
    "solution_proposal",
    "technical_proposal",
    "implementation_plan",
)
DEPLOYMENT_DOC_TYPES = (*DELIVERY_BASIS_DOC_TYPES, "executive_summary")

# ---------------------------------------------------------------------------
# Schedule detection
# ---------------------------------------------------------------------------
_PERIOD_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:天|日|周|个月|月|年)")
# A period is a PROJECT schedule constraint only when the CLAUSE that contains
# it ties it to the project / implementation / construction calendar. The
# classification is clause-local, never sentence-level: a single sentence may
# carry both a real project period and a retention / warranty period
# ("本项目实施周期 120 天，质保期 3 年"), and only the project period may be
# extracted. Splitting on whitespace is deliberately avoided ("90 天" itself
# contains a space).
_SCHEDULE_DIRECT = (
    "实施周期", "工期", "项目周期", "建设周期", "开发周期", "总周期", "交付周期",
)
_SCHEDULE_DEADLINE_VERBS = ("上线", "交付")
_SCHEDULE_COMPLETION_MARKERS = (
    "内完成", "完成期限", "完成时间", "内建成", "内建设完成",
)
_SCHEDULE_NEGATIVE = (
    "保留", "保存", "留存", "质保", "维保", "保修", "响应时间", "备份",
    "日志", "存储期", "有效期", "寿命", "订阅", "续约", "续签", "免费维护",
    "售后", "缺陷责任期",
)
_CLAUSE_SPLIT_RE = re.compile(r"[，,、；;。:：]+|并且|而且|同时|另外|此外|以及")

# Contract events are distinct from a total project period. Keep the quoted
# calendar expression; a calendar month is never silently converted to weeks.
_EVENT_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("design_review", "设计及实施方案审查", ("设计评审", "设计审查", "方案审查", "方案评审")),
    ("initial_acceptance", "上线运行/初验", ("初验", "初步验收")),
    ("trial_operation", "试运行", ("试运行", "试运转")),
    ("maintenance", "运维/质保", ("运维", "维护", "质保", "保修")),
    ("final_acceptance", "终验", ("终验", "最终验收")),
    ("launch", "上线运行", ("上线", "投产")),
    ("total_period", "项目总工期", _SCHEDULE_DIRECT),
)
_TOPOLOGY_TERMS = (
    "私有化部署", "本地部署", "私有云", "公有云", "专有云", "托管云", "混合云",
    "纯本地", "混合部署", "云环境部署", "云环境", "云端部署", "云部署",
)
_TOPOLOGY_ALIASES = {
    "纯本地": "本地部署", "云环境部署": "云部署", "云环境": "云部署", "云端部署": "云部署",
}
_TOPOLOGY_PATTERN = re.compile("|".join(sorted(_TOPOLOGY_TERMS, key=len, reverse=True)))
_CLOUD_TOPOLOGIES = {"私有云", "公有云", "专有云", "托管云", "混合云", "云部署"}
_DEPLOYMENT_CLAUSE_SPLIT = re.compile(r"[，,；;。\n]+")
_TOPOLOGY_ASSERTION = re.compile(
    r"(?:采用|使用|选用|选择|选定|已确定|确定为|部署(?:方式|形态|拓扑)?为|部署(?:在|至)|"
    r"(?:部署方式|部署形态|部署拓扑)[：:]|实施|实现).{0,18}$"
)
# B2-R3-RECOVERY-01 final repair: a commitment can also be expressed AFTER the
# topology term ("本项目云部署已经确认", "私有化部署已定"). Without a suffix
# guard the model could launder an unauthorized choice into solution_overview
# / key_assumptions simply by rewording it as a confirmation state.
_TOPOLOGY_CONFIRMED_SUFFIX = re.compile(
    r"^(?:已经确认|已确认|已经确定|已确定|已定稿?|已经定案|已拍板|确认无疑|确定无疑)"
)
_TOPOLOGY_UNCERTAIN = (
    "待确认", "待客户确认", "尚未确认", "尚未由客户确认", "未确认", "未确定",
    "未明确", "待确定", "是否", "候选", "备选",
    "可选", "可能", "不采用", "不得采用", "不使用", "不得使用", "禁止采用",
    "无需采用", "未采用", "未使用", "不部署", "不得部署", "尚未选定",
    "不选择", "不能采用", "不应采用", "不适用", "不是", "并非", "尚未决定",
    "建议", "推荐", "拟采用", "暂定", "如果", "若", "可考虑", "可采用", "或",
    "能否", "应否", "还是", "吗", "未经确认", "未获确认",
    # B2-R3-RECOVERY-01 final repair: unresolved/negative counterparts of the
    # newly-recognised commitment wording ("选定 / 已定 / 已经确认"). They must
    # stay non-assertive so "云部署尚未定稿" never reads as a confirmed choice.
    "未选定", "拟选定", "未定", "未决定", "不确定", "尚未确定",
    # B2-R4-IMPL-01 final repair: compliant "to be confirmed" wording that the
    # location regex captures as a location value ("以客户确认结果为准"), which
    # 422s the whole document batch. Canonical full spellings only — a bare
    # "为准"/"待" here would let "资源位置以客户机房为准" (a REAL location
    # assertion) launder itself through the non-assertive path.
    "以客户确认为准", "以客户确认结果为准", "以客户最终确认为准",
    "以现场勘察为准", "以现场勘察结果为准", "以现场调研结果为准",
    "以最终方案为准", "以最终部署方案为准", "以合同签订为准", "以合同签署为准",
    "待客户确认后确定", "待客户确认后明确", "待现场勘察后确定",
)
_TOPOLOGY_WORK = re.compile(
    r"^(?:实施|建设|交付|落地|部署)(?:与验证|与交接|方案|工作)?[\s'\"}\]]*$"
)
_DEPLOYMENT_CAPABILITY = re.compile(
    r"(?:支持|兼容|适配|能够|具备|可应用|可在|可以在|可部署)"
    r"(?:(?!采用|使用|选择|选用|确定).){0,20}(?:部署|云|本地)|"
    r"(?:部署|云|本地)(?:能力|选项)"
)
_DEPLOYMENT_COMPONENT = re.compile(r"产品|软件|防火墙|日志审计|安全设备|租赁|资源规格|技术参数")
_MODEL_COMBINATION = re.compile(r"(?:开源|闭源|开闭源|模型).{0,35}混合部署|混合部署.{0,20}(?:开源|闭源|模型)")
_PROJECT_SELECTION = re.compile(r"(?:本|整个|整体)项目|项目(?:整体|采用|选择|部署)|最终部署")
_DEPLOYMENT_COORDINATION = re.compile(
    r"(并且|并|而且|同时|另外|此外|以及|但是|但|且)"
    r"(?=本项目|项目|客户|产品|软件|系统|资源|服务器|算力|支持|兼容|适配|能够|具备|提供|可|采用|使用|"
    r"选用|选择|确定|实施|实现|部署|建议|推荐|如果|若|是否|能否|询问|请问|不|禁止)"
)
_DEPLOYMENT_PREDICATE = re.compile(
    r"支持|兼容|适配|能够|具备|提供|可应用|可在|可以在|可部署|采用|使用|选用|选择|确定|实施|实现|部署|位于|设在"
)
_DEPLOYMENT_SCOPE_MODAL = re.compile(
    "|".join(re.escape(marker) for marker in _TOPOLOGY_UNCERTAIN) + r"|(?:可以|可)\s*$"
)
_DEPLOYMENT_SCOPE_NEGATIVE = re.compile(r"(?:不|不得|不能|不应|禁止|无需|未|拟|暂定|不是|并非)\s*$")
_DEPLOYMENT_QUESTION_PREDICATE = re.compile(r"是否|能否|应否|询问|请问")
_LOCATION_ASSERTION = re.compile(
    r"(?:资源|服务器|算力)(?:的)?(?:实际|物理)?"
    r"(?:(?:位置|所在地|部署地点|部署位置|所在机房|所在位置|物理位置)(?:为|在|：|:|确定为)?"
    r"|(?:位于|设在|部署在|部署至|确定为))"
    r"\s*([^，,。；;\n]+)"
)
# B2-R3-RECOVERY-01 (F2): a captured "location" that is actually a resource
# catalogue / specification fragment. "服务器：包括……"、"资源规格：……"、
# "算力：8×Ascend 910"、"设备数量：2 台" are NOT physical-location assertions
# and must never enter confirmed_locations or a grounding violation, even if
# the regex above ever broadens again.
_SPEC_LIKE_LOCATION = re.compile(
    r"^(?:包括|包含|如下|如|清单|配置|规格|明细|数量|合计|主要|其中|提供|采用|"
    r"部署方式为|部署模式为)"
)

# ---------------------------------------------------------------------------
# Pending-confirmation wording (B2-R4-IMPL-01)
# ---------------------------------------------------------------------------
# "资源实际物理位置以客户确认结果为准" states that the value is STILL OPEN.
# It is a compliant pending confirmation, never a physical-location assertion,
# yet _LOCATION_ASSERTION captures "以客户确认结果为准" as the location value and
# the grounding guard rejects it — which 422s the whole document batch.
#
# This is an INDEPENDENT layer, deliberately kept out of _LOCATION_ASSERTION /
# _TOPOLOGY_UNCERTAIN's flat alternations so each family stays readable and
# unit-testable. It runs BEFORE the non-assertive / assertion tests:
#
#   1. clause level  — a clause that defers to a not-yet-made decision carries
#      no assertion at all (_deployment_nonassertive, first check);
#   2. value level   — a captured "location" that is itself only a deferral is
#      dropped, exactly like a catalogue/spec line (_SPEC_LIKE_LOCATION).
#
# Only wording that names a FUTURE decision source (客户确认 / 现场勘察 /
# 最终方案 / 合同签订 …) or an explicit future decision act (待 … 后确定) is
# accepted. A bare "为准"/"待" is never enough: "资源位置以客户机房为准"
# is a real location assertion and must still be rejected.
#
# B2-5B-FIX-01 (D-5B-01): 采购人 / 招标人 / 业主 / 甲方 are the legitimate
# contracting-party aliases for 客户 in bidding / government projects (Run 5b
# S2 was 422-rejected for "以采购人最终确认为准 / 待采购人确认"). They are
# decision SUBJECTS only and always paired with a decision act (确认 / 书面确认
# / 最终确认 …). A bare alias is deliberately NOT a deferral — "资源位置以甲方
# 机房为准" must remain a real location assertion.
_PENDING_DECISION_SOURCES = (
    "客户确认", "客户书面确认", "客户最终确认", "客户现场确认", "双方确认",
    "双方协商", "合同签订", "合同签署", "合同谈判",
    "现场勘察", "现场勘查", "现场查勘", "现场调研", "现场核实",
    "最终方案", "最终设计方案", "最终部署方案", "最终实施方案", "最终交付方案",
    "详细设计", "深化设计", "最终评审", "最终验收",
    "采购人确认", "采购人书面确认", "采购人最终确认", "采购人现场确认",
    "招标人确认", "招标人书面确认", "招标人最终确认",
    "业主确认", "业主书面确认", "业主最终确认",
    "甲方确认", "甲方书面确认", "甲方最终确认",
)
_PENDING_DECISION_SOURCE_PATTERN = "|".join(
    re.escape(source) for source in sorted(_PENDING_DECISION_SOURCES, key=len, reverse=True)
)
_PENDING_WORDING = re.compile(
    # 「以 <future decision source> 为准 / 确定」— "以客户确认结果为准",
    # "以现场勘察结果为准", "以最终方案为准", "具体位置以合同签订为准".
    r"(?:以|依据|根据|按|按照)\s*(?:" + _PENDING_DECISION_SOURCE_PATTERN + r")"
    r"(?:结果|意见|情况|结论)?\s*(?:为准|确定|明确|核定|另行确定|最终确定)"
    r"|"
    # 「待 <source/act> 后确定」— "待客户确认后确定", "尚待现场勘察后明确",
    # "待采购人确认". Aliases 采购人/招标人/业主 join the subject group.
    r"(?:待|尚待|仍待|有待|等待|留待)\s*(?:客户|甲方|双方|现场|采购人|招标人|业主)?"
    r"(?:确认|明确|确定|勘察|调研|评审|验收)?\s*(?:结果|后|时)?\s*"
    r"(?:确定|明确|确认|为准)"
)


# Decision topics may share one unresolved predicate. These are subjects of
# pending work, not an open-ended vocabulary of physical-location values.
_PENDING_LOCATION_TOPICS = (
    "历史数据迁移窗口", "数据迁移窗口", "迁移窗口", "部署形态", "最终部署拓扑", "资源规格",
)
_PENDING_LOCATION_STATE = re.compile(
    r"(?:仍|尚)?(?:为\s*)?pending_confirmation(?:\s*[（(]?待确认[）)]?)?"
)

# Parse the predicate independently of location subjects. Distribution adverbs
# and decision modifiers are grammatical slots, never physical-place tokens.
_PENDING_DECISION_PREDICATE = re.compile(
    r"(?:均|皆|都)?\s*(?:仍待|尚待|有待|等待|留待|待)\s*"
    r"(?:客户|甲方|双方|采购人|招标人|业主)\s*"
    r"(?:(?:最终|书面|现场)\s*)?确认"
    r"(?:\s*后\s*(?:确定|明确|核定))?"
)
_UNRESOLVED_LOCATION_PREDICATE = re.compile(
    r"(?:不|未|尚未)(?:预设|指定|确定|臆断)(?:具体|实际|物理)?(?:位置|地点)?"
)


def _pending_location_predicate(value: str) -> bool:
    return bool(_PENDING_WORDING.fullmatch(value)
                or _PENDING_LOCATION_STATE.fullmatch(value)
                or _PENDING_DECISION_PREDICATE.fullmatch(value)
                or _UNRESOLVED_LOCATION_PREDICATE.fullmatch(value))


def _deployment_pending_value(value: str) -> bool:
    """Parse a whole unresolved value; never accept a place plus a deferral.

    In a coordinated subject (位置、迁移窗口仍待确认), the location regex
    captures the remaining subjects too. Separate those subjects from their
    shared predicate, then validate each subject and the WHOLE predicate.
    Underscores in the schema literal are preserved by statement normalization.
    """
    value = (value or "").strip()
    # A model may repeat the location subject inside its value (e.g. a
    # Markdown field label). Remove only a topic label, never a place entity.
    value = re.sub(r"^(?:具体|实际|物理)?(?:位置|地点)\s*", "", value)
    # 纯疑问词只是待决事项的标签，后续仍须完整通过原待确认语法。
    # 具体地点或尾随地点断言不会被这里移除。
    value = re.sub(r"^(?:哪里|何处|哪(?:个|一处)?(?:机房|位置|地点))[?？]\s*[：:]\s*", "", value)
    # Parentheses may explain an unresolved state, but must themselves contain
    # only a decision subject/state. Arbitrary annotations can name a place.
    value = re.sub(
        r"[（(](?:(?:客户|甲方|双方|采购人|招标人|业主)?(?:仍|尚)?未确认|待确认)[）)]$",
        "", value,
    ).strip()
    if _pending_location_predicate(value):
        return True
    subjects = re.split(r"[、与及]", value)
    # A leading conjunction means the first subject was the location label
    # consumed by _LOCATION_ASSERTION. A free-standing value names no topic.
    if len(subjects) < 2 or subjects[0].strip():
        return False
    subjects = [part.strip() for part in subjects[1:]]
    if any(part not in _PENDING_LOCATION_TOPICS for part in subjects[:-1]):
        return False
    tail = subjects[-1]
    for topic in _PENDING_LOCATION_TOPICS:
        if tail.startswith(topic):
            predicate = tail[len(topic):].strip()
            return _pending_location_predicate(predicate)
    return False


def _deployment_location_asserted(clause: str) -> bool:
    """Whether ``clause`` carries a real physical-location assertion.

    Catalogue/spec fragments and whole-deferral values are skipped; anything
    else captured by ``_LOCATION_ASSERTION`` is an assertion, so a trailing
    "待采购人确认" can never neutralise an earlier "位于某指定机房".
    """
    for match in _LOCATION_ASSERTION.finditer(clause):
        location = match.group(1).strip()
        if _SPEC_LIKE_LOCATION.match(location):
            continue
        if _deployment_pending_value(location):
            continue
        return True
    return False


def _deployment_pending_wording(text: str) -> bool:
    """Whether ``text`` defers a value to a decision that has not been made.

    True for compliant "not yet determined" wording at both levels the guard
    uses: a whole clause ("资源实际物理位置以客户确认结果为准") and a captured
    location value ("以客户确认结果为准").
    """
    return bool(_PENDING_WORDING.search(text or "")
                or _PENDING_DECISION_PREDICATE.search(text or ""))


def _deployment_nonassertive(clause: str, topology: str | None = None) -> bool:
    # B2-R4-IMPL-01: the pending-confirmation layer is evaluated FIRST, before
    # any other modality test, so compliant "not yet determined" wording can
    # never be read as an assertion.
    # B2-5B-FIX-01 (D-5B-01): a deferral neutralises a clause ONLY when the
    # clause carries no OTHER physical-location assertion — "资源实际物理位置
    # 位于某指定机房，待采购人确认" must still fail (the trailing deferral must
    # not launder the earlier ungrounded assertion).
    # No generic modality/capability marker may hide a captured concrete place.
    # Whole unresolved values have already been removed by the location parser.
    if _deployment_location_asserted(clause):
        return False
    if _deployment_pending_wording(clause):
        return True
    return (
        any(marker in clause for marker in _TOPOLOGY_UNCERTAIN)
        or bool(re.search(r"(?:不|不得|不能|不应|禁止|无需|未|拟)(?:采用|使用|部署|实施|实现|选择|选用)", clause))
        or bool(re.search(r"(?:可以|可)(?:采用|使用|部署|实施|实现|选择|选用)", clause))
        or "?" in clause or "？" in clause
        or bool(_DEPLOYMENT_CAPABILITY.search(clause))
        or (topology in (None, "混合部署") and bool(_MODEL_COMBINATION.search(clause)))
        or (len(list(_TOPOLOGY_PATTERN.finditer(clause))) > 1
            and bool(re.search(r"[/、]|\bvs\b", clause)))
    )


def _deployment_statements(text: str) -> list[str]:
    """Separate coordinated predicates without losing their subject/modality.

    A capability/model-combination/alternative in one predicate cannot erase
    another deployment choice. Opening recommendations, conditions, prohibitions
    and whole questions govern their coordinated predicates; local 不/未 do not
    negate a separate positive predicate. Product
    subjects remain product subjects until an explicit project subject appears.
    """
    statements: list[str] = []
    for clause in _DEPLOYMENT_CLAUSE_SPLIT.split(text or ""):
        clause = re.sub(r"[*`#>|]+|(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])", "", clause).strip()
        if not clause:
            continue
        parts = _DEPLOYMENT_COORDINATION.split(clause)
        first = parts[0]
        predicate = _DEPLOYMENT_PREDICATE.search(first)
        subject = first[:predicate.start()] if predicate else ""
        component_subject = subject if (
            _DEPLOYMENT_COMPONENT.search(subject) and not _PROJECT_SELECTION.search(subject)
        ) else ""
        modal = _DEPLOYMENT_SCOPE_MODAL.search(subject)
        negative = _DEPLOYMENT_SCOPE_NEGATIVE.search(subject)
        scope = modal.group(0) if modal else negative.group(0) if negative else ""
        # A later explicit question is its own predicate; a terminal question
        # mark/吗 without one asks about the entire coordinated proposition.
        whole_question = bool(re.search(r"[?？]|吗[?？]?\s*$", clause)) and not any(
            _DEPLOYMENT_QUESTION_PREDICATE.search(part) for part in parts[2::2]
        )
        for index in range(0, len(parts), 2):
            fragment = parts[index].strip()
            if index and parts[index - 1] in ("但", "但是", "另外", "此外"):
                scope = ""
                component_subject = ""
            if not fragment:
                continue
            if index and component_subject and not _PROJECT_SELECTION.search(fragment):
                fragment = component_subject + fragment
            if index and scope and scope not in ("不", "未"):
                fragment = scope + fragment
            if whole_question:
                fragment = "是否" + fragment
            statements.append(fragment)
    return statements


def _topology_assertion_context(clause: str, match: re.Match[str]) -> str:
    """Keep the selected object's predicate, not a later capability purpose.

    For example, 采用云部署以支持本地部署 has a cloud choice and a local
    capability. Modality before the outer predicate still applies to both.
    """
    objects = list(_TOPOLOGY_PATTERN.finditer(clause))
    predicates = [p for p in _DEPLOYMENT_PREDICATE.finditer(clause)
                  if not any(obj.start() <= p.start() < obj.end()
                             or (p.start() == obj.end() and p.group(0) == "部署")
                             for obj in objects)]
    before = [p for p in predicates if p.start() < match.start()]
    after = [p for p in predicates if p.start() >= match.end()]
    start = before[-1].start() if before else 0
    end = after[0].start() if after else len(clause)
    subject = clause[:predicates[0].start()] if predicates else ""
    modal = _DEPLOYMENT_SCOPE_MODAL.search(subject)
    negative = _DEPLOYMENT_SCOPE_NEGATIVE.search(subject)
    scope = modal.group(0) if modal else negative.group(0) if negative else ""
    return scope + clause[start:end]


def _asserted_topologies(text: str) -> list[str]:
    """Recognize selected deployment forms, not questions or option lists."""
    asserted: list[str] = []
    for clause in _deployment_statements(text):
        for match in _TOPOLOGY_PATTERN.finditer(clause):
            term = match.group(0)
            if _deployment_nonassertive(_topology_assertion_context(clause, match), term):
                continue
            prefix = clause[:match.start()]
            suffix = clause[match.end():].strip()
            if (
                _TOPOLOGY_ASSERTION.search(prefix) or _TOPOLOGY_WORK.match(suffix)
                or suffix.startswith("部署")
                or _TOPOLOGY_CONFIRMED_SUFFIX.match(suffix)
                or (not prefix and not suffix and term.endswith("部署"))
            ):
                asserted.append(_TOPOLOGY_ALIASES.get(term, term))
    return list(dict.fromkeys(asserted))


def _schedule_events_from_sentence(
    sentence: str, source_id: str, source_title: str,
    basis: str = CUSTOMER_CONSTRAINT,
) -> list[dict]:
    events: list[dict] = []
    for clause in _CLAUSE_SPLIT_RE.split(sentence or ""):
        clause = clause.strip()
        periods = list(_PERIOD_RE.finditer(clause))
        if not periods:
            continue
        match = periods[0]
        for kind, name, markers in _EVENT_RULES:
            if not any(marker in clause for marker in markers) and not (
                kind == "initial_acceptance" and "初验" in sentence and "上线" in clause
            ):
                continue
            if kind == "launch" and "初验" in sentence:
                continue
            if kind == "final_acceptance" and re.search(r"(?:终验|最终验收).{0,6}后", clause):
                continue
            # A mere capability description without a calendar anchor is not
            # a contract milestone. The event and period must share a clause.
            expression = clause[:match.end()].strip()
            if "内" in clause[match.end():match.end() + 2]:
                expression += "内"
            events.append({
                "event_type": kind, "name": name, "period": match.group(0),
                "customer_due": expression if kind not in ("trial_operation", "maintenance", "total_period") else None,
                "duration": ("不少于" if "不少于" in clause else "") + match.group(0)
                if kind in ("trial_operation", "maintenance", "total_period") else None,
                "basis": basis, "source_id": source_id,
                "source_title": source_title, "source_quote": sentence.strip(),
            })
            break
    return events


def _normalize_schedule_events(events: list[dict]) -> list[dict]:
    unique: dict[tuple[str, str], dict] = {}
    for event in events:
        unique.setdefault((event["event_type"], _squash(event["period"])), event)
    order = {"total_period": 0, "design_review": 0, "initial_acceptance": 1, "launch": 1,
             "trial_operation": 2, "final_acceptance": 3, "maintenance": 4}
    return sorted(unique.values(), key=lambda event: order.get(event["event_type"], 5))


def schedule_events_from_inputs(customer_inputs) -> list[dict]:
    return schedule_events_from_sources(customer_inputs)


def schedule_events_from_sources(inputs, requirements=(), clarifications=()) -> list[dict]:
    """The planner and Delivery Basis share the same trusted schedule facts."""
    return _normalize_schedule_events([
        event
        for sid, title, sentence in _source_sentences(inputs, requirements, clarifications)
        for event in _schedule_events_from_sentence(
            sentence, sid, title,
            HUMAN_CONFIRMED_DECISION if title.startswith("澄清：") else CUSTOMER_CONSTRAINT,
        )
    ])


def build_deployment_basis(inputs, requirements=(), clarifications=()) -> dict:
    """Separate project decisions from constraints, resource orders and capabilities.

    Neither generated artifact text nor a blueprint's human_edited flag is an
    authorization source. Short answers are accepted only for deployment questions.
    """
    decisions: list[dict] = []
    constraints: list[dict] = []
    infrastructure: list[dict] = []
    capabilities: list[dict] = []
    locations: list[dict] = []
    clarification_quotes: dict[str, str] = {}
    capability_answers: set[str] = set()
    sources = [
        (sid, title, sentence, CUSTOMER_CONSTRAINT)
        for sid, title, sentence in _source_sentences(inputs, requirements, ())
    ]
    for cl in clarifications or ():
        if getattr(cl, "status", None) != "answered" or not getattr(cl, "answer", None):
            continue
        answer = cl.answer.strip()
        question = getattr(cl, "question", "") or ""
        # A bare option in an answered deployment question is a real selection,
        # whereas the same text in a product specification is not.
        capability_question = bool(
            _DEPLOYMENT_CAPABILITY.search(question) or _DEPLOYMENT_COMPONENT.search(question)
        )
        short_answer = {"本地": "本地部署", "私有化": "私有化部署"}.get(answer, answer)
        if "部署" in question and not capability_question and short_answer in _TOPOLOGY_TERMS:
            selection = f"客户确认项目部署形态为{short_answer}"
        else:
            selection = answer
        sources.append((cl.id, f"澄清：{question}", selection, HUMAN_CONFIRMED_DECISION))
        clarification_quotes[cl.id] = answer
        if capability_question:
            capability_answers.add(cl.id)
    for sid, title, sentence, origin in sources:
        for clause in _deployment_statements(sentence):
            clause = clause.strip()
            if not clause:
                continue
            item = {"text": clause, "basis": origin, "source_id": sid,
                    "source_title": title,
                    "source_quote": clarification_quotes[sid]
                    if origin == HUMAN_CONFIRMED_DECISION else sentence}
            if any(term in clause for term in (
                "国产化", "信创", "自主可控", "不出域", "不得出域", "不得出境",
                "生产环境", "部署目的地", "安全限制", "数据中心", "专线",
            )):
                constraints.append(item)
            if any(term in clause for term in ("租赁", "云资源", "算力", "网络资源", "专线")):
                infrastructure.append(item)
            if _DEPLOYMENT_CAPABILITY.search(clause) or sid in capability_answers or _MODEL_COMBINATION.search(clause):
                capabilities.append(item)
            if sid in capability_answers:
                continue
            if not _deployment_nonassertive(clause):
                for match in _LOCATION_ASSERTION.finditer(clause):
                    location = match.group(1).strip()
                    if _SPEC_LIKE_LOCATION.match(location):
                        continue
                    # B2-R4-IMPL-01: a captured value that only defers to an
                    # unmade decision is pending confirmation, not a location.
                    # B2-5B-FIX-01: the whole value must be a deferral
                    # ("以采购人最终确认为准"), not merely contain one.
                    if _deployment_pending_value(location):
                        continue
                    locations.append({**item, "location": location})
            # Component/resource-level execution does not choose the whole
            # project's topology. A separate explicit project clause still can.
            if _DEPLOYMENT_COMPONENT.search(clause) and not _PROJECT_SELECTION.search(clause):
                continue
            for term in _asserted_topologies(clause):
                decisions.append({**item, "topology": term})
    decisions = _dedupe(decisions, ("topology", "source_quote"))
    topologies = {d["topology"] for d in decisions}
    pending = [] if len(topologies) == 1 else ["最终部署拓扑"]
    if not locations:
        pending.append("资源实际物理位置")
    pending.extend(
        cl.question for cl in clarifications or ()
        if getattr(cl, "status", None) != "answered"
        and any(term in (getattr(cl, "question", "") or "") for term in ("部署", "物理位置"))
    )
    return {
        "topology": next(iter(topologies)) if len(topologies) == 1 else PENDING_CONFIRMATION,
        "customer_constraints": _dedupe(constraints, ("text", "source_quote")),
        "infrastructure_requirements": _dedupe(infrastructure, ("text", "source_quote")),
        "product_capabilities": _dedupe(capabilities, ("text", "source_quote")),
        "confirmed_decisions": decisions,
        "confirmed_locations": _dedupe(locations, ("location", "source_quote")),
        "planning_estimates": [],
        "pending_confirmation": list(dict.fromkeys(pending)),
    }


_INVALID_LOCATION_TOKENS = (
    "pending_confirmation", "待确认", "待明确", "待客户", "待定", "待双方",
    "均为", "校准", "确认", "集成", "清单", "范围", "阶段", "方案", "对接",
    "依据", "部署", "拓扑", "来源", "系统", "平台", "类型", "需求", "权限",
    "|", "（", "）", "(", ")", "「", "」", "、", "：", ":", "/", "，", "。",
)


def _is_plausible_location_value(location: str) -> bool:
    """Filter out Chinese prose/table fragments falsely captured by regex."""
    loc = _squash(location)
    if len(loc) < 2 or len(loc) > 18:
        return False
    if any(tok in location for tok in _INVALID_LOCATION_TOKENS):
        return False
    return True


def deployment_grounding_violations(text: str, basis: dict) -> list[str]:
    """Flag asserted deployment forms or physical locations absent from the trusted basis."""
    allowed = basis.get("topology")
    violations = [f"部署形态「{term}」尚未在客户材料中确认"
                  for term in _asserted_topologies(text)
                  if term != allowed and not (term == "云部署" and allowed in _CLOUD_TOPOLOGIES)]
    locations = {_squash(item["location"]) for item in basis.get("confirmed_locations") or []}
    for clause in _deployment_statements(text):
        if _deployment_nonassertive(clause):
            continue
        for match in _LOCATION_ASSERTION.finditer(clause):
            location = match.group(1).strip()
            if _SPEC_LIKE_LOCATION.match(location):
                continue
            if _deployment_pending_value(location):
                continue
            if not _is_plausible_location_value(location):
                continue
            if _squash(location) not in locations:
                violations.append(f"资源物理位置「{location}」尚未在客户材料中确认")
    return list(dict.fromkeys(violations))


# B2-R3-RECOVERY-01 (F1): marker that an unauthorized topology assertion is
# rewritten into. It is deliberately NOT a topology term — a corrected
# narrative can never re-trigger a topology violation, and the customer's
# exact constraints stay in the rendered basis section.
_DEPLOYMENT_TOPOLOGY_PENDING_MARKER = "（部署形态待客户确认）"


def correct_deployment_topology_assertions(text: str, violations: list[str]) -> tuple[str, str]:
    """Rewrite unauthorized topology assertions into an explicitly pending marker.

    Only ``unsupported deployment topology: X`` violations are corrected. Each
    asserted occurrence of X (or an alias) is removed together with its
    commitment anchor — a leading choice verb ("采用/选定/已确定/部署方式为"…)
    or a trailing confirmation ("已经确认/已定/已拍板"…) — so the result cannot
    read as "已选定（待客户确认）". A bare, isolated topology term is also
    neutralised. A capability/constraint occurrence ("日志审计产品支持云环境
    部署") carries no commitment anchor and is deliberately left untouched.
    Location assertions are never auto-corrected.

    Returns ``(corrected_text, note)``; ``note`` is empty when nothing was
    corrected (the caller must then refuse persistence).
    """
    corrected = text
    notes: list[str] = []
    # Leading commitment wording, optionally preceded by 已/已经决定. Mirrors the
    # assertion surface recognised by _asserted_topologies.
    leading = (
        r"(?:已(?:经)?(?:确认|确定|决定))?(?:采用|使用|选用|选择|已?选定|已?确定为?|"
        r"部署(?:方式|形态|拓扑)?为|部署在|部署至|实施|实现)"
    )
    trailing = (
        r"(?:已经确认|已确认|已经确定|已确定|已定稿?|已经定案|已拍板|"
        r"确认无疑|确定无疑)"
    )
    for violation in violations or ():
        match = (
            re.match(r"部署形态「(.+?)」尚未在客户材料中确认", violation)
            or re.match(r"unsupported deployment topology:\s*(.+)", violation)
        )
        if not match:
            continue
        term = match.group(1).strip()
        # The violation term is the canonical (alias-normalised) form; the
        # narrative may carry any alias variant ("云环境部署" → 云部署). Replace
        # longest-first so an alias never shadows the canonical spelling.
        candidates = {term}
        candidates.update(
            alias for alias, canon in _TOPOLOGY_ALIASES.items() if canon == term
        )
        for candidate in sorted(candidates, key=len, reverse=True):
            if not candidate or candidate not in corrected:
                continue
            word = re.escape(candidate)
            pattern = re.compile(
                # commitment anchor + term, or term + confirmation suffix
                leading + r"\s*" + word + r"|" + word + r"\s*" + trailing
                # an isolated term, possibly followed by a generic deployment
                # noun ("私有化部署模式 / 云部署方案"); a capability continuation
                # ("云部署支持…") is NOT matched here, so such text is left for
                # the guard and the fail-closed rejection path.
                + r"|(?<![一-鿿A-Za-z])" + word
                + r"(?:模式|方式|形态|方案|拓扑|架构|环境|建设)?(?![一-鿿A-Za-z])"
            )
            new_text, count = pattern.subn(_DEPLOYMENT_TOPOLOGY_PENDING_MARKER, corrected)
            if count:
                corrected = new_text
                notes.append(candidate)
    if notes:
        return corrected, (
            "replaced unauthorized topology assertion(s): " + "、".join(dict.fromkeys(notes))
        )
    return text, ""


def render_deployment_approach(basis: dict) -> str:
    """A safe deployment field for deterministic generation and empty LLM fields."""
    return render_deployment_basis_section(basis).removeprefix(DEPLOYMENT_BASIS_HEADING).strip()


def _schedule_constraints_from_sentence(
    sentence: str, source_id: str, source_title: str,
    basis: str = CUSTOMER_CONSTRAINT,
) -> list[dict]:
    items: list[dict] = []
    for clause in _CLAUSE_SPLIT_RE.split(sentence or ""):
        clause = clause.strip()
        if not clause:
            continue
        # Negative contexts veto THIS CLAUSE ONLY: a retention / warranty /
        # backup / response-time clause never contributes a project period,
        # but it must not suppress a real project period living in another
        # clause of the same sentence.
        if any(k in clause for k in _SCHEDULE_NEGATIVE):
            continue
        is_total_period = any(k in clause for k in _SCHEDULE_DIRECT)
        is_deadline = any(k in clause for k in _SCHEDULE_DEADLINE_VERBS) or any(
            k in clause for k in _SCHEDULE_COMPLETION_MARKERS
        )
        # Precision beats recall: no clear project-calendar tie → no upgrade.
        if not (is_total_period or is_deadline):
            continue
        for m in _PERIOD_RE.finditer(clause):
            items.append(
                {
                    "period": m.group(0),
                    "constraint_kind": (
                        "total_period" if is_total_period else "deadline"
                    ),
                    "basis": basis,
                    "source_id": source_id,
                    "source_title": source_title,
                    "source_quote": sentence.strip(),
                }
            )
    return items


# ---------------------------------------------------------------------------
# Migration / switch detection
# ---------------------------------------------------------------------------
_MIGRATION_VERBS = (
    "迁移", "切换", "割接", "回退", "回滚", "应急", "业务连续", "数据丢失", "不丢数据",
)
# Core migration/cutover verbs. Their presence somewhere in the customer
# material is what proves a migration/cutover project exists. Broader terms
# (业务连续 / 应急 / 数据丢失) and parameters (RTO / RPO …) or technical
# names (Kafka / CDC …) can NEVER open the migration basis on their own:
# disaster-recovery RTO/RPO and log-pipeline Kafka are not migration.
_MIGRATION_CORE_VERBS = ("迁移", "切换", "割接", "回退", "回滚")

# (topic, keywords, extra, family) — one topic per family per sentence, most
# specific rule first. extra=None means the keywords alone trigger the topic.
_MIGRATION_RULES: tuple[tuple[str, tuple[str, ...], tuple[str, ...] | None, str], ...] = (
    ("数据迁移工具要求", ("迁移工具",), None, "migration"),
    ("数据迁移要求", ("数据迁移",), None, "migration"),
    ("迁移要求", ("迁移",), None, "migration"),
    ("切换与业务连续性要求", ("切换",), ("业务连续", "连续性"), "switch"),
    ("业务连续性要求", ("业务连续",), None, "switch"),
    ("切换要求", ("切换",), None, "switch"),
    ("数据不丢失要求", ("数据丢失", "不丢数据"), None, "data"),
    ("应急处理要求", ("应急",), None, "emergency"),
    ("割接要求", ("割接",), None, "cutover"),
    ("回退/回滚要求", ("回退", "回滚"), None, "rollback"),
)

# Technical migration approaches the system must never attribute to the
# customer unless the customer material explicitly names them. System
# suggestions about any of these stay planning_estimate.
_MIGRATION_TECH_TERMS = ("CDC", "Kafka", "双写", "蓝绿", "灰度")

# Quality check: which keywords prove a topic survived in the final document.
_TOPIC_SEARCH: dict[str, tuple[str, ...]] = {
    "数据迁移工具要求": ("迁移工具",),
    "数据迁移要求": ("数据迁移",),
    "迁移要求": ("迁移",),
    "切换与业务连续性要求": ("业务连续",),
    "业务连续性要求": ("业务连续",),
    "切换要求": ("切换",),
    "数据不丢失要求": ("数据丢失", "不丢数据"),
    "应急处理要求": ("应急",),
    "割接要求": ("割接",),
    "回退/回滚要求": ("回退", "回滚"),
    # Customer-stated cutover parameters (see _MIGRATION_PARAM_RULES).
    "具体切换窗口": ("切换窗口", "割接窗口", "停机窗口", "停机时间"),
    "回退触发条件与阈值": ("回退阈值", "回退条件", "回滚阈值", "回滚条件", "触发回退", "触发回滚"),
    "迁移批次安排": ("批次", "分批"),
    "RTO": ("RTO",),
    "RPO": ("RPO",),
    "客户指定迁移技术方式": _MIGRATION_TECH_TERMS,
}

# Customer-stated cutover parameters. (pending topic, keywords proving the
# customer material itself addressed the item). When a keyword appears, the
# item becomes a customer_constraint (with source_id + source_quote) and is
# REMOVED from unknowns — the same item is never both. When no keyword
# appears anywhere, the item stays pending_confirmation.
_MIGRATION_PARAM_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("具体切换窗口", ("切换窗口", "割接窗口", "停机窗口", "停机时间")),
    (
        "回退触发条件与阈值",
        ("回退阈值", "回退条件", "回滚阈值", "回滚条件", "触发回退", "触发回滚"),
    ),
    ("迁移批次安排", ("迁移批次", "分批迁移", "批次迁移", "分批割接")),
    ("RTO", ("RTO",)),
    ("RPO", ("RPO",)),
)
_MIGRATION_BATCH_RE = re.compile(r"\d+\s*批")
_MIGRATION_UNKNOWN_TOPICS = tuple(topic for topic, _ in _MIGRATION_PARAM_RULES)

# ---------------------------------------------------------------------------
# Environment detection
# ---------------------------------------------------------------------------
_ENV_COVERAGE_HINTS = ("省级", "自治区", "兵团", "地市")
_ENV_COVERAGE_QUALIFIERS = (
    "覆盖", "范围", "涉及", "服务", "区域", "个", "31", "全部", "全国",
)
_ENV_COMMON_HINTS = ("国产操作系统", "国产数据库", "国产芯片", "信创", "自主可控", "国产化")
_ENV_COMMON_QUALIFIERS = ("兼容", "支持", "适配", "要求", "可", "应", "须", "需")

_ENV_PENDING = (
    "各区域实际 OS / DB 产品及版本",
    "各区域服务器与资源规格（CPU / RAM / GPU / 存储）",
    "网络与安全域划分",
    "数据规模与容量",
    "带宽与访问策略",
    "具体部署拓扑",
)

_ENV_DISCLAIMER = (
    "覆盖范围不等于各区域技术环境已确认；在客户提供区域环境清单前，"
    "不对各省/兵团的具体配置作事实性承诺。"
)

_SCHEDULE_NOTICE_WITH_CONSTRAINT = (
    "以下阶段时长为 SolutionPilot 基于工作分解的规划建议，不属于客户原始工期要求；"
    "项目整体仍受客户总周期约束，最终阶段时间需项目启动后确认。"
)
_SCHEDULE_NOTICE_WITHOUT_CONSTRAINT = (
    "客户未提供正式项目周期，以下阶段时长为 SolutionPilot 基于工作分解的规划建议，待客户确认。"
)


# ---------------------------------------------------------------------------
# Source sentence collection (trust boundary)
# ---------------------------------------------------------------------------
def _squash(text: str) -> str:
    """Whitespace-insensitive normalization for containment anchoring."""
    return re.sub(r"\s+", "", text or "")


def _source_sentences(inputs, requirements, clarifications) -> list[tuple[str, str, str]]:
    """(source_id, source_title, sentence) from customer-grounded material only.

    Trust boundary:
    * CustomerInput.content is the first source of truth.
    * A Requirement contributes ONLY its ``source_quote`` (never its
      ``description``, which is system/human-authored text that may say things
      the customer never said), and only when that quote is anchored — verbatim
      under whitespace normalization — in the specific CustomerInput named by
      ``source_id``. An unanchored quote (or an unknown source_id) is dropped
      instead of being upgraded to a customer constraint.
    * Answered Clarifications keep their human-confirmed semantics.
    * Review findings never enter; blueprint / delivery content never enter
      (they are the system's own artifacts, not customer evidence).

    Deduplicated so requirement quotes that duplicate an input sentence (atomic
    splits share the full sentence as source_quote) are not counted twice.
    """
    out: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    input_corpus: dict[str, str] = {}

    def add(source_id: str, source_title: str, text: str) -> None:
        for s in split_sentences(text or ""):
            s = s.strip()
            if len(s) < 4:
                continue
            key = (source_id, s)
            if key in seen:
                continue
            seen.add(key)
            out.append((source_id, source_title, s))

    for source in list(inputs or []):
        sid = getattr(source, "id", "") or ""
        content = getattr(source, "content", None) or ""
        add(sid, getattr(source, "title", None) or "", content)
        input_corpus[sid] = _squash(content)
    for r in list(requirements or []):
        if getattr(r, "source_type", None) != "customer_input":
            continue
        quote = (getattr(r, "source_quote", None) or "").strip()
        if not quote:
            continue
        sid = getattr(r, "source_id", None) or ""
        corpus = input_corpus.get(sid)
        # Anchor the quote in the cited CustomerInput. Missing source_id or a
        # quote that the named input does not contain => not customer evidence.
        if corpus is None or _squash(quote) not in corpus:
            continue
        title = f"需求 {getattr(r, 'code', '') or ''}"
        add(sid, title, quote)
    for cl in list(clarifications or []):
        if getattr(cl, "status", None) == "answered" and getattr(cl, "answer", None):
            question = (getattr(cl, "question", None) or "").strip()[:40]
            add(getattr(cl, "id", "") or "", f"澄清：{question}", getattr(cl, "answer", None) or "")
    return out


def _dedupe(items: list[dict], key: tuple[str, ...]) -> list[dict]:
    seen: set[tuple] = set()
    out: list[dict] = []
    for item in items:
        k = tuple(str(item.get(kk) or "") for kk in key)
        if k in seen:
            continue
        seen.add(k)
        out.append(item)
    return out


# ---------------------------------------------------------------------------
# Basis builders
# ---------------------------------------------------------------------------
def _build_schedule_basis(
    inputs, requirements, clarifications, delivery
) -> dict:
    constraints = schedule_constraints_from_sources(inputs, requirements, clarifications)
    events = schedule_events_from_sources(inputs, requirements, clarifications)
    # primary_period must be a clear project TOTAL period, never whichever
    # period happens to appear first (a same-sentence warranty / retention
    # period can precede the project period; it is clause-filtered anyway).
    constraints.sort(
        key=lambda c: 0 if c.get("constraint_kind") == "total_period" else 1
    )

    estimates: list[dict] = []
    if delivery is not None:
        for p in (delivery.phases or []):
            if isinstance(p, dict) and p.get("duration") and p.get("duration_basis", PLANNING_ESTIMATE) == PLANNING_ESTIMATE:
                label = f"P{p.get('order', '')} {p.get('name', '')}".strip()
                estimates.append(
                    {"kind": "phase", "name": label, "duration": p["duration"], "basis": PLANNING_ESTIMATE}
                )
        for m in (delivery.milestones or []):
            if isinstance(m, dict) and m.get("due_week") and m.get("due_basis", PLANNING_ESTIMATE) == PLANNING_ESTIMATE:
                estimates.append(
                    {
                        "kind": "milestone",
                        "name": m.get("name", ""),
                        "due_week": m["due_week"],
                        "basis": PLANNING_ESTIMATE,
                    }
                )

    has_constraint = bool(constraints)
    primary_period = constraints[0]["period"] if constraints else None
    pending: list[dict] = []
    if not has_constraint:
        pending.append(
            {
                "topic": "项目总工期",
                "basis": PENDING_CONFIRMATION,
                "note": "客户未提供正式项目周期",
            }
        )
    pending.append(
        {
            "topic": "阶段级工期拆分与里程碑时间节点",
            "basis": PENDING_CONFIRMATION,
            "note": "客户未提供阶段级拆分，需项目启动后确认",
        }
    )
    return {
        "customer_constraints": constraints,
        "customer_events": events,
        "primary_period": primary_period,
        "has_customer_constraint": has_constraint,
        "planning_estimates": estimates,
        "pending": pending,
        "notice": (
            _SCHEDULE_NOTICE_WITH_CONSTRAINT
            if has_constraint
            else _SCHEDULE_NOTICE_WITHOUT_CONSTRAINT
        ),
    }


def _build_migration_basis(inputs, requirements, clarifications) -> dict:
    constraints: list[dict] = []
    confirmed_topics: set[str] = set()

    def add_constraint(topic: str, sid: str, stitle: str, sentence: str) -> None:
        constraints.append(
            {
                "topic": topic,
                "basis": CUSTOMER_CONSTRAINT,
                "source_id": sid,
                "source_title": stitle,
                "source_quote": sentence,
            }
        )
        confirmed_topics.add(topic)

    source_rows = list(_source_sentences(inputs, requirements, clarifications))
    # A migration/cutover project exists ONLY when the customer material
    # somewhere contains a core migration verb. A disaster-recovery RTO/RPO
    # sentence on its own ("灾备系统要求 RTO 不超过 30 分钟，RPO 不超过 5
    # 分钟") must NOT open the Migration / Cutover Basis (rule C).
    has_migration_context = any(
        any(v in sentence for v in _MIGRATION_CORE_VERBS)
        for _, _, sentence in source_rows
    )

    for source_id, source_title, sentence in source_rows:
        is_migration = any(v in sentence for v in _MIGRATION_VERBS)
        core_here = any(v in sentence for v in _MIGRATION_CORE_VERBS)
        # A cutover parameter belongs to the migration basis when:
        #   A. its own sentence contains core migration/cutover semantics, or
        #   B. it stands alone while the project material elsewhere clearly
        #      contains migration/cutover semantics (cross-sentence anchoring).
        param_allowed = core_here or has_migration_context
        # Technical approaches (CDC / Kafka / 双写 / 蓝绿 / 灰度) are never
        # self-proving: the term must sit inside a migration/cutover sentence.
        # "Kafka 集群用于日志处理" never becomes a migration constraint.
        tech_allowed = core_here
        if param_allowed:
            param_hits = {
                topic
                for topic, keywords in _MIGRATION_PARAM_RULES
                if any(k in sentence for k in keywords)
            }
            if _MIGRATION_BATCH_RE.search(sentence):
                param_hits.add("迁移批次安排")
        else:
            param_hits = set()
        tech_hits = [t for t in _MIGRATION_TECH_TERMS if t in sentence] if tech_allowed else []
        if not (is_migration or param_hits or tech_hits):
            continue
        # 1) General migration / switch requirement families (one per family).
        if is_migration:
            claimed: set[str] = set()
            for topic, keywords, extra, family in _MIGRATION_RULES:
                if family in claimed:
                    continue
                if not any(k in sentence for k in keywords):
                    continue
                if extra is not None and not any(k in sentence for k in extra):
                    continue
                add_constraint(topic, source_id, source_title, sentence)
                claimed.add(family)
        # 2) Customer-stated parameters: a stated parameter is a customer
        #    constraint, NOT a pending unknown (no double marking).
        for topic in param_hits:
            add_constraint(topic, source_id, source_title, sentence)
        # 3) Explicitly named technical approaches, only inside a cutover
        #    sentence.
        if tech_hits:
            add_constraint("客户指定迁移技术方式", source_id, source_title, sentence)
    # No core migration/cutover semantics anywhere → basis stays fully closed,
    # even when standalone 业务连续 / 应急 / RTO / RPO / Kafka language exists.
    if not has_migration_context:
        constraints = []
        confirmed_topics = set()
    constraints = _dedupe(constraints, ("topic", "source_quote"))
    present = bool(constraints)
    return {
        "present": present,
        "customer_constraints": constraints,
        "recommendations": (
            [
                {
                    "topic": "迁移与切换方式（如全量初始化 + 增量同步 + 最终切换）",
                    "basis": PLANNING_ESTIMATE,
                    "note": (
                        "规划建议，非客户要求：需在项目启动后结合数据规模与停机窗口要求"
                        "与客户确认后确定，不代表客户已确认。"
                    ),
                }
            ]
            if present
            else []
        ),
        # Only parameters the customer material did NOT address stay pending.
        "unknowns": (
            [
                {"topic": t, "basis": PENDING_CONFIRMATION}
                for t in _MIGRATION_UNKNOWN_TOPICS
                if t not in confirmed_topics
            ]
            if present
            else []
        ),
    }


def _build_environment_basis(inputs, requirements, clarifications) -> dict:
    coverage: list[dict] = []
    common: list[dict] = []
    for source_id, source_title, sentence in _source_sentences(
        inputs, requirements, clarifications
    ):
        if any(h in sentence for h in _ENV_COVERAGE_HINTS) and any(
            q in sentence for q in _ENV_COVERAGE_QUALIFIERS
        ):
            coverage.append(
                {
                    "basis": CUSTOMER_CONSTRAINT,
                    "source_id": source_id,
                    "source_title": source_title,
                    "source_quote": sentence,
                }
            )
        if any(h in sentence for h in _ENV_COMMON_HINTS) and any(
            q in sentence for q in _ENV_COMMON_QUALIFIERS
        ):
            common.append(
                {
                    "basis": CUSTOMER_CONSTRAINT,
                    "source_id": source_id,
                    "source_title": source_title,
                    "source_quote": sentence,
                }
            )
    coverage = _dedupe(coverage, ("source_quote",))
    common = _dedupe(common, ("source_quote",))
    present = bool(coverage) or bool(common)
    return {
        "present": present,
        "coverage_scope": coverage,
        "confirmed_common": common,
        "pending_differences": (
            [{"topic": t, "basis": PENDING_CONFIRMATION} for t in _ENV_PENDING]
            if present
            else []
        ),
        "disclaimer": _ENV_DISCLAIMER,
    }


def build_delivery_basis(
    inputs, requirements, clarifications, blueprint, delivery
) -> dict:
    """Full deterministic basis for schedule, deployment, migration and environment."""
    return {
        "schedule": _build_schedule_basis(inputs, requirements, clarifications, delivery),
        "deployment": build_deployment_basis(inputs, requirements, clarifications),
        "migration": _build_migration_basis(inputs, requirements, clarifications),
        "environment": _build_environment_basis(inputs, requirements, clarifications),
    }


def schedule_constraints_from_inputs(customer_inputs) -> list[dict]:
    """Compatibility wrapper for customer-input-only schedule extraction."""
    return schedule_constraints_from_sources(customer_inputs)


def schedule_constraints_from_sources(inputs, requirements=(), clarifications=()) -> list[dict]:
    """Project periods and deadlines from the same trusted schedule sources."""
    return _dedupe(
        [
            item
            for sid, title, sentence in _source_sentences(inputs, requirements, clarifications)
            for item in _schedule_constraints_from_sentence(
                sentence, sid, title,
                HUMAN_CONFIRMED_DECISION if title.startswith("澄清：") else CUSTOMER_CONSTRAINT,
            )
        ],
        ("period", "source_quote"),
    )


# ---------------------------------------------------------------------------
# Plan annotation (JSON metadata, no DB migration)
# ---------------------------------------------------------------------------
def annotate_plan_basis(plan: dict) -> dict:
    """Tag every duration in the plan with its provenance.

    Phase / milestone / WBS durations are produced by the planner itself, so
    they are planning estimates by construction. Only a period the customer
    material states (e.g. a total 120-day constraint) is a customer
    constraint, and it lives at plan level — never distributed into a fake
    "客户要求的第 5 周".
    """
    for p in plan.get("phases") or []:
        if isinstance(p, dict):
            p.setdefault("duration_basis", PLANNING_ESTIMATE)
    for m in plan.get("milestones") or []:
        if isinstance(m, dict):
            m.setdefault("due_basis", PLANNING_ESTIMATE)
    for w in plan.get("wbs") or []:
        if isinstance(w, dict):
            w.setdefault("duration_basis", PLANNING_ESTIMATE)
    return plan


# ---------------------------------------------------------------------------
# Deterministic rendering + injection
# ---------------------------------------------------------------------------
def _cell(text: str) -> str:
    return str(text or "").replace("|", "｜").strip()


def render_schedule_basis_section(schedule: dict) -> str:
    lines = [SCHEDULE_BASIS_HEADING, ""]
    constraints = schedule.get("customer_constraints") or []
    if constraints:
        lines.append("### 已确认客户约束")
        lines.append("")
        for c in constraints:
            lines.append(
                f"- 项目工期约束：{_cell(c['period'])}"
                f"（来源：客户材料「{_cell(c['source_title'])}」；"
                f"原句：“{_cell(c['source_quote'])}”）"
            )
        lines.append("")
    if schedule.get("customer_events"):
        lines.extend(["### 客户合同节点", ""])
        for event in schedule["customer_events"]:
            due = event.get("customer_due") or event.get("duration") or "待确认"
            lines.append(f"- {_cell(event['name'])}：{_cell(due)}（{_cell(event['basis'])}；原句：“{_cell(event['source_quote'])}”）")
        lines.append("")
    lines.append("### 规划建议")
    lines.append("")
    lines.append(f"> {schedule.get('notice') or ''}")
    lines.append("")
    estimates = schedule.get("planning_estimates") or []
    if estimates:
        for e in estimates:
            if e.get("kind") == "phase":
                lines.append(f"- {_cell(e.get('name') or '')}：{_cell(e.get('duration') or '')}（规划估算）")
            else:
                lines.append(f"- {_cell(e.get('name') or '')}：{_cell(e.get('due_week') or '')}（规划估算）")
    else:
        lines.append("- 暂无阶段/里程碑规划估算。")
    lines.append("")
    lines.append("### 待确认")
    lines.append("")
    for p in schedule.get("pending") or []:
        lines.append(f"- {_cell(p.get('topic') or '')}：待确认")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


_BASIS_LABELS = {
    CUSTOMER_CONSTRAINT: "客户材料要求",
    HUMAN_CONFIRMED_DECISION: "人工已确认",
    PLANNING_ESTIMATE: "规划建议",
}


def _basis_label(basis: str | None) -> str:
    return _BASIS_LABELS.get(str(basis or ""), str(basis or "参考依据"))


def render_deployment_basis_section(deployment: dict) -> str:
    topology = deployment.get("topology") or PENDING_CONFIRMATION
    lines = [DEPLOYMENT_BASIS_HEADING, ""]
    if topology == PENDING_CONFIRMATION:
        lines.append("- 最终部署拓扑：待客户确认")
    else:
        lines.append(f"- 最终部署拓扑：{_cell(topology)}")
        for decision in deployment.get("confirmed_decisions") or []:
            lines.append(f"- 依据：{_cell(decision['source_quote'])}（{_basis_label(decision.get('basis'))}）")
    for key, heading in (
        ("customer_constraints", "已确认客户部署约束"),
        ("infrastructure_requirements", "基础设施要求（不代表已选定整体部署形态）"),
        ("product_capabilities", "产品支持能力（不代表项目选择）"),
    ):
        items = deployment.get(key) or []
        if items:
            lines.extend(["", f"### {heading}", ""])
            for item in items:
                lines.append(f"- {_cell(item['text'])}（{_basis_label(item.get('basis'))}；来源：{_cell(item['source_title'])}）")
    if deployment.get("confirmed_locations"):
        lines.extend(["", "### 已确认资源位置", ""])
        for item in deployment["confirmed_locations"]:
            lines.append(f"- {_cell(item['source_quote'])}（{_basis_label(item.get('basis'))}）")
    pending = [
        q for q in (deployment.get("pending_confirmation") or [])
        if not (topology == PENDING_CONFIRMATION and _cell(q) == "最终部署拓扑")
    ]
    if pending:
        lines.extend(["", "### 尚需客户确认的部署前提", ""])
        lines.extend(f"- {_cell(question)}：待客户确认" for question in pending)
    return "\n".join(lines) + "\n"


def render_migration_basis_section(migration: dict) -> str:
    lines = [MIGRATION_BASIS_HEADING, ""]
    constraints = migration.get("customer_constraints") or []
    if constraints:
        lines.append("### 已确认约束")
        lines.append("")
        for c in constraints:
            lines.append(
                f"- {_cell(c['topic'])}"
                f"（来源：客户材料「{_cell(c['source_title'])}」；"
                f"原句：“{_cell(c['source_quote'])}”）"
            )
        lines.append("")
    lines.append("### 建议方案（规划建议，非客户要求）")
    lines.append("")
    for r in migration.get("recommendations") or []:
        lines.append(f"- {_cell(r.get('topic') or '')}：{_cell(r.get('note') or '')}")
    lines.append("")
    lines.append("### 待确认项")
    lines.append("")
    for u in migration.get("unknowns") or []:
        lines.append(f"- {_cell(u.get('topic') or '')}：待确认")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_environment_basis_section(environment: dict) -> str:
    lines = [ENVIRONMENT_BASIS_HEADING, ""]
    coverage = environment.get("coverage_scope") or []
    if coverage:
        lines.append("### 已确认覆盖范围")
        lines.append("")
        for c in coverage:
            lines.append(
                f"- {_cell(c['source_quote'])}"
                f"（来源：客户材料「{_cell(c['source_title'])}」）"
            )
        lines.append("")
    common = environment.get("confirmed_common") or []
    if common:
        lines.append("### 已确认共性约束")
        lines.append("")
        for c in common:
            lines.append(
                f"- {_cell(c['source_quote'])}"
                f"（来源：客户材料「{_cell(c['source_title'])}」）"
            )
        lines.append("")
    lines.append("### 待确认环境差异")
    lines.append("")
    for p in environment.get("pending_differences") or []:
        lines.append(f"- {_cell(p.get('topic') or '')}：待确认")
    lines.append("")
    lines.append(f"> {_cell(environment.get('disclaimer') or '')}")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _replace_section(content: str, heading: str, section: str) -> str:
    """Replace an existing section (heading … next ``## `` or EOF) or append."""
    text = content or ""
    if heading in text:
        start = text.index(heading)
        nxt = text.find("\n## ", start + len(heading))
        tail = "" if nxt < 0 else text[nxt:]
        if tail:
            return text[:start].rstrip() + "\n\n" + section.rstrip() + "\n\n" + tail.lstrip("\n")
        return text[:start].rstrip() + "\n\n" + section.rstrip() + "\n"
    return text.rstrip() + "\n\n" + section


def inject_delivery_basis(content: str, basis: dict | None, doc_type: str) -> str:
    """Append/replace the deterministic basis sections after generation.

    Idempotent per section (``inject(inject(c)) == inject(c)``). No-op when the
    project has no relevant facts: no migration requirement → no migration
    section; no coverage / common environment fact → no environment section;
    no delivery plan → no schedule section.
    """
    if basis is None:
        return content or ""
    text = content or ""
    schedule = basis.get("schedule") or {}
    if doc_type == "implementation_plan" and (
        schedule.get("customer_constraints") or schedule.get("planning_estimates")
    ):
        text = _replace_section(
            text, SCHEDULE_BASIS_HEADING, render_schedule_basis_section(schedule)
        )
    deployment = basis.get("deployment") or {}
    has_deployment_facts = bool(
        deployment.get("topology") not in (None, "", PENDING_CONFIRMATION)
        or deployment.get("customer_constraints")
        or deployment.get("infrastructure_requirements")
        or deployment.get("confirmed_locations")
    )
    if doc_type in DEPLOYMENT_DOC_TYPES and has_deployment_facts:
        text = _replace_section(
            text, DEPLOYMENT_BASIS_HEADING,
            render_deployment_basis_section(deployment),
        )
    migration = basis.get("migration") or {}
    if doc_type in DELIVERY_BASIS_DOC_TYPES and migration.get("present"):
        text = _replace_section(
            text, MIGRATION_BASIS_HEADING, render_migration_basis_section(migration)
        )
    environment = basis.get("environment") or {}
    if doc_type in DELIVERY_BASIS_DOC_TYPES and environment.get("present"):
        text = _replace_section(
            text, ENVIRONMENT_BASIS_HEADING, render_environment_basis_section(environment)
        )
    return text


# ---------------------------------------------------------------------------
# Quality gate (documents_quality integration)
# ---------------------------------------------------------------------------
def check_delivery_basis(doc_type: str, content: str, basis: dict | None) -> list[dict]:
    """Deterministic completeness checks for the three basis dimensions.

    - Schedule: a customer schedule period (e.g. "120 天") must survive in the
      implementation plan.
    - Migration: each customer migration/switch constraint topic must survive
      in the three deliverable documents.
    - Environment: coverage scope + the pending-differences marker must
      survive in solution / technical proposals.

    Returns missing_fact entries; non-empty means ``needs_review`` (document
    quality — never a Review Gate blocker).
    """
    if basis is None:
        return []
    missing: list[dict] = []
    compact = re.sub(r"\s+", "", re.sub(r"[*_`#>|]+", "", content or ""))

    def has(text: str) -> bool:
        return bool(text) and re.sub(r"\s+", "", text) in compact

    schedule = basis.get("schedule") or {}
    if doc_type == "implementation_plan":
        for c in schedule.get("customer_constraints") or []:
            period = str(c.get("period") or "")
            if period and not has(period):
                missing.append({"fact": f"客户工期约束「{period}」缺失", "target": "delivery"})

    migration = basis.get("migration") or {}
    if doc_type in DELIVERY_BASIS_DOC_TYPES and migration.get("present"):
        for c in migration.get("customer_constraints") or []:
            topic = str(c.get("topic") or "")
            keys = _TOPIC_SEARCH.get(topic, (topic,))
            if not any(k and has(k) for k in keys):
                missing.append({"fact": f"迁移/切换约束「{topic}」缺失", "target": "delivery"})

    environment = basis.get("environment") or {}
    if doc_type in ("solution_proposal", "technical_proposal") and environment.get(
        "present"
    ):
        for c in environment.get("coverage_scope") or []:
            quote = str(c.get("source_quote") or "")
            if quote and not has(quote):
                missing.append(
                    {"fact": f"区域覆盖范围「{_cell(quote)[:24]}…」缺失", "target": "delivery"}
                )
        if environment.get("coverage_scope") and "待确认环境差异" not in content:
            missing.append({"fact": "环境差异待确认项缺失", "target": "delivery"})
        for c in environment.get("confirmed_common") or []:
            quote = str(c.get("source_quote") or "")
            if quote and not has(quote):
                missing.append(
                    {"fact": f"环境共性约束「{_cell(quote)[:24]}…」缺失", "target": "delivery"}
                )
    return missing


# ---------------------------------------------------------------------------
# DB-backed snapshot (API read path)
# ---------------------------------------------------------------------------
def delivery_basis_snapshot(db, project_id: str) -> dict:
    """Basis computed from the live project rows (no schema change)."""
    from app.services.clarifications import list_clarifications
    from app.services.deliveries import get_delivery
    from app.services.inputs import list_inputs
    from app.services.requirements import list_requirements
    from app.services.solution import get_blueprint

    inputs = list_inputs(db, project_id)
    requirements = list_requirements(db, project_id)
    clarifications = list_clarifications(db, project_id)
    blueprint = get_blueprint(db, project_id)
    delivery = get_delivery(db, project_id)
    return build_delivery_basis(inputs, requirements, clarifications, blueprint, delivery)
