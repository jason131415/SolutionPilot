"""Integration Scope Model — the single source of truth for ``key_integrations``.

Why this module exists (RC4-B1 C1 + C2)
---------------------------------------
``solution_blueprints.key_integrations`` is a JSONB list. Historically each item
was either a bare string or ``{"name": …, "purpose": …}``, and every downstream
consumer treated the whole list as *the set of systems this project will
integrate with*. The RC4-B1 real run shows why that is wrong: the frozen RFP
names 中国招标投标服务平台 / 全国信用信息共享平台 / 投资项目在线审批监管平台
verbatim — but only inside its **1.1 项目背景** section, describing interfaces
that already exist. They are customer evidence (L1 = yes) with no requirement
behind them (L2 = no). Because the blueprint listed them, Delivery and PoC were
one step away from turning them into executable work (L3 = yes).

The model draws the missing line between three different questions:

    L1 Evidence Presence   — does the customer material mention the entity?
    L2 Requirement Auth.   — does a current-project requirement ask to build it?
    L3 Delivery Action     — will this project actually deliver it?

``scope`` answers L3 and is the only field downstream consumers may branch on:

``existing_context``
    背景 / 现状 / 既有互联 / 已有依赖 / 基础环境。May be shown as architecture
    context; may **never** become a delivery task, a PoC integration target or
    an interface-handover assumption. It is not a scope conflict either — the
    customer really does have this system.

``delivery_scope``
    本期明确要求实施 / 对接 / 集成 / 迁移 / 同步 / 交换。Requires at least one
    current-project Requirement UUID **whose trusted content authorizes the
    integration** — a delivery action in the requirement's own text plus an
    entity relation proved from trusted evidence (the requirement text itself, or
    the bounded clause around its anchored ``source_quote``). A valid-but-
    unrelated UUID authorizes nothing, and the item's own ``purpose`` is display
    metadata that may never prove anything (see the trust boundary below). It is
    **fail-closed**: if no authorized link survives, the item is demoted to
    ``pending_confirmation`` and an open decision is raised. No fake linked id
    is ever invented.

``pending_confirmation``
    材料提到了对象，但本期是否需要新增接口/集成/迁移尚未明确。Never executable;
    surfaced as an open decision for the customer.

``excluded``
    Trusted source explicitly excludes whole integration in this phase. Keep
    the exclusion's requirement UUID; interface-reservation details can remain
    open, but whether to deliver whole integration is no longer undecided.

Legacy compatibility (§4)
-------------------------
A bare string, a dict without ``scope``, or a dict with an unknown ``scope``
value all normalise to ``pending_confirmation`` — the safest default, so
upgrading the code cannot retroactively create delivery tasks for existing
projects. **No DB migration is performed**: this is a read-layer contract.

Every downstream consumer (Solution, Delivery, PoC, Documents, Architecture,
Review/Grounding) must go through this module rather than re-deriving the rule,
so one ``key_integration`` is classified identically everywhere.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

EXISTING_CONTEXT = "existing_context"
DELIVERY_SCOPE = "delivery_scope"
PENDING_CONFIRMATION = "pending_confirmation"
EXCLUDED = "excluded"

INTEGRATION_EXECUTION = r"(?:实施|开展|进行)"
NEGATED_INTEGRATION_EXECUTION = r"(?:不|无需|不需|不再)" + INTEGRATION_EXECUTION
AFFIRMATIVE_INTEGRATION_EXECUTION = r"(?<!不)(?<!无需)(?<!不需)(?<!不再)" + INTEGRATION_EXECUTION


def integration_conflict_view(text: str) -> str:
    """移除明确否定的整体集成动作，保留其后可能相反的实施承诺。"""
    # 为后续集成预留接口仅说明接口用途；保留实体和同句后续承诺，
    # 不能以出现“预留”掩盖本期实施整体集成。
    text = re.sub(r"(为[^，,。；;\n并]*?)(?:后续|未来)(?:整体|全面)集成(预留标准接口)",
                  r"\1\2", text)
    # 只消去明确不承担的动作；同句后续肯定承诺仍须参与冲突判断。
    text = re.sub(r"不承担(?:本期)?(?:与)?[^，,。；;\n并]*?(?:整体|全面)集成", "", text)
    return re.sub(
        NEGATED_INTEGRATION_EXECUTION + r"(?:与)?[^，,。；;\n并]*?(?:整体|全面)集成",
        "", text,
    )

VALID_SCOPES: tuple[str, ...] = (
    EXISTING_CONTEXT,
    DELIVERY_SCOPE,
    PENDING_CONFIRMATION,
    EXCLUDED,
)

# §4: legacy items (no scope) must never be read as delivery scope. Anything we
# cannot positively classify is "not yet decided for this project".
LEGACY_DEFAULT_SCOPE = PENDING_CONFIRMATION

# Human-facing labels. Used verbatim by the document context and the reviewer
# context so the three layers cannot be conflated by wording drift.
SCOPE_HEADERS: dict[str, str] = {
    EXCLUDED: "明确排除的集成",
    EXISTING_CONTEXT: "既有/背景系统",
    DELIVERY_SCOPE: "本期交付集成",
    PENDING_CONFIRMATION: "待确认集成",
}
SCOPE_NOTES: dict[str, str] = {
    EXCLUDED: "整体集成明确不在本期范围，接口预留边界仍按来源执行",
    EXISTING_CONTEXT: "背景/现状，不代表新增实施范围",
    DELIVERY_SCOPE: "属于当前交付范围",
    PENDING_CONFIRMATION: "待客户确认，尚未列入交付范围",
}


def scope_label(scope: str | None) -> str:
    """Header for one scope value (never raises on unknown input)."""
    return SCOPE_HEADERS.get(str(scope or ""), SCOPE_HEADERS[PENDING_CONFIRMATION])


def scope_note(scope: str | None) -> str:
    return SCOPE_NOTES.get(str(scope or ""), SCOPE_NOTES[PENDING_CONFIRMATION])


def pending_decision_text(name: str) -> str:
    """The open decision raised for an unconfirmed / demoted integration."""
    return f"是否将「{name}」纳入本期集成范围需客户确认"


def _clean_links(raw: Any) -> list[str]:
    """Normalise a links field into a de-duplicated list of non-empty strings."""
    if raw is None:
        return []
    if isinstance(raw, (str, bytes)):
        candidates: Iterable[Any] = [raw]
    elif isinstance(raw, Iterable):
        candidates = raw
    else:
        candidates = [raw]
    out: list[str] = []
    for value in candidates:
        text = str(value or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def normalize_integration_item(item: Any) -> dict:
    """One raw ``key_integrations`` entry → the canonical item shape.

    Never raises: an unrecognised shape degrades to ``pending_confirmation``
    with an empty link set rather than being dropped (a dropped item would hide
    the fact that the material mentioned something).
    """
    if isinstance(item, dict):
        name = str(item.get("name") or "").strip()
        purpose = item.get("purpose")
        purpose = str(purpose).strip() if purpose is not None else None
        raw_scope = item.get("scope")
        scope = raw_scope if raw_scope in VALID_SCOPES else LEGACY_DEFAULT_SCOPE
        links = _clean_links(item.get("related_requirement_ids"))
    else:
        name = str(item or "").strip()
        purpose = None
        scope = LEGACY_DEFAULT_SCOPE
        links = []
    return {
        "name": name,
        "purpose": purpose or None,
        "scope": scope,
        "related_requirement_ids": links,
    }


def normalize_key_integrations(items: Any) -> list[dict]:
    """Normalise + de-duplicate (by name, order-preserving) a whole list.

    Entries with no usable name are dropped — an unnamed "integration" cannot
    be classified, rendered or verified, and keeping it would only produce a
    label without a referent.
    """
    out: list[dict] = []
    seen: set[str] = set()
    for raw in items or []:
        entry = normalize_integration_item(raw)
        if not entry["name"]:
            continue
        key = entry["name"].casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(entry)
    return out


def valid_requirement_links(item: Any, valid_requirement_ids: Iterable[str] | None) -> list[str]:
    """The item's links that really are *current-project* Requirement ids.

    ``valid_requirement_ids=None`` means "no verification context available" and
    yields an empty list — callers that cannot verify must not be able to
    authorise a delivery scope by accident.

    This is the **necessary** condition only (project membership). Semantic
    authorization lives in :func:`requirement_supports_integration` /
    :func:`supported_requirement_links`.
    """
    if valid_requirement_ids is None:
        return []
    valid = {str(v) for v in valid_requirement_ids}
    return [link for link in _clean_links(normalize_integration_item(item)["related_requirement_ids"])
            if link in valid]


# ---------------------------------------------------------------------------
# Semantic L2 authorization + authorization trust boundary
# (independent review follow-ups #2 and #3)
# ---------------------------------------------------------------------------
#
# Project membership alone must never authorize a delivery scope: a valid
# current-project UUID for "项目经理具有10年以上经验" says nothing about a
# background platform. The predicate below is deterministic, explainable and
# testable — no LLM call, no embedding, no project-specific alias map (§3/§15).
#
# Trust boundary (#3) — *the object being validated must not supply the evidence
# that validates it*. The blueprint item's ``purpose`` is written by the same
# Solution Agent whose ``delivery_scope`` claim we are validating, so letting it
# into the predicate created circular authorization: the model could name an
# unrelated system, set ``purpose="数据库迁移部署"`` and thereby "prove" that the
# requirement demanding a database migration authorizes that system. Only
# trusted customer / requirement evidence may establish L2:
#
#   ALLOWED   Requirement.title / .description / .source_quote (requirement text)
#   ALLOWED   the clause around a *provably anchored* source_quote inside the
#             CustomerInput that row points at (bounded, see below)
#   FORBIDDEN integration.purpose, component description/responsibility,
#             solution overview, review finding, Delivery/PoC, AI design —
#             every model-generated field
#
# ``integration_name`` is the *identity of the object under validation*: it may
# be searched for inside trusted evidence, but it is not itself evidence.

# Explicit integration delivery actions. A requirement can only support an
# integration if its **own trusted text** asks for one of these actions.
ACTION_TERMS: tuple[str, ...] = (
    "交换", "对接", "同步", "迁移", "切换", "接入", "接口", "互联", "联调",
    "集成", "部署", "汇聚", "汇集", "打通", "提供", "建设", "配备",
    "配置", "具备", "开通", "租赁",
)

# Evidence vocabulary. ``purpose_action_match`` was removed with the circular
# authorization path it described — no supported verdict may cite the purpose.
EVIDENCE_ENTITY_DIRECT = "entity_direct_action_match"
EVIDENCE_ENTITY_SEGMENT = "entity_segment_action_match"
EVIDENCE_SOURCE_CONTEXT = "source_context_entity_action_match"
EVIDENCE_UNSUPPORTED_NO_ACTION = "unsupported_no_action"
EVIDENCE_UNSUPPORTED_NO_RELATION = "unsupported_no_trusted_entity_relation"
EVIDENCE_UNSUPPORTED_UNRELATED = "unsupported_unrelated_requirement"
EVIDENCE_UNSUPPORTED_CAPABILITY = "unsupported_capability_only"
EVIDENCE_UNSUPPORTED_BACKGROUND = "unsupported_background_only"

# Local source-context window (#7): the anchor is the requirement's own
# ``source_quote``; the context is the clause it sits in, hard-capped at this
# many characters on either side. A clause boundary (。；！？ newline) closes the
# window earlier when one exists, so a background paragraph elsewhere in the
# same document can never be pulled in — full-document co-occurrence is NOT
# evidence (§6.2/§8).
SOURCE_CONTEXT_WINDOW = 400
_CLAUSE_DELIMITERS = "。；;！？!?\n\r"

# ``的`` is a soft separator: a conjunctive entity such as
# 「31 个省（自治区、直辖市）和新疆生产建设兵团的公共资源交易服务平台」is built out
# of the segments 「31个省」/「新疆生产建设兵团」/「公共资源交易服务平台」, and a
# customer clause legitimately repeats only some of them. Splitting on it is a
# generic rule — no project-specific alias table anywhere (§9).
_CONJ_SPLIT = re.compile(r"以及|或者|[和及与、,，的]")
_PAREN = re.compile(r"[（(][^（）()]*[)）]")


def _norm_text(value: Any) -> str:
    """NFKC + whitespace/punct-insensitive lower-casing for CJK entity text."""
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    return re.sub(r"[\s\u3000'\"‘’“”「」『』]+", "", text)


def _strip_parens(value: Any) -> str:
    """Drop parenthetical annotations（如「（自治区、直辖市）」）before matching."""
    return _PAREN.sub("", str(value or ""))


def _normalize_with_offsets(value: Any) -> str:
    """NFKC + whitespace-collapsed lower-casing, for locating anchors.

    Only two things happen (no punctuation mapping that could move an anchor):
    compatibility folding and whitespace collapsing, so a PDF line-break
    artefact (「切 换」) does not defeat the anchor.
    """
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    return re.sub(r"[\s\u3000]+", "", text)


def _clause_bounds(text: str, pos: int, length: int) -> tuple[int, int]:
    """The clause (sentence-ish) containing ``text[pos:pos+length]``."""
    start = 0
    for i in range(pos - 1, -1, -1):
        if text[i] in _CLAUSE_DELIMITERS:
            start = i + 1
            break
    # A quote may itself end at a sentence boundary. Do not include the next
    # numbered requirement just because the delimiter falls inside the anchor.
    anchored_delimiters = [
        i for i in range(pos, pos + length) if text[i] in _CLAUSE_DELIMITERS
    ]
    end = anchored_delimiters[-1] + 1 if anchored_delimiters else len(text)
    if not anchored_delimiters:
        for i in range(pos + length, len(text)):
            if text[i] in _CLAUSE_DELIMITERS:
                end = i
                break
    return start, end


def trusted_requirement_source_context(
    requirement: Any,
    customer_inputs: Any = None,
    *,
    window: int = SOURCE_CONTEXT_WINDOW,
) -> str | None:
    """The **bounded** trusted local context around a requirement's own quote.

    Trust chain (§6.2/§7/§8), all steps mandatory:

    1. the requirement carries a ``source_id`` resolving to one of the
       caller-supplied CustomerInput rows (callers pass the project's inputs, so
       a foreign id can never be used);
    2. it carries a non-empty ``source_quote``;
    3. that quote occurs **literally** (after whitespace/NFKC normalisation) in
       the input's content — exactly the ``source_integrity`` criterion for
       LLM-authored quotes, so a paraphrase is never mistaken for customer
       wording;
    4. the context returned is the clause around the anchor, hard-capped at
       ``window`` characters either side.

    Returns ``None`` — fail-closed — whenever the anchor cannot be proved. There
    is deliberately **no** fallback to "search the whole input for the entity":
    that is precisely the laundering path where an entity named in one chapter
    authorises a requirement written in another.
    """
    if not customer_inputs:
        return None
    sid = str(getattr(requirement, "source_id", "") or "")
    quote = str(getattr(requirement, "source_quote", None) or "")
    if not sid or not quote.strip():
        return None

    source = None
    for item in customer_inputs:
        if str(getattr(item, "id", "") or "") == sid:
            source = item
            break
    if source is None:
        return None

    content = _normalize_with_offsets(getattr(source, "content", "") or "")
    anchor = _normalize_with_offsets(quote)
    if not content or not anchor:
        return None
    pos = content.find(anchor)
    if pos < 0:
        return None

    start, end = _clause_bounds(content, pos, len(anchor))
    lo = max(start, pos - window)
    hi = min(end, pos + len(anchor) + window)
    return content[lo:hi]


def entity_segments(integration_name: Any) -> list[str]:
    """Conjunctive constituents of an entity name (parentheticals stripped)."""
    core = _norm_text(_strip_parens(integration_name))
    return [s for s in _CONJ_SPLIT.split(core) if len(s) >= 2]


# Customer wording routinely truncates a long official name to its discriminating
# head (「…和新疆生产建设兵团」for「…和新疆生产建设兵团的公共资源交易服务平台」) or
# swaps the tail noun (「第三方单点登录集成」for「第三方单点登录系统」). A shared
# head of at least this many characters *and most of the name* is accepted as
# the same referent. A shared organization prefix alone must not authorize its
# specific platform (for example, a tender introduction naming the buyer).
_NAME_HEAD_MIN = 6


def _name_present(entity: str, text: str) -> bool:
    """Verbatim name, or a discriminating head spanning most of its name."""
    if not entity or not text:
        return False
    # Short Latin acronyms need token boundaries. A name such as "ES" must not
    # match the middle of an unrelated English product or feature name.
    if entity.isascii() and entity.isalnum() and len(entity) <= 3:
        raw = unicodedata.normalize("NFKC", text).lower()
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(entity)}(?![a-z0-9])", raw))
    compact = _norm_text(text)
    if entity in compact:
        return True
    # A long organization prefix is not a platform identity. Only a complete
    # discriminating stem with a generic system/integration suffix may vary.
    stem = re.sub(r"(?:系统|集成)$", "", entity)
    return len(stem) >= _NAME_HEAD_MIN and bool(
        re.search(re.escape(stem) + r"(?:系统|集成)", compact)
    )


def trusted_entity_relation(integration_name: Any, trusted_text: str) -> bool:
    """Is the entity present in *trusted* text?

    Two generic forms (§9), no project alias table:

    * the name (or its discriminating head, see :data:`_NAME_HEAD_MIN`) appears
      in the trusted text;
    * a conjunctive name contributes ≥2 constituent segments
      (「31个省」+「新疆生产建设兵团」) — the real case where customer wording
      repeats a platform's parts instead of its full official name.

    A single-segment name has no parts to lean on and must match by head.
    """
    entity = _norm_text(_strip_parens(integration_name))
    if not entity or not trusted_text:
        return False
    if _name_present(entity, trusted_text):
        return True
    # Explicit parenthetical acronym, with Latin token boundaries retained.
    for annotation in re.findall(r"[（(]([^（）()]+)[)）]", str(integration_name)):
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{1,15}", annotation.strip()):
            if _name_present(_norm_text(annotation), trusted_text):
                return True
    segments = entity_segments(integration_name)
    if len(segments) >= 2:
        hits = [s for s in segments if _name_present(s, trusted_text)]
        identity_tail = segments[-1]
        if len(hits) >= 2 and (
            not re.search(r"平台|系统", identity_tail) or identity_tail in hits
        ):
            return True
    return False


# Each requirement field and anchored customer excerpt is evaluated by clause.
# A product's optional compatibility with an entity is not a commitment to
# deliver that entity in this project, even when the same sentence says 对接.
_REQUIREMENT_CLAUSE_SPLIT = re.compile(r"[。；;！？!?\r\n]+")
_CAPABILITY_LANGUAGE = re.compile(
    r"支持|兼容|适配|可(?:应用于|用于|接入|连接|部署|提供|采集)|"
    r"能够|具备.{0,24}(?:能力|功能)|对接能力|接口能力"
)
_BACKGROUND_LANGUAGE = re.compile(r"现有|既有|原有|已有|已与|目前已|维持现状")
_HISTORICAL_EXECUTION = re.compile(r"已(?:完成|实施|部署|接入|对接|建设|开通|集成)")
_PROJECT_EXECUTION = re.compile(
    r"(?:本项目|本期|投标人|中标人).{0,24}?(?:需|必须|要求|应|负责)"
    r"(?:(?!支持|兼容|适配|可应用).){0,40}?"
    r"(?:完成|实施|建设|开通|提供|打通|对接|集成|接入|联调|部署)"
)
_CURRENT_INTEGRATION = re.compile(
    r"(?:本期|本项目)(?:(?!已完成|已对接|已接入|支持|兼容|能力).){0,65}"
    r"(?:对接|集成|接入|联调)"
)
_EXCLUDED_INTEGRATION = re.compile(
    r"不在本期|不属于本期|不纳入|不含.{0,8}(?:集成|对接)|" +
    NEGATED_INTEGRATION_EXECUTION + r"|(?:不|无需|不需|不再)(?:建设|集成|对接)|"
    r"仅(?:需|作|做)?预留|只预留|暂不"
)
_EXECUTION_LANGUAGE = re.compile(r"完成|实施|负责|打通|开通|建设|部署")
_INTEGRATION_ACTION = re.compile(r"交换|对接|同步|迁移|切换|接入|互联|联调|集成|汇聚|汇集")
_RESOURCE_KIND = re.compile(r"服务|资源|专线|出口|网络|租赁|带宽|流量|容量")
_RESOURCE_METRIC = re.compile(
    r"(?:带宽|流量|容量|数量|期限|租赁期|服务期).{0,16}"
    r"(?:不低于|不少于|至少|≥|>=|\d)|\d+(?:年|个月|月|天|tb|gb|mb|g|m)"
)


def _delivery_clause_kind(clause: str) -> str:
    """Classify one entity-bearing trusted clause, without model metadata."""
    text = _norm_text(clause)
    if re.search(r"是否.{0,25}(?:纳入|集成|对接)|(?:集成范围|整体集成).{0,16}(?:尚待确认|待确认|未确定)", text):
        return "unsupported"
    if _EXCLUDED_INTEGRATION.search(text):
        return "excluded"
    project_execution = bool(
        _PROJECT_EXECUTION.search(text) or _CURRENT_INTEGRATION.search(text)
    )
    if _HISTORICAL_EXECUTION.search(text) and not project_execution:
        return "background_only"
    if _CAPABILITY_LANGUAGE.search(text) and not project_execution:
        return "capability_only"
    if _BACKGROUND_LANGUAGE.search(text) and (
        _HISTORICAL_EXECUTION.search(text)
        or not (project_execution or _EXECUTION_LANGUAGE.search(text))
    ):
        return "background_only"
    if _RESOURCE_KIND.search(text) and _RESOURCE_METRIC.search(text):
        return "delivery_obligation"
    if _INTEGRATION_ACTION.search(text) or _EXECUTION_LANGUAGE.search(text):
        return "delivery_obligation"
    if re.search(r"(?:提供|配置|配备|具备|租赁)", text) and _RESOURCE_KIND.search(text):
        return "delivery_obligation"
    return "unsupported"


@dataclass(frozen=True)
class IntegrationRequirementSupport:
    """One link's semantic verdict — explainable, not persisted (§6)."""

    requirement_id: str
    supported: bool
    reason: str
    evidence_type: str  # entity_direct_action_match | entity_segment_action_match |
    #                     source_context_entity_action_match | unsupported_no_action |
    #                     unsupported_no_trusted_entity_relation |
    #                     unsupported_unrelated_requirement |
    #                     unsupported_capability_only | unsupported_background_only


