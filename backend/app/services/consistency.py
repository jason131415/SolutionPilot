"""RC4-A — project-level consistency / freshness service.

The pipeline (requirement → clarification → risks → solution → ai_design →
review → poc → delivery → documents) can be run end to end, but afterwards the
user may answer a clarification, edit/confirm/reject a requirement, edit a
risk, the blueprint, a component or the AI design. Every downstream artifact
generated before that change is potentially based on stale context and must
not be presented as "current".

This service is deliberately *minimal* (RC4 scope: no DAG framework, no
schema migration): it derives freshness from timestamps the tables already
carry (``created_at`` / ``updated_at``) plus the existing Document
``source_hash`` fingerprint. The rule is conservative — over-invalidation is
allowed, missing a real dependency is not.

Dependency edges below are grounded in what each generator actually reads
(e.g. ``generate_blueprint`` reads risks, ``create_review`` reads
requirements/clarifications/risks/blueprint/components/ai_design); the
transitive closure is computed at import time.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import cast

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ai_design import AIDesign
from app.models.clarification import Clarification
from app.models.customer_input import CustomerInput
from app.models.delivery import DeliveryPlan
from app.models.document import DOCUMENT_TYPE_LABELS, Document
from app.models.poc import PoC
from app.models.requirement import Requirement
from app.models.review import Review
from app.models.risk import Risk
from app.models.solution_blueprint import SolutionBlueprint
from app.models.solution_component import SolutionComponent
from app.models.project import Project
from app.workflows.pipeline import DEFAULT_STEPS
from app.services.context_revision import current_context_revision
from app.services.source_integrity import describe_orphans, describe_unvalidated

logger = logging.getLogger(__name__)

# ---- module vocabulary -------------------------------------------------------

MODULE_LABELS: dict[str, str] = {
    "requirement": "需求",
    "customer_input": "客户材料",
    "project_context": "项目业务上下文",
    "clarification": "澄清",
    "risk": "风险",
    "blueprint": "方案蓝图",
    "component": "方案组件",
    "solution": "方案蓝图",
    "ai_design": "AI 设计",
    "review": "方案评审",
    "poc": "PoC 设计",
    "delivery": "交付计划",
    "documents": "文档中心",
}

# Upstream modules whose change can invalidate downstream artifacts.
UPSTREAM_MODULES = (
    "customer_input",
    "project_context",
    "requirement",
    "clarification",
    "risk",
    "blueprint",
    "component",
    "ai_design",
)

# Downstream artifacts that can become stale.
DOWNSTREAM_MODULES = (
    "requirement",
    "clarification",
    "risk",
    "solution",
    "ai_design",
    "review",
    "poc",
    "delivery",
    "documents",
)

# Modules whose table carries an explicit ``freshness_epoch`` column. Every
# downstream module has one now, including the extraction-stage modules whose
# rows are bulk-created and hand-edited.
EPOCH_MODULES = frozenset(
    {
        "requirement",
        "clarification",
        "risk",
        "solution",
        "ai_design",
        "review",
        "poc",
        "delivery",
    }
)

# Modules that *additionally* accept the timestamp fallback. Only the design
# chain qualifies: its "generated at" column is refreshed on every recompute,
# so it can never be older than the upstream change that triggered that
# recompute. The extraction-stage rows are stamped in bulk and keep their
# original created_at, so comparing them by timestamp would report them stale
# forever — the deletes that motivated the clock.
TIMESTAMP_FALLBACK_MODULES = frozenset(
    {"solution", "ai_design", "review", "poc", "delivery"}
)

# Pipeline steps that recompute a downstream module (documents have no
# pipeline step — they are regenerated from the Document Center).
MODULE_TO_STEP: dict[str, str] = {
    "requirement": "requirement",
    "clarification": "clarification",
    "risk": "risks",
    "solution": "solution",
    "ai_design": "ai_design",
    "review": "review",
    "poc": "poc",
    "delivery": "delivery",
}

# Direct dependency edges. Grounded in what each generator actually reads;
# where the RC4 dependency matrix mandates wider conservative invalidation
# than the narrow code-level input list (e.g. clarifications do not feed the
# AI design generator directly, but a newly answered question can change the
# blueprint it rests on), the conservative edge is included — over-invalidation
# is allowed, missing a real downstream dependency is not:
#  - solution generator reads requirements + risks + clarifications + inputs
#  - ai_design generator reads requirements + blueprint
#  - review reads requirements + clarifications + risks + blueprint +
#    components + ai_design
#  - poc generator reads requirements + blueprint + components + ai_design
#  - delivery planner reads requirements + blueprint + components + poc + review
#  - document fingerprint covers every fact group (see documents._stable_facts)
DIRECT_EDGES: dict[str, set[str]] = {
    "customer_input": {"requirement", "clarification", "risk", "solution", "ai_design", "review", "poc", "delivery", "documents"},
    "project_context": {"solution", "ai_design", "review", "poc", "delivery", "documents"},
    "requirement": {"clarification", "risk", "solution", "ai_design", "review", "poc", "delivery", "documents"},
    "clarification": {"risk", "solution", "ai_design", "review", "poc", "delivery", "documents"},
    "risk": {"solution", "ai_design", "review", "poc", "delivery", "documents"},
    "blueprint": {"ai_design", "review", "poc", "delivery", "documents"},
    "component": {"review", "poc", "delivery", "documents"},
    "ai_design": {"review", "poc", "delivery", "documents"},
    "review": {"delivery", "documents"},
    "poc": {"delivery", "documents"},
    "delivery": {"documents"},
}


def _downstream_of(upstream: str) -> set[str]:
    """Transitive closure of DIRECT_EDGES (conservative invalidation set)."""
    seen: set[str] = set()
    stack = list(DIRECT_EDGES.get(upstream, ()))
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(DIRECT_EDGES.get(node, ()))
    return seen


# Precomputed upstream -> full downstream set (transitive closure).
DOWNSTREAM: dict[str, set[str]] = {
    upstream: _downstream_of(upstream) for upstream in UPSTREAM_MODULES
}

# Inverse: downstream module -> set of upstreams that can invalidate it.
UPSTREAM_OF: dict[str, set[str]] = {m: set() for m in DOWNSTREAM_MODULES}
for _up, _downs in DOWNSTREAM.items():
    for _down in _downs:
        UPSTREAM_OF.setdefault(_down, set()).add(_up)


# Pipeline steps whose recompute a project can be *blocked on* before any
# artifact exists. Only `requirement` qualifies: its own hard gate refuses to
# generate solution / ai_design / poc / delivery while the project holds zero
# requirements, so "nothing was generated" is not merely "not started yet" — it
# can be "the first step failed and everything downstream is unreachable".
BLOCKING_BASELINE_STEP = "requirement"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _incomplete_pipeline(
    input_count: int, requirement_count: int
) -> dict | None:
    """Material exists but the requirement baseline was never established.

    RC4-B1 P0-2. `get_consistency` treated "no artifact yet" as "nothing can be
    stale" (`generated_at is None -> continue`), so a run that died at the FIRST
    step — requirement extraction 502, 0 requirements, downstream refused by the
    product's own gate — came back `overall="fresh", impacted=[]`. That is the
    health view of a project that cannot advance: a forbidden end state, because
    missing key artifacts must never read as healthy.

    Deliberately narrow, so the flag stays meaningful rather than decorative:

    * no customer material -> still fresh. A brand-new empty project has nothing
      to analyse and must not be reported as broken.
    * material + zero requirements -> incomplete. Whether the extraction was
      never run or ran and failed, the product cannot produce anything
      downstream, so "everything is consistent" is a false statement about this
      project.

    Reported as data rather than as a third `overall` value: the existing
    stale / impacted / recompute contract already carries the actionable entry
    point (run the requirement step), and widening the enum would push a
    contract change onto every client for one state.
    """
    if input_count <= 0 or requirement_count > 0:
        return None
    return {
        "blocked_step": BLOCKING_BASELINE_STEP,
        "label": MODULE_LABELS[BLOCKING_BASELINE_STEP],
        "reason": (
            f"项目已有 {input_count} 份客户材料，但尚未建立需求基线（0 条需求）："
            "方案、AI 设计、PoC 与交付计划都无法生成，项目尚未完成。"
        ),
    }


def _max_timestamp(db: Session, model, project_id: str) -> datetime | None:
    """Greatest of created_at/updated_at for a project's rows (None if empty)."""
    return db.scalar(
        select(func.max(func.greatest(model.created_at, model.updated_at))).where(
            model.project_id == project_id
        )
    )


