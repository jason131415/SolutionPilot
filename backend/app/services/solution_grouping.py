"""Deterministic requirement grouping and critical-set derivation (方案 C).

Grouping
--------
Deterministic and keyword-driven on purpose: the *correctness of the proof*
must not depend on the classifier being clever. A requirement that matches no
domain lands in `general`, which is still processed in full — grouping decides
which batch carries a requirement, never whether it is processed.

Critical set (IC-03)
--------------------
The critical set exists so frozen key customer commitments cannot be dropped
by a capacity guard. It is derived from exactly two inputs:

    * the project's own `Requirement` rows, and
    * the customer material already in the database (`CustomerInput`).

It is explicitly FORBIDDEN to derive it from — or let it be influenced by —
the Manual Baseline, the 31 human anchor answers, G1–G6 verdicts, or any
historical evaluation artefact. Those are *evaluation* ground truth; mixing
them into generation would make the benchmark measure itself.

`assert_no_benchmark_ground_truth` is the executable form of that rule: it is
called on the derived set so a future edit that smuggles in an evaluation
source fails loudly instead of quietly inflating G6-A.

Over budget (D-05)
------------------
`split_into_batches` never drops an item to make things fit: a critical set
that does not fit one batch is split across several `critical` batches. Silent
shrinking of the verified key-requirement scope is forbidden.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.models.requirement import Requirement

# --------------------------------------------------------------------------
# Domains
# --------------------------------------------------------------------------

MANDATORY_DOMAINS = [
    "SECURITY",
    "SLA_OPS",
    "ORG_DELIVERY",
    "INTEGRATION",
    "DATA",
    "INFRASTRUCTURE",
    "AI",
    "COMPLIANCE",
]
GENERAL_DOMAIN = "general"

# Ordered so the first matching domain wins; order is part of determinism.
_DOMAIN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # "认证" is deliberately NOT a bare keyword here: 统一身份认证 / SSO 对接 is
    # an integration requirement, and a bare match classified every SSO
    # requirement as SECURITY (which then handed it the wrong carry-over
    # vocabulary). Security-flavoured certification has to say so.
    ("SECURITY", re.compile(
        r"安全|等保|加密|脱敏|审计|权限|安全认证|身份鉴别|认证授权|双因子|多因素|"
        r"授权|漏洞|防火墙|数据隔离|国密|密评")),
    ("SLA_OPS", re.compile(
        r"SLA|响应|到场|恢复|可用率|运维|监控|值班|故障|热线|7\s*[×xX*]\s*24|工单")),
    ("ORG_DELIVERY", re.compile(
        r"团队|人员|项目经[理师]|PM\b|资质|证书|驻场|培训|交付|验收|里程碑|运维保障|组织")),
    ("INTEGRATION", re.compile(
        r"集成|对接|接口|API|系统间|同步|单点登录|SSO|数据交换|第三方系统|"
        r"身份认证|认证平台|统一身份")),
    ("DATA", re.compile(
        r"数据|数据库|数仓|报表|指标|备份|归档|迁移|清洗|模型训练数据|存储")),
    ("INFRASTRUCTURE", re.compile(
        r"服务器|主机|集群|容器|云|网络|带宽|机房|算力|GPU|部署环境|高可用|容灾")),
    ("AI", re.compile(
        r"大模型|模型|算法|推理|训练|知识库|智能|AI|机器学习|向量")),
    ("COMPLIANCE", re.compile(
        r"合规|法规|标准|规范|监管|审计要求|制度|政策|条款|合同|知识产权|信创|国产化")),
]

# Key-value / numeric commitment patterns: a requirement carrying a number the
# solution must reproduce (团队≥17 人、SLA 10min、脱敏≥20...) is critical even if
# its wording is unusual.
_NUMERIC_COMMITMENT = re.compile(
    r"(不少于|不低于|至少|≥|>=|不超过|至多|≤|<=|大于|小于)?\s*\d+(\.\d+)?\s*"
    r"(人|名|个|台|套|小时|分钟|分|天|日|%|％|次|条|路|核|TB|GB|MB|万|亿)"
)

# Domains whose requirements are always treated as critical, regardless of
# priority: dropping them is exactly the F-P0-3 / F-P0-4 class of failure.
_CRITICAL_DOMAINS = {"ORG_DELIVERY", "SLA_OPS", "COMPLIANCE", "SECURITY"}

_BENCHMARK_MARKERS = (
    "manual-baseline",
    "manual_baseline",
    "benchmark/records",
    "RC4-B2-FORMAL",
    "anchor",
    "g6",
)


@dataclass
class GroupedRequirement:
    requirement: Requirement
    domain: str


@dataclass
class RequirementBatch:
    batch_id: str
    domain: str
    kind: str = "normal"          # "normal" | "critical"
    requirements: list[Requirement] = field(default_factory=list)
    estimated_tokens: int = 0

    @property
    def requirement_ids(self) -> list[str]:
        return [r.id for r in self.requirements]


def classify_domain(requirement: Requirement) -> str:
    """First matching domain wins; `general` when nothing matches."""
    text = " ".join(
        part for part in (
            requirement.title or "",
            requirement.description or "",
            requirement.source_quote or "",
            requirement.category or "",
        ) if part
    )
    for domain, pattern in _DOMAIN_PATTERNS:
        if pattern.search(text):
            return domain
    return GENERAL_DOMAIN


def requirement_text(requirement: Requirement) -> str:
    """Canonical text used for grouping/criticality decisions (same source as
    `intake_proof.requirement_full_text`, kept separate to avoid an import
    cycle between services)."""
    parts = [f"{requirement.code}｜{requirement.priority}｜{(requirement.title or '').strip()}"]
    description = (requirement.description or "").strip()
    if description:
        parts.append(f"描述：{description}")
    quote = (requirement.source_quote or "").strip()
    if quote:
        parts.append(f"原文依据：{quote}")
    return "\n".join(parts)


def group_requirements(requirements: list[Requirement]) -> dict[str, list[Requirement]]:
    """Deterministic grouping. Order inside a domain: priority, then code, then id."""
    grouped: dict[str, list[Requirement]] = {d: [] for d in MANDATORY_DOMAINS}
    grouped[GENERAL_DOMAIN] = []
    for requirement in requirements:
        grouped[classify_domain(requirement)].append(requirement)
    priority_order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    for items in grouped.values():
        items.sort(key=lambda r: (priority_order.get(r.priority, 9), r.code, r.id))
    return grouped


def derive_critical_set(requirements: list[Requirement]) -> list[tuple[Requirement, str]]:
    """Requirements that MUST be verified irrespective of capacity.

    Returns (requirement, reason). No cap is applied here on purpose — see
    `split_into_batches` for how an oversized set is handled (split, never cut).
    """
    critical: list[tuple[Requirement, str]] = []
    seen: set[str] = set()
    for requirement in requirements:
        text = requirement_text(requirement)
        domain = classify_domain(requirement)
        reason = ""
        if requirement.priority == "P0" and domain in _CRITICAL_DOMAINS:
            reason = f"P0 in critical domain {domain}"
        elif _NUMERIC_COMMITMENT.search(text) and domain in _CRITICAL_DOMAINS:
            reason = f"numeric commitment in critical domain {domain}"
        elif requirement.priority == "P0" and _NUMERIC_COMMITMENT.search(text):
            reason = "P0 with numeric commitment"
        if reason and requirement.id not in seen:
            seen.add(requirement.id)
            critical.append((requirement, reason))
    critical.sort(key=lambda pair: pair[0].id)
    return critical


def assert_no_benchmark_ground_truth(source: str, *, context: str = "") -> None:
    """IC-03 guard: evaluation ground truth must never reach generation.

    Called with the identifier/description of every source feeding a critical
    set or a generation context. Raises rather than warns: a silent leak here
    would make Run 05 measure itself, which is worse than a failed run.
    """
    lowered = (source or "").lower()
    for marker in _BENCHMARK_MARKERS:
        if marker in lowered:
            raise ValueError(
                "IC-03 violation: evaluation ground truth must not be used as a "
                f"generation input (marker {marker!r} in {source!r}"
                + (f", context: {context}" if context else "")
                + "). Critical sets are derived from customer material and the "
                "project's own requirements only."
            )


def split_into_batches(items: list[Requirement], *, domain: str, kind: str,
                       batch_token_budget: int, batch_max_requirements: int,
                       estimate, id_prefix: str, per_requirement_overhead: int = 0,
                       batch_output_token_budget: int | None = None) -> list[RequirementBatch]:
    """Pack `items` into batches. Nothing is ever dropped.

    Input/output estimates and item count bound packing: exceeding any starts a new batch. When a single
    item alone exceeds the token budget it still gets its own batch (a
    requirement too large to share is not a reason to skip it — the caller
    sees `estimated_tokens > batch_token_budget` and must decide explicitly).
    """
    batches: list[RequirementBatch] = []
    # 为完整响应和整包修复预留空间；不以降低需求覆盖率换取容量。
    packing_budget = batch_token_budget
    if batch_output_token_budget is not None:
        if batch_output_token_budget <= 0:
            raise ValueError("batch output token budget must be positive")
        packing_budget = min(packing_budget, batch_output_token_budget)
    current: list[Requirement] = []
    current_tokens = 0
    index = 0

    def flush() -> None:
        nonlocal current, current_tokens, index
        if not current:
            return
        batches.append(
            RequirementBatch(
                batch_id=f"{id_prefix}-{index}",
                domain=domain,
                kind=kind,
                requirements=list(current),
                estimated_tokens=current_tokens,
            )
        )
        index += 1
        current = []
        current_tokens = 0

    for item in items:
        item_tokens = estimate(requirement_text(item)) + per_requirement_overhead
        if current and (
            current_tokens + item_tokens > packing_budget
            or len(current) >= batch_max_requirements
        ):
            flush()
        current.append(item)
        current_tokens += item_tokens
    flush()
    return batches


def build_batches(requirements: list[Requirement], *, batch_token_budget: int,
                  batch_max_requirements: int, estimate,
                  per_requirement_overhead: int = 0,
                  batch_output_token_budget: int | None = None) -> list[RequirementBatch]:
    """Domain batches first (full coverage), then critical-verification batches.

    The critical batches intentionally RE-PROCESS requirements that already
    ran in a domain batch. That duplication is the point (D-05): a key
    customer commitment is verified on its own, not as one line among sixty.
    IC-02 requires each participation to be recorded separately, which is why
    `RequirementBatchIntake` is keyed by (generation, batch, requirement).
    """
    grouped = group_requirements(requirements)
    batches: list[RequirementBatch] = []
    for domain in MANDATORY_DOMAINS + [GENERAL_DOMAIN]:
        items = grouped.get(domain) or []
        if not items:
            continue
        batches.extend(
            split_into_batches(
                items, domain=domain, kind="normal",
                batch_token_budget=batch_token_budget,
                batch_max_requirements=batch_max_requirements,
                estimate=estimate, id_prefix=f"b-{domain.lower()}",
                per_requirement_overhead=per_requirement_overhead,
                batch_output_token_budget=batch_output_token_budget,
            )
        )
    critical = [req for req, _reason in derive_critical_set(requirements)]
    if critical:
        batches.extend(
            split_into_batches(
                critical, domain="critical", kind="critical",
                batch_token_budget=batch_token_budget,
                batch_max_requirements=batch_max_requirements,
                estimate=estimate, id_prefix="b-critical",
                per_requirement_overhead=per_requirement_overhead,
                batch_output_token_budget=batch_output_token_budget,
            )
        )
    return batches
