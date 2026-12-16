"""Solution context-integrity state for downstream consumers (R2-SOL-02, F4).

Problem
-------
R2-SOL-01 persisted a structured coverage manifest next to the Solution
AgentRun whenever the LLM context had to be compressed, but Review, Coverage and
Document never read it: a partial view of the requirements could reach the LLM,
produce a plausible blueprint, and then be scored / covered / documented as if
the model had seen everything. F4 requires that this integrity information is
consumed by the downstream quality chain, not merely stored in the audit log.

What this module provides
-------------------------
One deterministic service (``integrity_status``) that every downstream consumer
calls. The state is derived from trusted persisted data only — never from LLM
prose, never from ``AgentRun.status == "success"`` alone, never from the
"latest run" heuristic:

* ``context_epoch`` — the project's monotonic context revision captured at
  generation time and stored inside a deterministic ``[solution-integrity]``
  block that the Solution agent appends to its own AgentRun output.
* ``blueprint.freshness_epoch`` — the same clock value stamped when the current
  blueprint was persisted.

The two values are equal **only** when that exact run produced the persisted
blueprint. Equality is checked against the integer clock, so it is not a
timestamp or recency heuristic. Anything that happened after generation
(requirement edits, human blueprint/component edits, rebuilds) advances the
context clock and the old proof no longer applies to the saved solution
(``STALE``). A run that never recorded an integrity block (historical data)
cannot be linked to the current blueprint at all (``UNKNOWN``). Provenance stays
explicit via ``source`` (``llm_full`` / ``llm_structured`` / ``rule_engine``).

States
------
``FULL``     — the current blueprint provably came from a complete-context run:
               LLM full mode, structured mode with no compression, or the
               deterministic rule engine (which consumes the full requirement
               rows — provenance stays explicit via ``source``, it is never
               presented as an LLM FULL).
``PARTIAL``  — the current blueprint provably came from a run where some
               requirement content was compressed (R2-SOL-01 compact entries);
               the per-requirement identity data (full / compact codes) is
               preserved in ``manifest`` and exposed to consumers.
``HUMAN_EDITED`` — the blueprint provably came from a complete-context run and
               was then edited by a human (or only solution-side artifacts
               changed after generation — blueprint/components/ai-design/
               delivery/poc). The generation-time proof remains valid, but the
               saved solution is no longer the raw generator output, so it is
               not presented as an unedited FULL. Never blocks the formal gate:
               the human has explicitly intervened.
``UNKNOWN``  — no provable link between the current blueprint and any Solution
               run (historical rows without an integrity block, deleted runs, or
               a blueprint whose generation epoch matches no recorded run).
``STALE``    — upstream context (requirements / customer inputs / clarifications
               / risks) moved after the blueprint was persisted, so the original
               proof no longer applies to the current saved solution.
``no_solution`` — no blueprint exists; there is nothing to prove.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

INTEGRITY_BLOCK = "[solution-integrity]"
INTEGRITY_STRATEGY = "solution-integrity/v1"

# 完整性状态（R2-SOL-02 要求至少区分 FULL / PARTIAL / UNKNOWN / STALE）。
# HUMAN_EDITED 是补充状态：生成证明有效但当前方案已被人工编辑/方案侧产物
# 变化，不再作为未编辑的 FULL 呈现，也不阻断正式门禁（人工已明确介入）。
INTEGRITY_STATES = ("FULL", "PARTIAL", "HUMAN_EDITED", "UNKNOWN", "STALE")

# 方案生成来源：必须保留明确来源类型，fallback 不得伪造 LLM FULL 状态。
INTEGRITY_SOURCES = ("llm_full", "llm_structured", "rule_engine")

# 完整性风险状态（供正式门禁阻断复用）。PARTIAL（上下文压缩已确认）与
# STALE（生成后上游变化）是"已确认的完整性风险"，正式放行必须阻断。
# UNKNOWN 是"无法证明"——绝不自动当作 FULL（Review 输入/文档/覆盖率都会
# 标记），但它不等于已确认风险，因此不 409 阻断既有合法流程（历史蓝图、
# 直接注入 run_llm 的测试等）；HUMAN_EDITED 由人工介入确认，也不阻断。
NON_FULL_STATES = ("PARTIAL", "STALE")

# Repair 02-C: 确定性"正式放行资格"。只有可证明基于完整上下文（FULL）或人工
# 明确介入负责（HUMAN_EDITED）的当前方案，才能生成正式 PoC / 交付计划。
# PARTIAL / STALE 是已确认风险；UNKNOWN 是无法证明——三者都**不具备**正式放行
# 资格。历史项目仍可诊断（Review / 状态可读）并生成草稿文档（强制 needs_review），
# 但无法产出可被外部当作"已验证成果"的正式 PoC / Delivery；补救方式是重新运行
# Solution 取得可证明锚点（FULL），不存在"看到提示文字即视为人工核对完成"。
FORMALLY_RELEASABLE_STATES = ("FULL", "HUMAN_EDITED")

# 方案侧模块：这些模块的时钟前进不表示需求上下文发生变化（人工编辑蓝图/
# 组件、AI 设计、交付计划、PoC 生成都是方案或下游产物），不触发 STALE。
_SOLUTION_SIDE_MODULES = frozenset(
    ("blueprint", "component", "ai_design", "delivery", "poc")
)

_INTEGRITY_BLOCK_PREFIX = INTEGRITY_BLOCK + "\n"


def state_from_manifest(manifest: dict[str, Any] | None) -> str | None:
    """Generation-time integrity state (FULL / PARTIAL) from the deterministic
    context manifest, never from model prose.

    * ``mode == "full"``           -> FULL (nothing was compressed).
    * ``mode == "structured"``     -> FULL when every section is FULL, PARTIAL
      as soon as any section (requirements / inputs / clarifications / risks /
      components) was compressed.
    * no manifest                   -> None (caller decides; never assumed FULL).
    """
    if not manifest:
        return None
    if manifest.get("mode") == "full":
        return "FULL"
    sections = manifest.get("sections") or {}
    for section in sections.values():
        if isinstance(section, dict) and section.get("status") == "PARTIAL":
            return "PARTIAL"
    return "FULL"


def record_integrity(
    run,
    *,
    source: str,
    state: str,
    context_epoch: int,
    manifest: dict[str, Any] | None = None,
    blueprint_anchored: bool = True,
    created_component_ids: list[str] | None = None,
) -> None:
    """Append a deterministic integrity block to a Solution AgentRun output.

    Called by the Solution agent right after a run provably persisted solution
    artifacts. ``context_epoch`` must be the project context revision at
    generation time. The block is server-side audit metadata, never LLM prose.
    Historical runs are never rewritten.

    Repair 02-B — two kinds of provenance in one block:

    * ``blueprint_anchored`` (default True for back-compat): whether THIS run
      actually created/overwrote the blueprint fields. A run under A01
      human-edit protection does not touch the blueprint and must record
      ``False`` so it can never be selected as the blueprint's generator via a
      same-epoch collision.
    * ``created_component_ids``: the components THIS run actually persisted.
      Component ids are globally unique and immutable; a rebuild deletes the old
      rows, so surviving ids give per-component provenance without any schema
      change. This is what stops a later PARTIAL run's incremental components
      from being hidden behind an older FULL blueprint proof — and what lets a
      FULL rebuild retire a PARTIAL component set.
    """
    block = {
        "strategy": INTEGRITY_STRATEGY,
        "state": state,
        "source": source,
        "context_epoch": int(context_epoch),
        "blueprint_anchored": bool(blueprint_anchored),
        "created_component_ids": [str(c) for c in (created_component_ids or [])],
        "manifest": manifest or {},
    }
    run.output = (run.output or "") + "\n" + _INTEGRITY_BLOCK_PREFIX + json.dumps(
        block, ensure_ascii=False
    )


def parse_integrity_block(output: str | None) -> dict[str, Any] | None:
    """Parse the LAST ``[solution-integrity]`` block from an AgentRun output.

    The block is followed by other audit blocks (``[solution-context-coverage]``
    on structured runs), so the JSON is extracted up to the next block marker
    rather than to the end of the string. Returns None when the output carries
    no such block (historical rows) or it is malformed.
    """
    if not output or INTEGRITY_BLOCK not in output:
        return None
    idx = output.rfind(_INTEGRITY_BLOCK_PREFIX)
    if idx < 0:
        return None
    rest = output[idx + len(_INTEGRITY_BLOCK_PREFIX):]
    end = len(rest)
    for marker in ("[solution-context-coverage]", "[Deployment Grounding]"):
        m = rest.find("\n" + marker + "\n")
        if m != -1:
            end = min(end, m)
    raw = rest[:end]
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def _upstream_changed_after(
    db: Session, project_id: str, bp_epoch: int
) -> bool:
    """Whether any UPSTREAM context module moved past ``bp_epoch``.

    The project keeps a per-module revision map (``context_revisions``).
    Solution-side and downstream modules (blueprint / component / ai_design /
    delivery / poc) are artifacts of the solution itself, not customer context,
    so their advancement after generation does not invalidate the
    generation-time proof. Any other module that moved past the blueprint epoch
    means the requirement context changed after generation (``STALE``).
    """
    from app.models.project import Project

    project = db.get(Project, project_id)
    revisions = (project.context_revisions or {}) if project else {}
    for module, revision in revisions.items():
        if module in _SOLUTION_SIDE_MODULES:
            continue
        try:
            if int(revision) > bp_epoch:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _solution_edited_after(
    db: Session, project_id: str, bp_epoch: int
) -> bool:
    """Whether the blueprint or its components were edited after generation.

    A human edit of the saved solution (``blueprint`` / ``component`` modules)
    does not change the requirement context, but the saved solution is no longer
    the raw generator output: a FULL generation is then reported as
    ``HUMAN_EDITED`` instead of an unedited FULL.
    """
    from app.models.project import Project

    project = db.get(Project, project_id)
    revisions = (project.context_revisions or {}) if project else {}
    for module, revision in revisions.items():
        if module not in ("blueprint", "component"):
            continue
        try:
            if int(revision) > bp_epoch:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _reason_for(state: str, source: str | None, bp_epoch: int) -> str:
    if state == "FULL":
        if source == "rule_engine":
            return (
                "确定性规则引擎基于全部需求数据生成方案（非 LLM），"
                "上下文完整；来源类型明确为 rule_engine。"
            )
        return f"方案由完整上下文生成（{source}），当前 Blueprint 与该运行可证明关联（context_epoch={bp_epoch}）。"
    if state == "PARTIAL":
        return (
            f"方案生成时部分需求仅以紧凑条目（RQ 编号+标题）进入模型（{source}），"
            "存在上下文压缩；逐项身份数据见 manifest，相关需求不得视为已被完整处理。"
        )
    if state == "HUMAN_EDITED":
        return (
            "方案生成时的上下文完整性证明仍有效，但当前保存的方案在生成后被人工"
            "编辑（或方案侧产物已变化），不再等同原始生成输出；完整性问题由人工"
            "介入确认，不属于自动 FULL。"
        )
    if state == "STALE":
        return (
            "上下文时钟在方案生成后发生前进（需求/客户材料/澄清/风险发生变化），"
            "原完整性证明已失效；需重新生成方案。"
        )
    return "无法证明当前方案基于完整上下文。"


def _empty_result(reason: str, **extra: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "state": "UNKNOWN",
        "source": None,
        "reason": reason,
        "context_epoch": None,
        "blueprint_epoch": None,
        "run_id": None,
        "run_status": None,
        "compact_requirement_codes": [],
        "full_requirement_codes": [],
        "manifest": {},
        "partial_component_ids": [],
        "unprovenanced_component_ids": [],
        "component_provenance": {},
    }
    result.update(extra)
    return result


def integrity_status(db: Session, project_id: str) -> dict[str, Any]:
    """Deterministic integrity state of the CURRENT persisted solution.

    Decision order (all checks against the integer context clock, never
    timestamps or recency):

    1. No blueprint                      -> ``no_solution``.
    2. Upstream context (requirements / customer inputs / clarifications /
       risks) moved after generation      -> ``STALE`` (the old proof no longer
                                            applies; the solution must be
                                            regenerated).
    3. Only solution-side artifacts changed after generation (human blueprint /
       component edits, ai-design / delivery / poc generation) — the proof still
       holds but the saved solution is not the raw generator output. Scan
       Solution AgentRuns (newest first) for the run whose ``[solution-integrity]``
       block carries the same ``context_epoch`` as ``blueprint.freshness_epoch``.
       The first such run is the run that produced the current blueprint —
       multiple runs may share one epoch only when they were generated against
       the same upstream snapshot; the newest one owns the final persisted
       state. A matching run with a FULL generation is reported as
       ``HUMAN_EDITED`` (never an unedited FULL); a PARTIAL generation stays
       PARTIAL (the compression risk is not cured by a later edit).
    4. No run matches                     -> ``UNKNOWN`` (historical rows without
                                            an anchor, deleted runs, or a
                                            blueprint whose epoch matches no
                                            recorded run). Never auto-FULL.

    Repair 02-B adds a **component-level** proof on top of the blueprint proof.
    Every run that actually persisted components lists their immutable ids in
    ``created_component_ids``; ``rebuild`` deletes the old rows first. The
    current solution is therefore the combination of:

    * any CURRENT component that still traces to a PARTIAL run -> the solution
      stays ``PARTIAL`` even if an older FULL blueprint proof exists (a later
      incremental PARTIAL run can never be laundered by the old FULL run, and
      A01 human-edit protection is never bypassed).

    Final Boundary Repair — a PARTIAL **blueprint** anchor is never upgraded just
    because the components changed or went away. Removing all components, a FULL
    component rebuild while A01 still preserves the original PARTIAL blueprint,
    or a human edit of a PARTIAL blueprint with no components at all, all leave
    the blueprint anchored to its original PARTIAL run, so the state stays
    ``PARTIAL``. The PARTIAL risk can only be cleared by a *reliable
    complete-context regeneration* (a newer FULL run that actually anchors the
    blueprint — impossible while A01 preserves the PARTIAL blueprint) or an
    explicit auditable integrity confirmation; neither "no surviving PARTIAL
    component" nor the ``human_edited`` flag is such evidence. A genuinely FULL
    blueprint that is later human-edited still becomes ``HUMAN_EDITED`` via the
    ``FULL -> HUMAN_EDITED`` rule above.

    Components with no agent-run record (manual API creation, historical rows)
    are treated as human/historical responsibility and never escalate on their
    own; they are still enumerated in ``unprovenanced_component_ids``.
    """
    from app.models.agent_run import AgentRun
    from app.services.context_revision import current_context_revision
    from app.services.solution import get_blueprint, list_components

    blueprint = get_blueprint(db, project_id)
    if blueprint is None:
        return _empty_result(
            "尚无方案蓝图（Solution Blueprint 不存在），不存在可证明的完整性状态。",
            state="no_solution",
        )

    bp_epoch = int(blueprint.freshness_epoch or 0)
    current = current_context_revision(db, project_id)
    if current != bp_epoch and _upstream_changed_after(db, project_id, bp_epoch):
        return _empty_result(
            (
                f"上下文时钟已从方案生成时的 {bp_epoch} 前进到 {current}"
                "（需求/客户材料/澄清/风险在生成后发生变化），"
                "原完整性证明失效；需重新生成方案。"
            ),
            state="STALE",
            context_epoch=current,
            blueprint_epoch=bp_epoch,
            human_edited=bool(blueprint.human_edited),
        )

    runs = db.scalars(
        select(AgentRun)
        .where(AgentRun.project_id == project_id, AgentRun.agent_name == "solution")
        .order_by(AgentRun.created_at.desc())
    ).all()

    # ---- Parse every integrity block once --------------------------------
    parsed: list[tuple[Any, dict[str, Any]]] = []
    for run in runs:
        block = parse_integrity_block(run.output or "")
        if block:
            parsed.append((run, block))

    # ---- Component-level provenance (Repair 02-B) ------------------------
    # Map every CURRENT component to the run that actually persisted it. Component
    # ids are globally unique; rebuild deletes the old rows, so a surviving id is
    # an unforgeable per-component proof (no schema change needed). Runs are
    # scanned newest-first, but an id is ever created once, so first write wins.
    current_components = list_components(db, project_id)
    current_ids = {str(c.id) for c in current_components}
    component_provenance: dict[str, dict[str, Any]] = {}
    partial_manifest: dict[str, Any] = {}
    partial_source: str | None = None
    for run, block in parsed:
        cstate = block.get("state")
        cstate = cstate if cstate in INTEGRITY_STATES else "UNKNOWN"
        for raw_cid in block.get("created_component_ids") or []:
            cid = str(raw_cid)
            if cid in current_ids and cid not in component_provenance:
                component_provenance[cid] = {
                    "state": cstate,
                    "source": block.get("source"),
                    "run_id": run.id,
                }
                if cstate == "PARTIAL" and not partial_manifest:
                    partial_manifest = block.get("manifest") or {}
                    partial_source = block.get("source")
    partial_component_ids = sorted(
        cid for cid, p in component_provenance.items() if p["state"] == "PARTIAL"
    )
    unprovenanced_component_ids = sorted(
        cid for cid in current_ids if cid not in component_provenance
    )
    # Runs whose PARTIAL/FULL proof still backs a CURRENTLY SURVIVING component.
    component_run_ids = {p["run_id"] for p in component_provenance.values()}

    # ---- Blueprint <-> run linkage ---------------------------------------
    # F-01-C: the atomic LLM persistence writes the exact authoring run id onto
    # the blueprint (source_run_id). Prefer that identity over any recency
    # heuristic — a run that never wrote the blueprint can never be its author.
    source_run_id = getattr(blueprint, "source_run_id", None)
    parsed_by_run = {run.id: (run, block) for run, block in parsed}
    primary: tuple[Any, dict[str, Any]] | None = None
    identity_locked = source_run_id is not None
    if identity_locked:
        candidate = parsed_by_run.get(str(source_run_id))
        if (
            candidate is not None
            and candidate[1].get("blueprint_anchored", True) is not False
        ):
            try:
                if int(candidate[1].get("context_epoch", -1)) == bp_epoch:
                    primary = candidate
            except (TypeError, ValueError):
                primary = None
        # A set but unusable identity link is deliberately NOT repaired by a
        # recency guess (that would re-open the misattribution hole); it falls
        # through to the UNKNOWN result below.

    # Historical rows (source_run_id IS NULL): fall back to the newest anchored
    # block at the blueprint epoch. UNKNOWN-safe — a missing match yields UNKNOWN.
    if not identity_locked:
        for run, block in parsed:
            # Repair 02-B: a run that only persisted components under A01
            # protection (blueprint_anchored=False) is never the blueprint's
            # generator. Old blocks lack the field and default to anchored.
            if block.get("blueprint_anchored", True) is False:
                continue
            try:
                run_epoch = int(block.get("context_epoch", -1))
            except (TypeError, ValueError):
                continue
            if run_epoch != bp_epoch:
                continue
            primary = (run, block)
            break

    if primary is not None:
        run, block = primary
        state = block.get("state")
        if state not in INTEGRITY_STATES:
            state = "UNKNOWN"
        manifest = block.get("manifest") or {}
        source = block.get("source")
        # 时钟前进但无上游变化：蓝图/组件在生成后被人工编辑。
        bp_human = bool(blueprint.human_edited)
        solution_side_edited = current != bp_epoch and _solution_edited_after(
            db, project_id, bp_epoch
        )
        human_edited = bp_human or solution_side_edited

        # ---- B2-R4-F-01: grouped 方案必须从 Ledger 重算可信证明 ----
        # 不允许只把 AgentRun block 里的字符串（旧实现曾因时序问题固化 PARTIAL）
        # 当作最终状态：integrity_status() 对绑定 generation 的方案用
        # solution_integrity_v2.ledger_proof 重新核验 intake / process /
        # disposition / carryover / context_truncated 全部证据；block 状态只作为
        # 修复前历史数据的兜底，ledger 的缺口永远主导。
        generation_id = getattr(blueprint, "generation_id", None)
        ledger_state: str | None = None
        ledger_reasons: list[str] = []
        if generation_id:
            from app.models.solution_generation import SolutionGeneration
            from app.services.requirements import list_requirements
            from app.services.solution_grouping import derive_critical_set
            from app.services.solution_integrity_v2 import ledger_proof

            gen_row = db.get(SolutionGeneration, generation_id)
            reqs = list_requirements(db, project_id)
            if gen_row is not None:
                proof = ledger_proof(
                    db, generation_id=generation_id,
                    requirement_ids=[r.id for r in reqs],
                    critical_requirement_ids=[
                        req.id for req, _reason in derive_critical_set(reqs)
                    ],
                    context_truncated=bool(gen_row.context_truncated),
                    # F-03: dispositions must resolve to real persisted
                    # components of the current project.
                    component_ids={
                        str(c.id) for c in list_components(db, project_id)
                    },
                )
                ledger_state = proof["state"]
                ledger_reasons = proof["reasons"]
            else:
                ledger_state = "UNKNOWN"
                ledger_reasons = [f"generation {generation_id} not found"]
            source = f"ledger:{source}" if source else "ledger"

        if human_edited and state == "FULL":
            # 人工编辑后不再等同未编辑 FULL。
            state = "HUMAN_EDITED"

        # 当前仍存在由**其它运行**的 PARTIAL 生成实际持久化的组件 → PARTIAL 风险
        # 主导：旧 FULL/HUMAN_EDITED 蓝图证明不能掩盖后来增量加入的部分上下文
        # 组件，也不绕过人工编辑保护。与蓝图同一运行产生的 PARTIAL 组件无需重复
        # 升级（该蓝图证明本就是 PARTIAL）。
        cross_partial_ids = sorted(
            cid
            for cid, p in component_provenance.items()
            if p["state"] == "PARTIAL" and p.get("run_id") != run.id
        )
        reason_extra = ""
        if cross_partial_ids:
            state = "PARTIAL"
            if partial_manifest:
                manifest = partial_manifest
            if partial_source:
                source = partial_source
            reason_extra = (
                f" 当前保存方案中有 {len(cross_partial_ids)} 个组件由其它运行的部分"
                "上下文（PARTIAL）实际持久化，其需求关联缺少完整语义依据；旧的完整"
                "上下文/人工定稿蓝图证明不能覆盖这些增量组件。"
            )
        # grouped：ledger 是最终裁决者。block 的 FULL 永远不能掩盖 ledger 缺口；
        # ledger 的 FULL 才允许方案呈现 FULL（修复前历史 block=PARTIAL 且证据齐时，
        # 接入 ledger 后按真实证据给 FULL——这是"从 Ledger 重算"的本意，不是字符串
        # 替换）。
        if ledger_state is not None:
            if ledger_state in ("PARTIAL", "UNKNOWN"):
                state = ledger_state
                reason_extra = (
                    reason_extra
                    + " Ledger 重算（solution_integrity_v2）："
                    + ("；".join(ledger_reasons) if ledger_reasons else "证据不足")
                )
            elif ledger_state == "FULL" and human_edited:
                state = "HUMAN_EDITED"
            elif ledger_state == "FULL" and cross_partial_ids:
                state = "PARTIAL"
            else:
                state = "FULL"
        # Final Boundary Repair: 原 Blueprint 一旦由 PARTIAL 运行锚定，其部分上
        # 下文风险**只能**通过“可靠的完整上下文再生成”（新的 FULL 锚点块）或
        # “明确可审计的完整性确认依据”解除。以下情况都**不得**自动升级：
        #   - PARTIAL 蓝图 + 无组件 + 人工编辑；
        #   - PARTIAL 蓝图 + 原组件被人工删除（partial_component_ids 为空）；
        #   - PARTIAL 蓝图 + FULL 组件 rebuild，但 A01 仍保留原 PARTIAL 蓝图
        #     （蓝图锚点仍指向该 PARTIAL 块）。

        # F-03: 逐需求身份必须跨**所有对当前方案仍有贡献**的运行取并集——主蓝图
        # 锚点块，加上每个仍存活组件的来源块。多次 PARTIAL 增量生成时，早期运行
        # （锚点）与后续组件运行（anchor=False）各自压缩的需求都要保留可追溯：
        #   run1 compact RQ-0002 -> C1（锚点）；run2 compact RQ-0003 -> C2（组件）
        #   => compact = {RQ-0002, RQ-0003}，两者在 Coverage 都标 compact。
        # 已被 rebuild 删除的组件来源块不在 component_run_ids 中；被同 epoch 后续
        # 锚点运行整体覆盖的旧蓝图块也不是主锚点——它们的 compact 身份随之失效，
        # 不会拖累一次真正的完整上下文再生成。compact 优先于 full（同一需求只要在
        # 任一贡献运行中被压缩，就保留压缩风险）。
        contributing_blocks = [block]
        for other_run, other_block in parsed:
            if other_run.id in component_run_ids:
                contributing_blocks.append(other_block)
        compact_codes: set[str] = set()
        full_codes: set[str] = set()
        for contrib in contributing_blocks:
            cm = contrib.get("manifest") or {}
            compact_codes.update(str(c) for c in (cm.get("compact_requirement_codes") or []))
            full_codes.update(str(c) for c in (cm.get("full_requirement_codes") or []))
        full_codes -= compact_codes

        return {
            "state": state,
            "source": source,
            "reason": _reason_for(state, source, bp_epoch) + reason_extra,
            "context_epoch": current,
            "blueprint_epoch": bp_epoch,
            "run_id": run.id,
            "run_status": run.status,
            "compact_requirement_codes": sorted(compact_codes),
            "full_requirement_codes": sorted(full_codes),
            "manifest": manifest,
            "human_edited": human_edited,
            "partial_component_ids": partial_component_ids,
            "unprovenanced_component_ids": unprovenanced_component_ids,
            "component_provenance": component_provenance,
        }

    result = _empty_result(
        (
            "当前方案蓝图的生成时刻（freshness_epoch）与任何 Solution 运行记录"
            "都没有可证明的关联（历史运行无完整性锚点，或运行记录缺失），"
            "无法证明方案基于完整上下文。"
        ),
        blueprint_epoch=bp_epoch,
        context_epoch=current,
    )
    # UNKNOWN 蓝图下仍透出组件级 PARTIAL 风险（罕见但确定：锚点丢失而组件来源
    # 块仍在）。
    if partial_component_ids:
        result["state"] = "PARTIAL"
        result["reason"] = (
            result["reason"]
            + f" 另：{len(partial_component_ids)} 个现存组件可追溯到 PARTIAL 运行。"
        )
    # B2-R4-F-01: grouped 方案即使 integrity block 丢失（历史/异常），也必须从
    # Ledger 重算——不能因为找不到 block 就停在 UNKNOWN 而放过可证明的 FULL，
    # 更不能在没有证据时冒认 FULL。
    generation_id = getattr(blueprint, "generation_id", None)
    if generation_id and result["state"] != "PARTIAL":
        from app.models.solution_generation import SolutionGeneration
        from app.services.requirements import list_requirements
        from app.services.solution_grouping import derive_critical_set
        from app.services.solution_integrity_v2 import ledger_proof

        gen_row = db.get(SolutionGeneration, generation_id)
        reqs = list_requirements(db, project_id)
        if gen_row is not None:
            proof = ledger_proof(
                db, generation_id=generation_id,
                requirement_ids=[r.id for r in reqs],
                critical_requirement_ids=[
                    req.id for req, _reason in derive_critical_set(reqs)
                ],
                context_truncated=bool(gen_row.context_truncated),
                component_ids={
                    str(c.id) for c in list_components(db, project_id)
                },
            )
            if proof["state"] == "FULL":
                bp_human = bool(blueprint.human_edited)
                if bp_human:
                    result["state"] = "HUMAN_EDITED"
                    result["reason"] = (
                        "Ledger 重算证明该 grouped 方案证据完整（FULL），"
                        "但蓝图在生成后被人工编辑，按 HUMAN_EDITED 呈现。"
                    )
                else:
                    result["state"] = "FULL"
                    result["reason"] = (
                        "Ledger 重算证明该 grouped 方案基于完整上下文（FULL），"
                        "证据来自 Requirement Coverage Ledger。"
                    )
                result["manifest"] = {"grouped": True, "generation_id": generation_id}
            else:
                result["state"] = proof["state"]
                result["reason"] = (
                    result["reason"] + " Ledger 重算（solution_integrity_v2）："
                    + ("；".join(proof["reasons"]) if proof["reasons"] else "证据不足")
                )
    result["partial_component_ids"] = partial_component_ids
    result["unprovenanced_component_ids"] = unprovenanced_component_ids
    result["component_provenance"] = component_provenance
    return result