def _min_epoch(db: Session, model, project_id: str) -> int:
    """Smallest freshness epoch among a project's rows (0 if there are none).

    The weakest row decides: one row extracted before the latest material
    change still means the set as a whole has not been re-verified.
    """
    value = db.scalar(
        select(func.min(model.freshness_epoch)).where(model.project_id == project_id)
    )
    return int(value or 0)


def _latest(ts_a: datetime | None, ts_b: datetime | None) -> datetime | None:
    if ts_a is None:
        return ts_b
    if ts_b is None:
        return ts_a
    return ts_a if ts_a >= ts_b else ts_b


def _project_timestamps(
    db: Session, project_id: str
) -> dict[str, object]:
    """Current change-time of every upstream and generation-time of every
    downstream artifact. A single small SELECT per table; projects hold tens
    of rows, not millions."""
    project = db.get(Project, project_id)
    blueprint = db.scalar(
        select(SolutionBlueprint).where(SolutionBlueprint.project_id == project_id)
    )
    design = db.scalar(select(AIDesign).where(AIDesign.project_id == project_id))
    poc = db.scalar(select(PoC).where(PoC.project_id == project_id))
    delivery = db.scalar(
        select(DeliveryPlan).where(DeliveryPlan.project_id == project_id)
    )
    review = db.scalar(
        select(Review)
        .where(Review.project_id == project_id)
        .order_by(Review.created_at.desc())
        .limit(1)
    )
    review_ts = db.scalar(
        select(func.max(Review.created_at)).where(Review.project_id == project_id)
    )
    component_ts = _max_timestamp(db, SolutionComponent, project_id)
    # Upstream change times.
    input_ts = _max_timestamp(db, CustomerInput, project_id)
    context_revisions = dict(project.context_revisions or {}) if project else {}
    # A deleted source has no remaining row timestamp.  The project context
    # clock is the durable evidence of that mutation.
    for source in ("customer_input", "requirement", "clarification", "risk", "project_context"):
        if context_revisions.get(source) and (source == "customer_input" and input_ts is None):
            input_ts = project.context_updated_at if project else input_ts
    requirement_ts = _max_timestamp(db, Requirement, project_id)
    clarification_ts = _max_timestamp(db, Clarification, project_id)
    risk_ts = _max_timestamp(db, Risk, project_id)
    upstream_ts = {
        "customer_input": input_ts,
        "project_context": project.context_updated_at if context_revisions.get("project_context") and project else None,
        "requirement": requirement_ts,
        "clarification": clarification_ts,
        "risk": risk_ts,
        "blueprint": blueprint.updated_at if blueprint else None,
        "component": component_ts,
        "ai_design": design.updated_at if design else None,
    }
    for source in ("customer_input", "requirement", "clarification", "risk"):
        if context_revisions.get(source) and upstream_ts[source] is None and project:
            upstream_ts[source] = project.context_updated_at

    # Downstream generation times (None = artifact does not exist yet).
    # Root artifact timestamps are freshness epochs.  Child edits must not make
    # an otherwise old aggregate look freshly regenerated.
    solution_ts: datetime | None = blueprint.updated_at if blueprint is not None else None
    poc_ts = poc.updated_at if poc else None
    downstream_ts = {
        # Extraction-stage artifacts double as upstream facts: their own newest
        # row time is the only baseline they have (no epoch column), and a
        # deleted row correctly falls back to None = "nothing to be stale".
        "requirement": requirement_ts,
        "clarification": clarification_ts,
        "risk": risk_ts,
        "solution": solution_ts,
        "ai_design": design.updated_at if design else None,
        "review": review_ts,
        "poc": poc_ts,
        "delivery": delivery.updated_at if delivery else None,
    }
    return {
        "upstream": upstream_ts,
        "downstream": downstream_ts,
        "epochs": {
            # Extraction-stage sets are judged by their weakest row.
            "requirement": _min_epoch(db, Requirement, project_id),
            "clarification": _min_epoch(db, Clarification, project_id),
            "risk": _min_epoch(db, Risk, project_id),
            "solution": blueprint.freshness_epoch if blueprint else 0,
            "ai_design": design.freshness_epoch if design else 0,
            "review": review.freshness_epoch if review else 0,
            "poc": poc.freshness_epoch if poc else 0,
            "delivery": delivery.freshness_epoch if delivery else 0,
        },
        "source_revisions": context_revisions,
        # Row counts, not timestamps: "is the baseline established?" is a
        # question about existence, and an ID-less project can hold material
        # whose timestamps say nothing about whether anything was derived from
        # it (RC4-B1 P0-2).
        "counts": {
            "customer_input": db.scalar(
                select(func.count())
                .select_from(CustomerInput)
                .where(CustomerInput.project_id == project_id)
            )
            or 0,
            "requirement": db.scalar(
                select(func.count())
                .select_from(Requirement)
                .where(Requirement.project_id == project_id)
            )
            or 0,
        },
    }