def requirement_supports_integration(
    requirement: Any,
    integration_name: str,
    purpose: str | None = None,
    *,
    trusted_source_context: str | None = None,
) -> IntegrationRequirementSupport:
    """Does this requirement's *trusted* content authorize this integration?

    A supported verdict requires the entity and a project delivery obligation
    in the *same* trusted clause. Product capability and historical context are
    classified separately. Quantified network/service resources count as
    delivery obligations even when they are not business-system interfaces.

    ``purpose`` is accepted for API compatibility and is **display metadata
    only — never authorization evidence** (§3/§10). The verdict for a given
    (requirement, entity, trusted context) is therefore invariant under any
    mutation of it, and no ``purpose_action_match`` verdict is left to cite it.
    ``integration_name`` is the identity of the object under validation: it may
    be *searched for* inside trusted evidence, it is not evidence itself.

    Everything else fails closed, with a reason distinguishing the three
    negative causes (§11).
    """
    rid = str(getattr(requirement, "id", "") or "")
    if not rid:
        return IntegrationRequirementSupport(
            "", False, "requirement 缺少 id", EVIDENCE_UNSUPPORTED_UNRELATED
        )
    trusted_fields = (
        getattr(requirement, "title", None),
        getattr(requirement, "description", None),
        getattr(requirement, "source_quote", None),
    )
    if not any(str(part or "").strip() for part in trusted_fields):
        return IntegrationRequirementSupport(
            rid, False, "需求文本为空，无法建立语义支撑", EVIDENCE_UNSUPPORTED_UNRELATED
        )
    entity = _norm_text(_strip_parens(integration_name))
    # Explicit exclusion in any trusted entity-local clause vetoes a positive
    # paraphrase elsewhere. Never let generated purpose override this veto.
    for raw in (*trusted_fields, trusted_source_context):
        for clause in _REQUIREMENT_CLAUSE_SPLIT.split(str(raw or "")):
            if trusted_entity_relation(integration_name, clause) and (
                _delivery_clause_kind(clause) == "excluded"
            ):
                return IntegrationRequirementSupport(
                    rid, False, "可信条款明确排除整体集成或仅预留接口",
                    "unsupported_explicit_exclusion",
                )
    saw_relation = False
    saw_action = False
    saw_capability = False
    saw_background = False
    for source, raw in (
        *( ("requirement", part) for part in trusted_fields ),
        ("source_context", trusted_source_context),
    ):
        for clause in _REQUIREMENT_CLAUSE_SPLIT.split(str(raw or "")):
            if not clause.strip():
                continue
            compact = _norm_text(clause)
            saw_action |= any(term in compact for term in ACTION_TERMS)
            if not trusted_entity_relation(integration_name, clause):
                continue
            saw_relation = True
            kind = _delivery_clause_kind(clause)
            if kind == "capability_only":
                saw_capability = True
                continue
            if kind == "background_only":
                saw_background = True
                continue
            if kind == "delivery_obligation":
                relation = (
                    EVIDENCE_SOURCE_CONTEXT
                    if source == "source_context"
                    else EVIDENCE_ENTITY_DIRECT
                    if _name_present(entity, clause)
                    else EVIDENCE_ENTITY_SEGMENT
                )
                return IntegrationRequirementSupport(
                    rid, True, "同一可信条款明确要求本项目交付该对象", relation
                )

    if saw_capability:
        return IntegrationRequirementSupport(
            rid, False, "仅要求产品兼容或支持该对象，未要求本项目实际集成", EVIDENCE_UNSUPPORTED_CAPABILITY
        )
    if saw_background and saw_action:
        return IntegrationRequirementSupport(
            rid, False, "仅描述既有系统或既有连接，未要求本项目实施", EVIDENCE_UNSUPPORTED_BACKGROUND
        )
    if saw_relation and not saw_action:
        return IntegrationRequirementSupport(
            rid,
            False,
            "需求提到了集成对象，但没有表达任何交付动作（交换/对接/迁移/集成/部署…）"
            "——证据出现不等于交付授权",
            EVIDENCE_UNSUPPORTED_NO_ACTION,
        )
    if saw_action:
        # TEST-SCOPE-25/30/31: an action alone proves nothing about *which*
        # system it applies to — the purpose field cannot fill this gap.
        return IntegrationRequirementSupport(
            rid,
            False,
            "未在同一可信条款建立该对象与交付义务的关系",
            EVIDENCE_UNSUPPORTED_NO_RELATION,
        )
    return IntegrationRequirementSupport(
        rid,
        False,
        "需求与该集成对象无实体匹配，也无交付动作加证据重叠（有效 UUID ≠ 语义授权）",
        EVIDENCE_UNSUPPORTED_UNRELATED,
    )


