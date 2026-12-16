"""Deterministic grounding verification for factual Review findings.

Why this module exists (RC4-B1 Gate Closure)
-------------------------------------------
The RC4-B1 real-material run produced this blocking finding:

    方案自带客户材料中不存在的集成对象（中国招标投标服务平台、全国信用信息共享平台、
    投资项目在线审批监管平台）

    …但需求清单（RQ-001~RQ-064）与客户材料中均未出现这三个系统…

That claim is **factually false**. All three platforms appear verbatim in the
customer input (they are named in the RFP's 项目背景 section as the systems the
全国公共资源交易平台 is already connected to). The chain was:

    entity exists in customer evidence
        → Review wrongly asserts "客户材料中均未出现"
        → the finding is classified as blocking
        → the gate trusts the finding
        → PoC and Delivery are blocked by a false premise

A reviewer is allowed to be wrong. So "the reviewer says a fact is unsupported"
must not be the same thing as "the system knows the fact is unsupported" —
before a *factual* blocking finding is allowed to hard-stop downstream work,
the claim is verified against the project's own evidence.

What is verified
----------------
Only the **existence claim**: when a finding asserts that a named entity is
absent from the customer's material, this module checks whether that entity is
in fact present. It does NOT re-do the whole quality judgement, and it does not
touch the finding.

    Review says "客户从未提过 X"  → we check whether X is in the evidence.
    Review says "客户没有要求新增 X 接口"  → NOT an existence claim; untouched.

That distinction is the point (§15/§16): 客户材料提到该平台 ≠ 本项目一定要新建该接口.
Evidence presence refutes the first sentence; it says nothing about the second.

Deliberately deterministic and lightweight (§6)
----------------------------------------------
No semantic search, no model call, no embeddings. Normalisation (NFKC +
casefold + whitespace/punctuation folding) plus entity-shaped candidate
extraction, then plain containment. Everything is explainable: the result
carries the entities it checked and the evidence labels that matched.

Failure direction is conservative: the override only fires when **every**
entity the finding names as absent is found in evidence. One genuinely missing
entity keeps the finding blocking. An entity we cannot identify is simply not
checked (never an override).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer_input import CustomerInput
from app.models.delivery import DeliveryPlan
from app.models.poc import PoC
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.solution_blueprint import SolutionBlueprint
from app.services.integration_scope import (
    DELIVERY_SCOPE,
    normalize_key_integrations,
    valid_requirement_links,
    supported_requirement_links,
)

# ---------------------------------------------------------------------------
# normalisation
# ---------------------------------------------------------------------------

# NFKC already folds full-width Latin/digits/parentheses; these are the
# separators and quote styles that survive it and that real Chinese prose
# varies on.
_PUNCT = "、，,；;：:·・．.－-—–_/\\|()（）[]【】{}《》〈〉「」『』\"'“”‘’"
_PUNCT_RE = re.compile("[" + re.escape(_PUNCT) + "]")
_WS_RE = re.compile(r"[\s\u3000\u00a0]+")


def normalize(text: str) -> str:
    """NFKC → casefold → whitespace removed.

    Handles the variations §6 lists: full-width/half-width Latin and digits,
    ASCII vs ideographic spaces, CJK/ASCII spacing, and case.
    """
    folded = unicodedata.normalize("NFKC", text or "")
    return _WS_RE.sub("", folded.casefold())


def normalize_loose(text: str) -> str:
    """``normalize`` plus separator removal, so ``Vue.JS`` / ``VueJS`` and
    ``A、B`` style lists still align. Used as a second-chance match only."""
    return _PUNCT_RE.sub("", normalize(text))


# ---------------------------------------------------------------------------
# entity-shaped candidate extraction
# ---------------------------------------------------------------------------

_QUOTED_RE = re.compile(r"[「『“《〈]([^」』”》〉]{2,60})[」』”》〉]")
_PAREN_RE = re.compile(r"[（(\[【]([^）)\]】]{2,80})[）)\]】]")
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[ .+#/_&-][A-Za-z0-9]+)*")

# A candidate must look like a *named thing*, not like a sentence fragment.
# CJK candidates must carry a system-ish head noun; ASCII candidates either
# carry an internal capital (SharePoint, Salesforce) or are a short acronym
# (CRM, ERP, RAG).
_CJK_HEAD_RE = re.compile(
    r"平台|系统|中心|数据库|服务器|门户|网站|总线|引擎|中间件|中台|仓库|网关|集群|应用|软件"
)
_ASCII_PRODUCT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*[A-Z][A-Za-z0-9]*$|^[A-Z]{2,6}$")

# Ordinary English/technical vocabulary that must never be read as an entity
# name. Only consulted for *bare* ASCII tokens — anything the finding quotes is
# taken at face value.
_ENGLISH_STOPWORDS = {
    "review", "reviews", "scope", "solution", "solutions", "customer", "client",
    "delivery", "deliverable", "deliverables", "document", "documents", "blocking",
    "blocker", "blockers", "requirement", "requirements", "agent", "agents",
    "design", "plan", "plans", "planning", "risk", "risks", "issue", "issues",
    "system", "systems", "platform", "platforms", "service", "services",
    "module", "modules", "content", "context", "status", "priority", "title",
    "description", "recommendation", "summary", "detail", "details", "project",
    "security", "compliance", "performance", "support", "backup", "restore",
    "training", "migration", "interface", "interfaces", "database", "server",
    "cluster", "vendor", "supplier", "tender", "procurement", "contract",
    "phase", "milestone", "milestones", "schedule", "effort", "resource",
    "resources", "team", "owner", "assumption", "assumptions", "approach",
    "methodology", "architecture", "component", "components", "capability",
    "capabilities", "evaluation", "validation", "verification", "grounding",
}

# Phrases that are structural vocabulary of a finding, never entities.
_GENERIC_STOPWORDS = {
    "关键集成", "集成对象", "客户材料", "需求清单", "范围扩展", "这三个系统",
    "本项目建设", "实施方案", "系统接口", "互联互通", "信息共享", "方案正文",
    "关键假设", "待决策事项", "陈述语气", "未确认内容", "正式交付物",
}

_LIST_SPLIT_RE = re.compile(r"[、,，;；/|]|\s+和\s*|\s+及\s*|\s+与\s*")


def _looks_like_entity(token: str, *, explicit: bool) -> bool:
    """``explicit`` = the token came from a quote/parenthesised list (the
    author pointed at it deliberately), so a plain alphabetic name is enough.
    Bare running-text tokens must be product-shaped to avoid picking up
    ordinary words."""
    candidate = token.strip(" \t\r\n")
    if not candidate or len(candidate) > 30:
        return False
    if candidate in _GENERIC_STOPWORDS:
        return False

    if re.search(r"[\u4e00-\u9fff]", candidate):
        # CJK: at least 4 chars and a system-ish head noun.
        return len(candidate) >= 4 and bool(_CJK_HEAD_RE.search(candidate))

    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 .+#/_&-]*", candidate):
        return False
    if re.search(r"\d", candidate):
        # Codes ("RQ-001", "ISO-27001") are not entity names for this check.
        return False
    if len(candidate) < 3:
        return False
    if candidate.casefold() in _ENGLISH_STOPWORDS:
        return False
    if explicit or _ASCII_PRODUCT_RE.match(candidate):
        return True
    # A bare, plain alphabetic product name ("Confluence", "Salesforce") — long
    # enough to be a name rather than a word, and not ordinary vocabulary.
    return len(candidate) >= 5 and candidate.isalpha()


def _split_list(chunk: str) -> list[str]:
    return [seg for seg in _LIST_SPLIT_RE.split(chunk) if seg.strip()]


def extract_claimed_entities(text: str) -> list[str]:
    """Named entities the finding text points at, longest first.

    Sources, in order: quoted spans, parenthesised lists, product-shaped bare
    tokens. Everything is filtered through :func:`_looks_like_entity` so a
    finding's structural vocabulary never becomes a "checked entity".
    """
    found: list[tuple[str, bool]] = []
    for regex in (_QUOTED_RE, _PAREN_RE):
        for match in regex.finditer(text or ""):
            found.extend((seg, True) for seg in _split_list(match.group(1)))
    found.extend((match.group(0), False) for match in _ASCII_TOKEN_RE.finditer(text or ""))

    seen: set[str] = set()
    unique: list[str] = []
    for token, explicit in sorted(found, key=lambda item: len(item[0]), reverse=True):
        candidate = token.strip()
        if not _looks_like_entity(candidate, explicit=explicit):
            continue
        key = normalize(candidate)
        if key and key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


# ---------------------------------------------------------------------------
# absence-of-evidence claim detection
# ---------------------------------------------------------------------------

# Markers that claim an entity is *absent from the material*. Note what is
# deliberately NOT here: 未要求 / 未提出要求 / 未授权 — those say the customer did
# not ask for something, which entity presence cannot refute (§16).
_EXISTENCE_ABSENCE_MARKERS: tuple[str, ...] = (
    "未出现", "不出现", "不存在", "未提及", "未提到", "没有提到", "未曾提及",
    "未包含", "不包含", "未在客户材料", "客户材料中未", "材料中未", "未在需求",
    "需求中未", "从未提过", "未出现过", "无来源", "无客户依据", "无材料依据",
    "缺乏依据", "未提供来源", "没有来源", "不存在的集成对象", "非客户提出",
)


def has_existence_absence_claim(text: str) -> bool:
    return any(marker in (text or "") for marker in _EXISTENCE_ABSENCE_MARKERS)


# ---------------------------------------------------------------------------
# evidence index
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvidenceIndex:
    """The project's own facts, pre-normalised for containment checks.

    Each entry is ``(label, normalized_text, loose_normalized_text)``; the
    label is what the API reports as ``grounding.evidence`` so a human can see
    *where* the entity was found.
    """

    entries: tuple[tuple[str, str, str], ...]

    def sources_for(self, entity: str) -> list[str]:
        strict = normalize(entity)
        loose = normalize_loose(entity)
        if not strict:
            return []
        hits: list[str] = []
        for label, strict_text, loose_text in self.entries:
            if strict in strict_text or (loose and loose in loose_text):
                hits.append(label)
        return hits


def build_project_evidence(db: Session, project_id: str) -> EvidenceIndex:
    """Customer Input + Requirements + project facts/goals (§4)."""
    entries: list[tuple[str, str, str]] = []

    project = db.get(Project, project_id)
    if project is not None:
        facts = " ".join(
            part
            for part in (project.name, project.customer, project.industry)
            if part
        )
        if facts.strip():
            entries.append(("project: profile", normalize(facts), normalize_loose(facts)))
        for field_name, value in (("background", project.background), ("goals", project.goals)):
            if value and value.strip():
                entries.append(
                    (f"project_fact: {field_name}", normalize(value), normalize_loose(value))
                )

    inputs = (
        db.query(CustomerInput).filter(CustomerInput.project_id == project_id).all()
    )
    for item in inputs:
        text = f"{item.title}\n{item.content or ''}"
        entries.append(
            (f"customer_input: {item.title}", normalize(text), normalize_loose(text))
        )

    requirements = (
        db.query(Requirement).filter(Requirement.project_id == project_id).all()
    )
    for req in requirements:
        text = " ".join(
            part for part in (req.title, req.description, req.source_quote) if part
        )
        entries.append(
            (f"requirement: {req.code}", normalize(text), normalize_loose(text))
        )

    return EvidenceIndex(entries=tuple(entries))


# ---------------------------------------------------------------------------
# the verdict
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GroundingResult:
    """Outcome of verifying one finding's existence claim.

    ``supported`` is the answer to "is the entity the finding calls absent in
    fact present in the project's evidence?" — ``True`` means the claim is
    refuted, which is what clears the block. ``checked`` is ``False`` whenever
    grounding did not apply (wrong category, no existence claim, nothing
    recognisable named), and a not-checked result never clears anything.
    """

    checked: bool
    supported: bool
    entities: tuple[str, ...] = ()
    unverified_entities: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    reason: str = ""


_NOT_APPLICABLE = GroundingResult(checked=False, supported=False)


def ground_finding(finding: dict, category: str | None, index: EvidenceIndex | None) -> GroundingResult:
    """Verify the existence claim of one already-classified blocking finding."""
    if index is None or category not in ("unsupported_customer_fact", "scope_conflict"):
        return _NOT_APPLICABLE

    text = " ".join(
        str(finding.get(key) or "") for key in ("title", "description", "recommendation")
    )
    if not has_existence_absence_claim(text):
        return _NOT_APPLICABLE

    entities = extract_claimed_entities(text)
    if not entities:
        return _NOT_APPLICABLE

    present: list[str] = []
    missing: list[str] = []
    evidence: list[str] = []
    for entity in entities:
        sources = index.sources_for(entity)
        if sources:
            present.append(entity)
            for label in sources:
                if label not in evidence:
                    evidence.append(label)
        else:
            missing.append(entity)

    if missing:
        return GroundingResult(
            checked=True,
            supported=False,
            entities=tuple(present + missing),
            unverified_entities=tuple(missing),
            evidence=tuple(evidence),
            reason=(
                "Grounding verification found no customer evidence for "
                f"{len(missing)} named entity/entities; the finding stands."
            ),
        )

    return GroundingResult(
        checked=True,
        supported=True,
        entities=tuple(present),
        unverified_entities=(),
        evidence=tuple(evidence),
        reason="The entity exists in customer evidence.",
    )


# ---------------------------------------------------------------------------
# structured Integration Scope verification (RC4-B1 C2, §12.2)
# ---------------------------------------------------------------------------
#
# The existence check above answers exactly one question: L1 Evidence Presence.
# It cannot answer L2 Requirement Authorization or L3 Delivery Action, and its
# trigger depends on the *wording* of the finding — the RC4-B1 rerun proved that
# a reviewer can block or clear the same fact purely by choosing「均未出现」
# (checked → cleared) or「均无明确出处」(unchecked → blocked).
#
# This section replaces wording with structure. For `scope_conflict` findings it
# builds an index of the blueprint's integrations carrying
#
#     entity / customer_evidence_present / integration_scope /
#     related_requirement_ids / valid_requirement_ids (membership) /
#     supported_requirement_ids (semantic authorization) / is_delivery_action
#
# and decides from those fields alone. No absence marker is consulted, so the
# verdict is the same whatever sentence the reviewer wrote.


@dataclass(frozen=True)
class IntegrationScopeEntry:
    """One blueprint integration, with the three-layer facts attached.

    ``valid_requirement_ids`` = links that are current-project Requirement ids
    (necessary condition). ``supported_requirement_ids`` = the subset whose
    *trusted* evidence authorizes the integration (authorization condition —
    independent review follow-ups #2/#3): the requirement's own text, or the
    bounded clause around its anchored ``source_quote``. ``valid_requirement_support``
    is decided by the supported subset only: a valid-but-unrelated UUID
    authorizes nothing, and neither does the blueprint's own ``purpose`` text.
    """

    name: str
    scope: str
    related_requirement_ids: tuple[str, ...]
    valid_requirement_ids: tuple[str, ...]
    customer_evidence_present: bool
    is_delivery_action: bool
    supported_requirement_ids: tuple[str, ...] = ()

    @property
    def valid_requirement_support(self) -> bool:
        return bool(self.supported_requirement_ids)


@dataclass(frozen=True)
class IntegrationScopeIndex:
    entries: tuple[IntegrationScopeEntry, ...]

    def find(self, entity: str) -> IntegrationScopeEntry | None:
        """Match a finding-named entity to a blueprint integration.

        Normalised containment in both directions: a finding may quote the full
        name, shorten it, or embed it in a longer phrase. First (longest-name)
        match wins.
        """
        strict = normalize(entity)
        loose = normalize_loose(entity)
        if not strict:
            return None
        for entry in sorted(self.entries, key=lambda e: len(e.name), reverse=True):
            name_strict = normalize(entry.name)
            name_loose = normalize_loose(entry.name)
            if strict in name_strict or name_strict in strict:
                return entry
            if loose and name_loose and (loose in name_loose or name_loose in loose):
                return entry
        return None


def _plan_action_text(plan: DeliveryPlan | None) -> str:
    """The plan text that could name an *executed* integration target."""
    if plan is None:
        return ""
    parts: list[str] = []
    for phase in plan.phases or []:
        parts.extend([str(phase.get("name") or ""), str(phase.get("description") or "")])
        parts.extend(str(d) for d in phase.get("deliverables") or [])
    for milestone in plan.milestones or []:
        parts.extend([str(milestone.get("name") or ""), str(milestone.get("criteria") or "")])
    for wbs in plan.wbs or []:
        parts.append(str(wbs.get("task") or ""))
    for risk in plan.risks or []:
        parts.append(str(risk.get("name") or ""))
    return " ".join(parts)


def _poc_action_text(poc: PoC | None) -> str:
    if poc is None or not poc.integrations:
        return ""
    names: list[str] = []
    for item in poc.integrations:
        names.append(str(item.get("name") or "") if isinstance(item, dict) else str(item))
    return " ".join(n for n in names if n)


def build_integration_scope_index(
    db: Session, project_id: str, evidence: EvidenceIndex | None = None
) -> IntegrationScopeIndex:
    """The Integration Scope Index of one project (§12.2).

    ``is_delivery_action`` is deliberately *structural*: an integration is a
    delivery action exactly when the blueprint scopes it as ``delivery_scope``
    **and** trusted evidence authorizes it (the requirement's own text, or the
    bounded clause around its anchored ``source_quote``). Downstream generators
    read the same predicate through
    :func:`app.services.integration_scope.delivery_scoped_integrations`, so the
    gate and the generators cannot disagree about what counts as authorized —
    and the blueprint's own ``purpose`` field can never make the gate clear a
    finding it would otherwise uphold (#3 trust boundary).
    """
    if evidence is None:
        evidence = build_project_evidence(db, project_id)

    blueprint = db.scalar(
        select(SolutionBlueprint).where(SolutionBlueprint.project_id == project_id)
    )
    requirement_rows = (
        db.query(Requirement).filter(Requirement.project_id == project_id).all()
    )
    requirement_ids = {r.id for r in requirement_rows}

    # Executed-integration surfaces. A `pending_confirmation` /
    # `existing_context` entity that nevertheless shows up here means the
    # solution did promote it — that promotion is itself the delivery action.
    action_text = " ".join(
        [
            _poc_action_text(
                db.scalar(select(PoC).where(PoC.project_id == project_id))
            ),
            _plan_action_text(
                db.scalar(select(DeliveryPlan).where(DeliveryPlan.project_id == project_id))
            ),
        ]
    )

    entries: list[IntegrationScopeEntry] = []
    # Trusted authorization context for the indirect rule: the CustomerInput rows
    # whose clause a requirement's source_quote is anchored in. Passing them can
    # only ever *add* provable authorizations, never the purpose-based pseudo
    # proof the trust boundary forbids.
    customer_inputs = (
        db.query(CustomerInput).filter(CustomerInput.project_id == project_id).all()
    )
    for item in normalize_key_integrations(
        blueprint.key_integrations if blueprint is not None else []
    ):
        valid = tuple(valid_requirement_links(item, requirement_ids))
        # Trusted authorization: only links whose requirement content — or whose
        # anchored customer clause — backs this integration count as support (a
        # valid-but-unrelated UUID does not, and the item's own ``purpose``
        # never does) — same predicate the generators use, so the gate and the
        # generators cannot disagree.
        supported = tuple(
            supported_requirement_links(item, requirement_rows, customer_inputs)
        )
        scope = item["scope"]
        authorized = scope == DELIVERY_SCOPE and bool(supported)
        leaked = bool(item["name"]) and item["name"] in action_text
        entries.append(
            IntegrationScopeEntry(
                name=item["name"],
                scope=scope,
                related_requirement_ids=tuple(item["related_requirement_ids"]),
                valid_requirement_ids=valid,
                customer_evidence_present=bool(evidence.sources_for(item["name"])),
                is_delivery_action=authorized or leaked,
                supported_requirement_ids=supported,
            )
        )
    return IntegrationScopeIndex(entries=tuple(entries))


@dataclass(frozen=True)
class ScopeVerdict:
    """Structured scope decision for one finding.

    ``decision`` is ``clear`` (structured evidence refutes the conflict),
    ``uphold`` (structured evidence confirms the conflict — presence in the
    customer background cannot launder an unauthorized delivery action) or
    ``not_applicable`` (§12.4: the finding's entity could not be tied to a
    structured integration, so the gate falls back to the conservative
    behaviour and never overrides on its own).
    """

    checked: bool = False
    decision: str = "not_applicable"
    entities: tuple[str, ...] = ()
    matched: tuple[str, ...] = ()
    reason: str = ""


_SCOPE_NOT_APPLICABLE = ScopeVerdict()


def _scope_decision(entry: IntegrationScopeEntry) -> tuple[str, str]:
    """(decision, reason) for one resolved integration — §12.3 A–E."""
    if not entry.customer_evidence_present:
        return (
            "uphold",
            f"「{entry.name}」在客户材料（Customer Input / Requirement / 项目事实）中没有出现，"
            "方案使用该实体属于范围冲突。",
        )
    if entry.scope == DELIVERY_SCOPE and not entry.valid_requirement_support:
        if entry.valid_requirement_ids:
            # Case D: the linked UUIDs are real current-project requirements,
            # but none of them authorizes this integration. A valid UUID is a
            # necessary, never a sufficient condition — do not describe it as
            # "invalid", do not let it launder the scope, and do not mention the
            # item's own purpose (it is model output: the object under
            # validation may not supply the evidence that validates it).
            return (
                "uphold",
                f"「{entry.name}」被标为本期交付集成，其关联 Requirement 虽为当前项目真实需求，"
                "但没有可信 Customer/Requirement Evidence 将该需求与此 integration entity "
                "建立交付授权关系（需求文本与该需求引用的客户条款局部上下文中均未出现该实体）"
                "——有效 UUID ≠ 交付授权，背景出现不能替代交付授权。",
            )
        return (
            "uphold",
            f"「{entry.name}」被标为本期交付集成，但没有任何当前项目需求支撑"
            "（related_requirement_ids 全部无效）——背景出现不能替代交付授权。",
        )
    if entry.is_delivery_action and entry.scope != DELIVERY_SCOPE:
        return (
            "uphold",
            f"「{entry.name}」scope={entry.scope}（非交付授权），却出现在已执行集成目标中，"
            "属背景 → 交付的越权提升。",
        )
    return (
        "clear",
        f"「{entry.name}」scope={entry.scope}、客户证据={entry.customer_evidence_present}、"
        f"有效需求支撑={entry.valid_requirement_support}，不构成范围冲突。",
    )


def verify_scope_claim(
    finding: dict, category: str | None, index: IntegrationScopeIndex | None
) -> ScopeVerdict:
    """Structured scope verification for one blocking finding (§12.2–12.4).

    Deliberately **independent of the finding's wording**: no absence marker is
    consulted, so「客户材料中未出现」「无明确出处」「属方案自带」and「无接口依据」
    all reach the same verdict for the same facts.

    Fail-closed (§12.4): when no entity in the finding can be tied to a
    structured integration, or when only part of them can, the verdict is
    ``not_applicable`` and the gate keeps its conservative behaviour.
    """
    if index is None or category != "scope_conflict":
        return _SCOPE_NOT_APPLICABLE

    text = " ".join(
        str(finding.get(key) or "") for key in ("title", "description", "recommendation")
    )
    entities = extract_claimed_entities(text)
    if not entities:
        return _SCOPE_NOT_APPLICABLE

    matched: list[str] = []
    decisions: list[str] = []
    reasons: list[str] = []
    for entity in entities:
        entry = index.find(entity)
        if entry is None:
            continue
        decision, reason = _scope_decision(entry)
        matched.append(entity)
        decisions.append(decision)
        reasons.append(reason)

    if not matched:
        return _SCOPE_NOT_APPLICABLE

    if "uphold" in decisions:
        return ScopeVerdict(
            checked=True,
            decision="uphold",
            entities=tuple(entities),
            matched=tuple(matched),
            reason="；".join(r for r, d in zip(reasons, decisions) if d == "uphold"),
        )

    if len(matched) == len(entities):
        return ScopeVerdict(
            checked=True,
            decision="clear",
            entities=tuple(entities),
            matched=tuple(matched),
            reason="；".join(reasons),
        )

    # Partial resolution: at least one named entity has no structured scope
    # evidence. Do not clear the block on partial facts.
    return ScopeVerdict(
        checked=True,
        decision="not_applicable",
        entities=tuple(entities),
        matched=tuple(matched),
        reason=(
            "部分被指名实体无结构化 scope 证据，保持保守判定（不自动解除阻断）。"
        ),
    )