def _stale_documents(
    db: Session,
    project_id: str,
    upstream_ts: dict[str, datetime | None],
    downstream_ts: dict[str, datetime | None],
) -> list[dict]:
    """Documents keep their authoritative source_hash fingerprint (D04). We
    union that with the conservative timestamp rule so legacy documents
    without a fingerprint are also caught — but fingerprint behaviour is
    never weakened or replaced."""
    from app.services.documents import compute_source_fingerprint

    docs = list(
        db.scalars(
            select(Document)
            .where(Document.project_id == project_id)
            .order_by(Document.created_at.desc())
        ).all()
    )
    if not docs:
        return []
    current_hash: str | None = None
    try:
        current_hash = compute_source_fingerprint(db, project_id)
    except Exception:  # noqa: BLE001 - fingerprint is supplementary here
        logger.exception(
            "consistency: source fingerprint failed for project %s", project_id
        )

    # Every fact group (upstreams + sibling artifacts) feeds documents.
    fact_ts = dict(upstream_ts)
    for step_mod, ts in downstream_ts.items():
        if step_mod == "documents":
            continue
        fact_ts[step_mod] = _latest(fact_ts.get(step_mod), ts)

    newest_by_type: dict[str, datetime] = {}
    stale: list[dict] = []
    for doc in docs:
        current_newest = newest_by_type.get(doc.doc_type)
        if current_newest is None or doc.created_at > current_newest:
            newest_by_type[doc.doc_type] = doc.created_at
    for doc in docs:
        fingerprint_stale = bool(doc.source_hash) and doc.source_hash != current_hash
        # Only the newest version of each doc_type is "current"; older
        # versions are superseded rather than stale-impact items.
        is_newest = newest_by_type.get(doc.doc_type) == doc.created_at
        changed_fact: datetime | None = None
        changed_upstream: str | None = None
        for fact, ts in fact_ts.items():
            if ts is not None and doc.created_at is not None and ts > doc.created_at:
                if changed_fact is None or ts > changed_fact:
                    changed_fact = ts
                    changed_upstream = fact
        timestamp_stale = changed_fact is not None
        if not is_newest:
            continue
        if fingerprint_stale or timestamp_stale:
            stale.append(
                {
                    "id": doc.id,
                    "doc_type": doc.doc_type,
                    "doc_label": DOCUMENT_TYPE_LABELS.get(doc.doc_type, doc.doc_type),
                    "title": doc.title,
                    "reason": "source_fingerprint" if fingerprint_stale else "upstream_changed",
                    "upstream": changed_upstream,
                    "generated_at": _iso(doc.created_at),
                    "upstream_updated_at": _iso(changed_fact),
                }
            )
    return stale