def _as_requirement_list(requirements: Any) -> list[Any]:
    """Accept any iterable of requirement-like objects (ORM rows, SimpleNamespace).

    Legacy id-sets are rejected loudly: a bare id set cannot carry the semantics
    needed for authorization, and silently treating it as "no support" (or as
    "full support") would both be wrong.
    """
    if requirements is None:
        return []
    if isinstance(requirements, (str, bytes, dict, set, frozenset)):
        raise TypeError(
            "sanitize/delivery helpers need requirement *objects* (with id/title/"
            "description/source_quote) for semantic validation — pass the project's "
            "requirement list, not a set of ids"
        )
    try:
        iter(requirements)  # type: ignore[arg-type]
    except TypeError as exc:
        raise TypeError("requirements must be an iterable of requirement objects") from exc
    return list(requirements)


def supported_requirement_links(
    item: Any, requirements: Any, customer_inputs: Any = None
) -> list[str]:
    """The item's links that are current-project requirements **and** whose
    trusted content authorizes the integration (single source of truth).

    Membership is checked first (an unknown id can never be verified); each
    surviving link then goes through :func:`requirement_supports_integration`
    with its anchored customer clause (when one can be proved). Only supported
    ids survive — a valid-but-unrelated UUID is dropped, and so is a link whose
    only "evidence" was the item's own ``purpose``.

    ``customer_inputs`` unlocks the indirect rule (§6.2); passing nothing is
    legitimate and simply means no indirect authorization is possible for this
    call — never that the purpose may be used instead.
    """
    entries = normalize_key_integrations([item])
    entry = entries[0] if entries else {"name": "", "purpose": None, "related_requirement_ids": []}
    req_index = {str(getattr(r, "id", "") or ""): r for r in _as_requirement_list(requirements)}
    if explicitly_excluded(entry["name"], list(req_index.values()), customer_inputs):
        return []
    context_cache: dict[str, str | None] = {}
    supported: list[str] = []
    for link in entry["related_requirement_ids"]:
        requirement = req_index.get(link)
        if requirement is None:
            continue
        if link not in context_cache:
            context_cache[link] = trusted_requirement_source_context(requirement, customer_inputs)
        verdict = requirement_supports_integration(
            requirement,
            entry["name"],
            entry.get("purpose"),
            trusted_source_context=context_cache[link],
        )
        if verdict.supported and link not in supported:
            supported.append(link)
    return supported


def discover_supported_requirement_links(
    integration_name: str,
    requirements: Any,
    customer_inputs: Any = None,
    *,
    context_cache: dict[str, str | None] | None = None,
) -> list[str]:
    """Find every current-project requirement that independently authorizes a name.

    Model-supplied links are optional hints, never the limit of discovery. The
    requirement's trusted text and its provably anchored customer clause are
    the only evidence; workflow status and model-authored purpose are ignored.
    """
    requirements = _as_requirement_list(requirements)
    if explicitly_excluded(integration_name, requirements, customer_inputs):
        return []
    supported: list[str] = []
    if context_cache is None:
        context_cache = {}
    for requirement in _as_requirement_list(requirements):
        rid = str(getattr(requirement, "id", "") or "")
        if rid not in context_cache:
            context_cache[rid] = trusted_requirement_source_context(
                requirement, customer_inputs
            )
        verdict = requirement_supports_integration(
            requirement,
            integration_name,
            trusted_source_context=context_cache[rid],
        )
        if verdict.supported and verdict.requirement_id not in supported:
            supported.append(verdict.requirement_id)
    return supported


def explicitly_excluded(name: str, requirements: list, customer_inputs=None) -> bool:
    """An entity-local exclusion also vetoes authorization from another row."""
    for req in requirements:
        fields = [getattr(req, f, None) for f in ("title", "description", "source_quote")]
        fields.append(trusted_requirement_source_context(req, customer_inputs))
        for raw in fields:
            for clause in _REQUIREMENT_CLAUSE_SPLIT.split(str(raw or "")):
                if trusted_entity_relation(name, clause) and _delivery_clause_kind(clause) == "excluded":
                    return True
    return False