def _review_clauses(entries: list[dict]) -> list[str]:
    """One human-readable clause per reason family present in ``entries``.

    Two families share this channel: an artifact whose source is *gone*
    (``source_missing``) and one whose source no longer *supports* it (revised
    requirement, answered clarification). They read differently to a user but
    both end in the same instruction — re-confirm or delete; recompute cannot
    clear it.
    """
    clauses: list[str] = []
    families = (
        (True, [entry for entry in entries if entry["kind"] == "source_missing"]),
        (False, [entry for entry in entries if entry["kind"] != "source_missing"]),
    )
    for missing, group in families:
        if not group:
            continue
        refs = [entry["ref"] for entry in group]
        shown = "、".join(refs[:3]) + ("等" if len(refs) > 3 else "")
        why = "的来源客户材料已不存在" if missing else "的依据已被当前客户材料修改"
        clauses.append(
            f"其中 {len(refs)} 条（{shown}）{why}，"
            "需人工复核后确认或删除（重新计算不会清除）"
        )
    return clauses


def get_consistency(db: Session, project_id: str) -> dict:
    """Project-level freshness snapshot (read-only, no side effects)."""
    times = _project_timestamps(db, project_id)
    upstream_ts = cast(dict[str, datetime | None], times["upstream"])
    downstream_ts = cast(dict[str, datetime | None], times["downstream"])
    epochs = cast(dict[str, int], times["epochs"])
    source_revisions = cast(dict[str, int], times["source_revisions"])
    counts = cast(dict[str, int], times["counts"])
    # RC4-B1 P0-2: material present but no requirement baseline — see
    # `_incomplete_pipeline`. Computed before the impact scan because it can
    # block a step that has no artifact for the scan to compare against.
    incomplete = _incomplete_pipeline(
        counts["customer_input"], counts["requirement"]
    )

    changed_upstream = [
        {
            "module": key,
            "label": MODULE_LABELS[key],
            "changed_at": _iso(ts),
        }
        for key, ts in upstream_ts.items()
        if ts is not None
    ]
    changed_upstream.sort(key=lambda x: x["changed_at"] or "", reverse=True)

    impacted: list[dict] = []
    for module in DOWNSTREAM_MODULES:
        if module == "documents":
            continue  # documents carry their own fingerprint/stale detection below
        generated_at = downstream_ts.get(module)
        if generated_at is None:
            continue  # nothing generated yet → nothing can be stale
        triggers: list[str] = []
        for up in UPSTREAM_OF.get(module, set()):
            ts = upstream_ts.get(up)
            # The revision clock is the authoritative signal: it is the only
            # thing that survives a deleted row.
            epoch_changed = (
                module in EPOCH_MODULES
                and source_revisions.get(up, 0) > epochs.get(module, 0)
            )
            # Customer material mutations are revisioned.  Ignore its legacy
            # row timestamp once the recorded revision is already included in
            # this artifact; this avoids treating an old input as new merely
            # because a test/import backdated only downstream rows.
            timestamp_changed = (
                module in TIMESTAMP_FALLBACK_MODULES
                and not (
                    up == "customer_input"
                    and source_revisions.get(up, 0) <= epochs.get(module, 0)
                )
                and ts is not None
                and ts > generated_at
            )
            if epoch_changed or timestamp_changed:
                triggers.append(up)
        if not triggers:
            continue
        triggers.sort(key=lambda u: upstream_ts[u] or generated_at, reverse=True)
        newest = upstream_ts[triggers[0]]
        labels = "、".join(MODULE_LABELS[u] for u in triggers)
        impacted.append(
            {
                "module": module,
                "label": MODULE_LABELS[module],
                "reason": f"上游「{labels}」在本结果生成之后发生变化，当前结果可能基于旧数据",
                "upstream": triggers[0],
                "upstreams": triggers,
                "generated_at": _iso(generated_at),
                "upstream_updated_at": _iso(newest),
            }
        )

    stale_docs = _stale_documents(db, project_id, upstream_ts, downstream_ts)
    if stale_docs:
        newest_doc_change = max(
            (d["upstream_updated_at"] for d in stale_docs if d["upstream_updated_at"]),
            default=None,
        )
        doc_upstreams = sorted(
            {d["upstream"] for d in stale_docs if d.get("upstream")}
        )
        impacted.append(
            {
                "module": "documents",
                "label": MODULE_LABELS["documents"],
                "reason": f"{len(stale_docs)} 份文档的来源数据已变化，需要重新生成或复核",
                "upstream": doc_upstreams[0] if doc_upstreams else "source_fingerprint",
                "upstreams": doc_upstreams,
                "generated_at": stale_docs[0]["generated_at"],
                "upstream_updated_at": newest_doc_change,
            }
        )

    # Incomplete pipeline (RC4-B1 P0-2): the requirement module has no artifact
    # to compare against, so the scan above skips it
    # (`generated_at is None -> continue`) and the project would report fresh
    # while being unable to produce anything. Force it into `impacted` so the
    # existing banner, the impact list and — through MODULE_TO_STEP below — the
    # recompute plan all point at requirement analysis. Same shape as every
    # other entry: no new UI surface, no client contract change.
    if incomplete is not None:
        impacted.append(
            {
                "module": incomplete["blocked_step"],
                "label": incomplete["label"],
                "reason": incomplete["reason"],
                "upstream": "customer_input",
                "upstreams": ["customer_input"],
                "generated_at": None,
                "upstream_updated_at": _iso(upstream_ts.get("customer_input")),
            }
        )

    # Earliest pipeline step (dependency order) that must be recomputed.
    impacted_steps = [
        MODULE_TO_STEP[m["module"]]
        for m in impacted
        if m["module"] in MODULE_TO_STEP
    ]
    existing_steps = {
        MODULE_TO_STEP[module]
        for module in DOWNSTREAM_MODULES
        if module != "documents" and downstream_ts.get(module) is not None
    }
    recompute_from: str | None = None
    recompute_steps: list[str] = []
    if impacted_steps:
        recompute_from = min(impacted_steps, key=DEFAULT_STEPS.index)
        from_index = DEFAULT_STEPS.index(recompute_from)
        recompute_steps = [
            step
            for step in DEFAULT_STEPS[from_index:]
            if step in existing_steps or step in impacted_steps
        ]

    # Source orphans (RC4 final closure): an artifact whose evidence is gone must
    # never read as fresh. The clock already flags the module in the normal path
    # (the orphan keeps its pre-deletion epoch, so the module floor stays behind),
    # but a row that predates the clock cannot rely on that — so the module is
    # forced into `impacted` and the project is never reported fresh while a
    # source orphan exists.
    #
    # RC4 incremental closure adds the second half of the same rule: an artifact
    # whose evidence was *revised* (or whose question the material has since
    # answered) is just as unverified — the link is intact, but it no longer
    # supports what the row says. Both lists are merged into the existing impact
    # reason so the current banner already names the rows: no new UI surface and
    # no client contract change beyond additive fields.
    #
    # Deliberately placed *after* the recompute plan: a re-run cannot clear
    # either kind of finding, so it must not be advertised as the fix.
    orphans = describe_orphans(db, project_id)
    unvalidated = describe_unvalidated(db, project_id)
    review_by_module: dict[str, list[dict]] = {}
    for entry in (*orphans, *unvalidated):
        review_by_module.setdefault(entry["module"], []).append(entry)

    for item in impacted:
        module_entries = review_by_module.get(item["module"])
        if not module_entries:
            continue
        for clause in _review_clauses(module_entries):
            item["reason"] += "；" + clause

    for module in sorted(set(review_by_module) - {item["module"] for item in impacted}):
        module_entries = review_by_module[module]
        impacted.append(
            {
                "module": module,
                "label": MODULE_LABELS[module],
                "reason": "；".join(_review_clauses(module_entries)),
                "upstream": "customer_input",
                "upstreams": ["customer_input"],
                "generated_at": _iso(downstream_ts.get(module)),
                "upstream_updated_at": _iso(upstream_ts.get("customer_input")),
            }
        )

    return {
        "project_id": project_id,
        "overall": "stale" if (impacted or review_by_module) else "fresh",
        # Additive (RC4-B1 P0-2): names *why* a project that generated nothing
        # can still be inconsistent, so a client (and the banner) can say
        # "尚未完成" instead of "上游数据已变化". `null` when the pipeline is
        # either complete enough to judge or has no material to start from.
        "incomplete": incomplete,
        "generated_at": {m: _iso(ts) for m, ts in downstream_ts.items()},
        "changed_upstream": changed_upstream,
        "impacted": impacted,
        "source_orphans": orphans,
        "unvalidated": unvalidated,
        "stale_documents": stale_docs,
        "recompute_from": recompute_from,
        "recompute_steps": recompute_steps,
        "documents_impacted": bool(stale_docs),
    }