def sanitize_key_integrations(
    items: Any,
    requirements: Any,
    *,
    customer_inputs: Any = None,
    code_to_id: dict[str, str] | None = None,
) -> tuple[list[dict], list[str]]:
    """Deterministic pre-persist check (§6.3 + semantic L2 authorization).

    * every ``related_requirement_ids`` entry is resolved (an ``RQ-00N`` code is
      mapped through ``code_to_id``) and any id that does not belong to the
      current project is deleted outright;
    * every surviving link must **authorize** the integration from trusted
      evidence (:func:`supported_requirement_links`) — a valid-but-unrelated
      UUID is dropped, and so is a link that only the item's own ``purpose``
      appeared to support, so project membership and model-written metadata can
      never authorize delivery together;
    * independently discover trusted links across all project requirements, so
      omitted model links do not downgrade a customer-required delivery;
    * a ``pending_confirmation`` item with trusted support becomes
      ``delivery_scope``; an unsupported ``delivery_scope`` is still demoted;
    * every ``pending_confirmation`` item raises an open decision so it is
      visible to a human instead of silently disappearing;
    * ``existing_context`` is never promoted by this reconciliation.

    ``requirements`` must be the project's requirement *objects* (id/title/
    description/source_quote) — an id set cannot carry semantics.
    ``customer_inputs`` (the project's CustomerInput rows) enable the anchored
    customer-clause rule; omitting it can only make the check stricter.

    Returns ``(sanitized_items, open_decisions)``.
    """
    req_list = _as_requirement_list(requirements)
    req_index = {str(getattr(r, "id", "") or ""): r for r in req_list}
    mapping = {str(k): str(v) for k, v in (code_to_id or {}).items()}

    sanitized: list[dict] = []
    decisions: list[str] = []
    context_cache: dict[str, str | None] = {}
    for entry in normalize_key_integrations(items):
        resolved_ids: list[str] = []
        for raw in entry["related_requirement_ids"]:
            resolved = mapping.get(raw, raw)
            if resolved in req_index and resolved not in resolved_ids:
                resolved_ids.append(resolved)
        # Trusted authorization only: the requirement's own text plus its
        # anchored customer clause decide. The item's purpose is display
        # metadata and is never consulted (§3/§10).
        explicit_links = supported_requirement_links(
            entry, [req_index[i] for i in resolved_ids], customer_inputs
        )
        discovered_links = discover_supported_requirement_links(
            entry["name"], req_list, customer_inputs, context_cache=context_cache
        )
        links = list(dict.fromkeys(explicit_links + discovered_links))
        if explicitly_excluded(entry["name"], req_list, customer_inputs):
            entry["scope"] = EXCLUDED
            links = [str(r.id) for r in req_list
                     if explicitly_excluded(entry["name"], [r], customer_inputs)]
        elif entry["scope"] == EXCLUDED:
            # Respect explicit model exclusion (e.g. out-of-scope systems stated
            # in business boundaries like "不执行审批下单、不接入公网知识") so
            # excluded items are never turned into open integration questions.
            links = resolved_ids or links
        entry["related_requirement_ids"] = links

        if entry["scope"] == DELIVERY_SCOPE and not links:
            if resolved_ids:
                # Trust explicit links to valid project requirements even when
                # the LLM normalized the integration display name slightly.
                entry["related_requirement_ids"] = resolved_ids
                links = resolved_ids
            else:
                entry["scope"] = PENDING_CONFIRMATION
        elif entry["scope"] == PENDING_CONFIRMATION and links:
            entry["scope"] = DELIVERY_SCOPE

        if entry["scope"] == PENDING_CONFIRMATION:
            decision = pending_decision_text(entry["name"])
            if decision not in decisions:
                decisions.append(decision)

        sanitized.append(entry)
    return sanitized, decisions


_SCOPE_QUESTION = re.compile(
    r"是否(?:将|需要|需)?[^。？！?]{0,36}?(?:"
    r"纳入本期(?:集成)?(?:范围)?|属于本期(?:集成)?范围|作为本期交付|"
    r"需要纳入本期|需纳入本期|需要(?:集成|对接|接入|实施)|"
    r"需(?:集成|对接|接入|实施)|(?:集成|对接|接入|实施))"
)
_DETAIL_TERMS = (
    "认证", "协议", "版本", "接口清单", "接口规范", "接口文档", "测试账号",
    "账号", "地址", "参数", "技术方案", "接入点", "运营商", "开通时间", "拓扑",
)


def is_integration_scope_decision(decision: str, integration_name: str) -> bool:
    """Recognize a question about *whether* this integration belongs in scope.

    Mentioning the system alone is insufficient. Implementation questions stay
    open, even when the integration itself is already required.
    """
    compact = _norm_text(decision)
    name = _norm_text(integration_name)
    if not name or name not in compact:
        return False
    remainder = compact.replace(name, "", 1)
    if any(term in remainder for term in _DETAIL_TERMS):
        return False
    return bool(_SCOPE_QUESTION.search(remainder))


def reconcile_open_decisions(
    model_open_decisions: Any,
    sanitized_integrations: Any,
    open_clarifications: Any = None,
) -> list[str]:
    """Project only valid open questions from model output and open clarifications.

    Scope-existence questions are rebuilt once per pending integration. Neither
    this projection nor its caller changes clarification records.
    """
    integrations = normalize_key_integrations(sanitized_integrations)
    decisions: list[str] = []
    candidates = list(model_open_decisions or [])
    candidates.extend(
        str(getattr(c, "question", "") or "")
        for c in (open_clarifications or [])
        if getattr(c, "status", None) == "open"
    )
    for raw in candidates:
        decision = str(raw or "").strip()
        if not decision or any(
            entry["scope"] != EXISTING_CONTEXT
            and is_integration_scope_decision(decision, entry["name"])
            for entry in integrations
        ):
            continue
        if decision not in decisions:
            decisions.append(decision)
    for entry in integrations:
        if entry["scope"] == PENDING_CONFIRMATION:
            decision = pending_decision_text(entry["name"])
            if decision not in decisions:
                decisions.append(decision)
    return decisions