def plan_recompute(db: Session, project_id: str) -> dict:
    """Read-only recompute plan: pipeline suffix to rerun + stale doc types.

    Documents are deliberately NOT auto-queued — their regeneration carries
    the draft-data confirmation flow and may invoke the LLM; the UI guides
    the user to the Document Center after the pipeline suffix finishes.
    """
    state = get_consistency(db, project_id)
    doc_types = sorted({d["doc_type"] for d in state["stale_documents"]})
    return {
        "recompute_from": state["recompute_from"],
        "recompute_steps": state["recompute_steps"],
        "stale_doc_types": doc_types,
        "stale_doc_labels": [
            DOCUMENT_TYPE_LABELS.get(t, t) for t in doc_types
        ],
        "overall": state["overall"],
    }


def acknowledge_human_edited_solution(db: Session, project_id: str) -> SolutionBlueprint:
    """Explicitly accept the current human-edited blueprint for this epoch."""
    blueprint = db.scalar(
        select(SolutionBlueprint).where(SolutionBlueprint.project_id == project_id)
    )
    if blueprint is None:
        raise HTTPException(status_code=404, detail="当前项目尚无方案蓝图")
    if not blueprint.human_edited:
        raise HTTPException(
            status_code=409,
            detail="当前方案没有待确认的人工编辑；请先进行人工编辑后再确认",
        )
    blueprint.freshness_epoch = current_context_revision(db, project_id)
    blueprint.updated_at = func.now()
    db.commit()
    db.refresh(blueprint)
    return blueprint