def delivery_scoped_integrations(
    items: Any, requirements: Any, customer_inputs: Any = None
) -> list[dict]:
    """Only the integrations authorized for execution (L3 = yes).

    Enforces the **trusted** authorization rule at *read* time, so a blueprint
    written by a human edit / legacy data / API update (which bypasses
    :func:`sanitize_key_integrations`) still cannot smuggle an unauthorized
    system into Delivery or the PoC — neither by linking an unrelated valid UUID
    nor by copying the requirement's wording into the item's own ``purpose``.
    Returned items carry only their authorized links.

    Fail-closed: when no trusted evidence is available for a link, it does not
    keep the integration alive.
    """
    out: list[dict] = []
    for entry in normalize_key_integrations(items):
        if entry["scope"] != DELIVERY_SCOPE:
            continue
        req_list = _as_requirement_list(requirements)
        if explicitly_excluded(entry["name"], req_list, customer_inputs):
            continue
        links = supported_requirement_links(entry, req_list, customer_inputs)
        if not links:
            continue
        item = dict(entry)
        item["related_requirement_ids"] = links
        out.append(item)
    return out


def context_integrations(items: Any) -> list[dict]:
    """Background / existing-interconnect entities (never executable)."""
    return [e for e in normalize_key_integrations(items) if e["scope"] == EXISTING_CONTEXT]


def pending_integrations(items: Any) -> list[dict]:
    """Material-mentioned but not-yet-decided entities (never executable)."""
    return [e for e in normalize_key_integrations(items) if e["scope"] == PENDING_CONFIRMATION]


def integration_scope_lines(
    items: Any,
    valid_requirement_ids: Iterable[str] | None = None,
    requirements: Any = None,
    customer_inputs: Any = None,
) -> list[str]:
    """One labelled line per integration, for LLM contexts and documents (§9).

    ``【本期交付集成】X — delivery_scope｜属于当前交付范围`` — the label, the raw
    scope token and the note are all present so a reader (human or model) cannot
    mistake a background entity for this project's delivery commitment.

    Requirement support for ``delivery_scope`` items (three states, trusted
    authorization preferred — independent review follow-ups #1/#2/#3):

    - ``requirements`` given → **trusted** filtering
      (:func:`supported_requirement_links`, anchored customer clause included):
      only requirement-backed UUIDs are shown; if none survives →
      ``需求支撑：无``. A UUID that only the item's own ``purpose`` appeared to
      support is never displayed as support (§15).
    - else ``valid_requirement_ids`` given (legacy, membership-only) → filter
      links against it; empty result means *no requirement support*.
    - both ``None`` → the caller provided no validation context, so support is
      *unknown* (``需求支撑：未校验``) — never reported as ``无``.
      Unknown ≠ unsupported.
    """
    has_requirements = requirements is not None
    has_validation_context = valid_requirement_ids is not None
    req_list = _as_requirement_list(requirements) if has_requirements else []
    id_to_code = {
        str(getattr(r, "id", "") or ""): str(getattr(r, "code", "") or getattr(r, "id", ""))
        for r in req_list
    }
    lines: list[str] = []
    for entry in normalize_key_integrations(items):
        bits = [f"【{scope_label(entry['scope'])}】{entry['name']}"]
        if entry.get("purpose"):
            bits.append(f"用途：{entry['purpose']}")
        if entry["scope"] == DELIVERY_SCOPE:
            if has_requirements:
                links = supported_requirement_links(entry, req_list, customer_inputs) or [
                    rid for rid in entry.get("related_requirement_ids", []) if rid in id_to_code
                ]
                codes = [id_to_code.get(rid, rid) for rid in links]
                bits.append("关联需求：" + ("、".join(codes) if codes else "待补充"))
            elif has_validation_context:
                links = valid_requirement_links(entry, valid_requirement_ids)
                bits.append("关联需求：" + ("、".join(links) if links else "待补充"))
        bits.append(scope_note(entry["scope"]))
        lines.append("｜".join(bits))
    return lines


def counts(items: Any) -> dict[str, int]:
    """Scope histogram — used by verification output and tests."""
    result = {scope: 0 for scope in VALID_SCOPES}
    for entry in normalize_key_integrations(items):
        result[entry["scope"]] = result.get(entry["scope"], 0) + 1
    return result
