"""B2-R4: grouped Solution generation — batch, merge, dispose, prove.

Flow (方案 C): deterministic domain grouping -> batches carrying requirement
FULL text -> per-batch intake evidence -> deterministic layered merge ->
final disposition per requirement -> completeness proof.

Merge is deterministic on purpose. "Association monotonicity" (D-03) — a
requirement linked at a lower layer stays linked at every higher layer — is a
property only a deterministic merge can guarantee; an LLM merge can drop a
UUID silently, which is exactly the failure the ledger exists to catch. No
AgentRun is fabricated for a merge that made no provider call; `merge_depth`
records how many layers carried the requirement instead.
"""
from __future__ import annotations

import json
import logging

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base_agent import estimate_tokens
from app.agents.solution_agent import SolutionAgent
from app.core.config import get_settings
from app.models.requirement_ledger import RequirementBatchIntake
from app.models.solution_generation import SolutionContextSegment, SolutionGeneration
from app.services import context_segmentation as cseg
from app.services import processing_proof as pproof
from app.services.intake_proof import INTAKE_FULL
from app.services.critical_carryover import (
    extract_critical_facts,
    landing_text_for,
    theme_terms_for,
    verify_carryover,
)
from app.services.delivery_basis import (
    build_deployment_basis,
    render_deployment_approach,
)
from app.services.priority_semantics import classify_requirement_semantics
from app.services.solution_component_summary import render_component_summary
from app.services.requirement_sources import (
    SOURCE_REF_BUDGET_LINE, disposition_source_catalog, disposition_source_context,
)
from app.services.solution_generation import (
    apply_intake_to_ledger,
    batch_index_of,
    build_batch_context,
    mark_failed,
    record_batch_intake,
    requirements_fingerprint,
    start_generation,
    upsert_ledger_row,
    wire_rows_for_run,
)
from app.services.solution_grouping import (
    build_batches,
    classify_domain,
    derive_critical_set,
    requirement_text,
)

logger = logging.getLogger(__name__)

BATCH_HEADER = (
    "以下为本批次需要完整处理的需求全文（每条均包含编号、优先级、标题、描述与原文依据）。"
    "必须为每一条需求给出明确承接：组件、或明确说明它落在方案的哪一部分。"
    # B2-5B-FIX-01 (S3): 高密度批次输出超长曾耗尽 continuation 预算并 fail-closed。
    # 批次输出以 components 为主；business_goal / solution_overview /
    # security_approach / deployment_approach / ai_approach 等叙述字段只写本
    # 批次新增的承接信息，不重复全局上下文已给出的内容，避免输出超长。
    "批次输出以 components 为主；business_goal / solution_overview / "
    "security_approach / deployment_approach / ai_approach 等叙述字段只写本批次"
    "新增的承接信息，不重复全局上下文已给出的内容，避免输出超长。"
)

# B2-R4-F-02: per-section inline budget for the global business context handed
# to every domain batch. A section that fits is inlined verbatim (zero extra
# calls). P0-02: a section that does NOT fit is no longer truncated — it is
# processed in controlled segments (see context_segmentation); the old
# bounded+truncate path remains only as a defensive fallback for inline mode.
_GLOBAL_SECTION_BUDGETS = dict(cseg.INLINE_SECTION_BUDGETS)

SYNTHESIS_TASK = "solution-synthesis"
DIGEST_TASK_PREFIX = "solution-context-digest"
ROLLUP_TASK_PREFIX = "solution-context-rollup"


def _bounded_section(title: str, items: list[str], budget_chars: int) -> tuple[str, dict]:
    """Deterministically bound a context section without silent truncation.

    Every dropped or cut part is reported in the returned manifest so the
    caller can prove coverage and set `context_truncated` when material input
    had to be compressed (B2-R4-F-02: never silently truncate).
    """
    manifest: dict = {"title": title, "items_total": len(items),
                      "included": 0, "truncated": 0, "dropped": 0,
                      "dropped_items": []}
    parts: list[str] = []
    remaining = budget_chars
    for item in items:
        if not item:
            continue
        if len(item) <= remaining:
            parts.append(item)
            manifest["included"] += 1
            remaining -= len(item)
            continue
        # Whole item dropped when it cannot even be cut meaningfully.
        if len(item) > budget_chars and not parts:
            cut = item[: budget_chars - 60]
            parts.append(cut + "\n……[客户材料超长，其余内容未进入模型]")
            manifest["truncated"] += 1
            manifest["dropped_items"].append(f"{title}#{manifest['included'] + 1}")
            remaining = 0
            continue
        manifest["dropped"] += 1
        manifest["dropped_items"].append(f"{title}#{manifest['included'] + 1}")
    text = ""
    if parts:
        text = f"\n[{title}]（来源证明见文末[上下文覆盖说明]）\n" + "\n".join(parts)
    return text, manifest


def build_grouped_global_context(*, project, customer_inputs: list | None,
                                 clarifications: list | None,
                                 risks: list | None,
                                 requirements: list | None = None) -> tuple[str, dict]:
    """Assemble the FULL business context that every batch must see (F-02).

    Sections: project goals, customer material, answered clarifications,
    risks, confirmed deployment basis (from `delivery_basis`) and integration
    boundary hints (customer material + integration-scope requirements). Each
    bounded section reports what was dropped in the manifest; the caller must
    set `context_truncated=True` when a section was dropped/cut, because then
    FULL may not be granted.

    Returns ``(text, manifest)`` — text carries the [输入形态] marker consumed
    by the solution prompt (v3), manifest is the provenance of coverage.
    """
    manifest: dict = {"sections": {}}
    parts: list[str] = ["[输入形态] 批次承接（全局业务上下文 + 本批次需求全文）"]

    if project is not None and getattr(project, "goals", None):
        parts.append("[项目目标]\n" + str(project.goals))
        manifest["sections"]["goals"] = {"items_total": 1, "included": 1}

    customer_lines: list[str] = []
    for item in customer_inputs or []:
        title = getattr(item, "title", "") or ""
        content = getattr(item, "content", "") or ""
        if not content:
            continue
        customer_lines.append(f"《{title}》\n{content}")
    text, cov = _bounded_section(
        "客户原始材料", customer_lines,
        _GLOBAL_SECTION_BUDGETS["customer_inputs"],
    )
    if text:
        parts.append(text)
    manifest["sections"]["customer_inputs"] = cov
    if cov["truncated"] or cov["dropped"]:
        manifest.setdefault("truncated", []).append("customer_inputs")

    answered = [
        f"Q：{c.question}\nA：{c.answer}"
        for c in (clarifications or [])
        if getattr(c, "status", "") == "answered" and c.answer
    ]
    text, cov = _bounded_section(
        "已答澄清", answered, _GLOBAL_SECTION_BUDGETS["clarifications"],
    )
    if text:
        parts.append(text)
    manifest["sections"]["clarifications"] = cov
    if cov["truncated"] or cov["dropped"]:
        manifest.setdefault("truncated", []).append("clarifications")

    risk_lines = [
        f"[{getattr(r, 'severity', 'medium')}] {getattr(r, 'title', '')}"
        + (f"：{r.description}" if getattr(r, "description", None) else "")
        for r in (risks or [])
    ]
    text, cov = _bounded_section(
        "风险登记", risk_lines, _GLOBAL_SECTION_BUDGETS["risks"],
    )
    if text:
        parts.append(text)
    manifest["sections"]["risks"] = cov
    if cov["truncated"] or cov["dropped"]:
        manifest.setdefault("truncated", []).append("risks")

    # Deployment basis: only facts grounded in inputs/requirements/clarifications
    # (delivery_basis determinism); anything pending stays pending.
    try:
        basis = build_deployment_basis(customer_inputs or [], requirements or [])
        approach = render_deployment_approach(basis)
        if approach:
            parts.append("[已确认部署约束]\n" + approach)
            manifest["sections"]["deployment_basis"] = {
                "items_total": 1, "included": 1,
                "confirmed_locations": basis.get("confirmed_locations", []),
                "pending": bool(basis.get("pending_confirmations")),
            }
    except Exception:  # pragma: no cover - grounding must never break intake
        logger.exception("deployment basis assembly failed")

    if manifest.get("truncated"):
        parts.append(
            "[上下文覆盖说明] 以下内容因预算受限被压缩（见各节来源证明），"
            "相关部分不得据此判定为已完整处理："
            + "、".join(manifest["truncated"])
        )
    return "\n\n".join(parts), manifest


# ---------------------------------------------------------------------------
# P0-02: controlled segmentation of oversized business context
# ---------------------------------------------------------------------------


_SECTION_TITLES = {
    "customer_inputs": "客户原始材料",
    "clarifications": "已答澄清",
    "risks": "必要风险",
}

# When packing segment digests into one rollup run, leave headroom for prompt
# + anchor markers under the digest chunk budget.
_ROLLUP_PACK_HEADROOM = 1500
# Rollup segment rows share the (generation, section) unique namespace with
# digest chunks; a high index base keeps the two layers disjoint and auditable.
_ROLLUP_ROW_INDEX_BASE = 100_000


def _first_initial_wire_id(db: Session, run_id: str) -> str | None:
    rows = wire_rows_for_run(db, run_id)
    initial = [r for r in rows if (r.purpose or "initial") == "initial"]
    return str(initial[0].id) if initial else None


def _run_section_segments(
    db: Session,
    *,
    generation_id: str,
    project_id: str,
    section: str,
    units: list[dict],
    batch_run_ids: list[str],
) -> dict:
    """Process every chunk of one oversized section, with full-wire proof.

    Returns a section result. On any unproved segment the section result is
    marked incomplete with reasons; the caller turns that into a failed
    generation (no blueprint) rather than a false FULL.

    C-01: digest/rollup runs use their OWN agents (``ContextDigestAgent`` /
    ``ContextRollupAgent``) with a real ``ContextDigest`` output Schema — the
    digest JSON passes the BaseAgent validation/repair/audit path instead of
    being silently dropped by the SolutionPlan schema. C-02: every segment row
    persists the FULL chunk bytes (``chunk_text``) so ``ledger_proof`` can
    re-verify the wire against the actual persisted input.
    """
    from app.agents.solution_agent import ContextDigestAgent, ContextRollupAgent

    digest_agent = ContextDigestAgent()
    rollup_agent = ContextRollupAgent()
    chunk_budget = cseg.CHUNK_CHAR_BUDGETS[section]
    chunks = cseg.plan_chunks(units, chunk_budget=chunk_budget)
    reasons: list[str] = []
    # (final_anchor, final_conclusion)
    blocks: list[tuple[str, str]] = []
    segment_payloads: list[dict] = []
    rollup_payloads: list[dict] = []
    complete = True

    def failed_section() -> dict:
        return {"section": section, "complete": False, "planned": len(chunks),
                "blocks": [], "segments": segment_payloads, "rollups": rollup_payloads,
                "reasons": reasons}

    for idx, chunk in enumerate(chunks):
        anchor = cseg.segment_anchor(section, idx)
        prompt = cseg.digest_prompt(section, anchor, chunk["text"])
        try:
            status, data, run = digest_agent.run_llm(
                db, project_id, f"{DIGEST_TASK_PREFIX}:{section}:{idx}",
                prompt, max_tokens=digest_agent.max_output_tokens,
            )
        except HTTPException as exc:
            # Fail closed: a digest agent that exhausts repair and raises 502
            # must be recorded as an unprocessed segment (generation -> failed),
            # never leak as an uncommitted `running` generation.
            complete = False
            reasons.append(f"{anchor}: digest agent failed ({exc.status_code})")
            db.add(SolutionContextSegment(
                generation_id=generation_id,
                project_id=project_id,
                section=section,
                section_index=idx,
                sources=chunk["sources"],
                chunk_text=chunk["text"],
                chunk_chars=len(chunk["text"]),
                chunk_sha256=cseg._sha256(chunk["text"]),
                split_source=any(int(s.get("parts", 1)) > 1
                                 for s in chunk["sources"]),
                status="failed",
                agent_run_id=None,
                wire_id=None,
                task=f"{DIGEST_TASK_PREFIX}:{section}:{idx}",
                digest={},
                detail={"wire_reason": "digest agent failed",
                        "run_status": "failed"},
            ))
            db.commit()  # independent short transaction: audit survives failure
            return failed_section()
        batch_run_ids.append(run.id)
        digest = pproof.substantive_digest(data)
        wire_ok, wire_reason = cseg.verify_full_chunk_on_wire(db, run.id,
                                                              chunk["text"], anchor)
        substantive = bool(digest) and cseg.is_substantive_digest(digest)
        if status != "success":
            wire_ok = False
            wire_reason = f"digest run status={status}"

        if wire_ok and substantive:
            seg_status = "processed"
        else:
            seg_status = "truncated" if not wire_ok else "failed"
            complete = False
            reasons.append(f"{anchor}: {wire_reason or 'non-substantive digest output'}")

        split_source = any(int(s.get("parts", 1)) > 1 for s in chunk["sources"])
        row = SolutionContextSegment(
            generation_id=generation_id,
            project_id=project_id,
            section=section,
            section_index=idx,
            sources=chunk["sources"],
            chunk_text=chunk["text"],
            chunk_chars=len(chunk["text"]),
            chunk_sha256=cseg._sha256(chunk["text"]),
            split_source=split_source,
            status=seg_status,
            agent_run_id=run.id,
            wire_id=_first_initial_wire_id(db, run.id),
            task=f"{DIGEST_TASK_PREFIX}:{section}:{idx}",
            digest={"digest": digest},
            detail={"wire_reason": wire_reason, "substantive": substantive,
                    "run_status": status},
        )
        db.add(row)
        db.commit()  # independent short transaction: audit survives failure

        if not wire_ok or not substantive:
            return failed_section()

        if wire_ok and substantive:
            blocks.append((anchor, digest))
            segment_payloads.append({"anchor": anchor, "run_id": run.id,
                                     "digest": digest})

    # Optional single-level rollup when conclusions exceed the inline digest
    # budget handed to every domain batch.
    total = sum(len(text) for _, text in blocks)
    if total <= cseg.DIGEST_INLINE_BUDGETS[section]:
        return {"section": section, "complete": True, "planned": len(chunks),
                "blocks": blocks, "segments": segment_payloads,
                "rollups": rollup_payloads, "reasons": []}

    pack_budget = max(2000, chunk_budget - _ROLLUP_PACK_HEADROOM)
    final_blocks: list[tuple[str, str]] = []
    packs: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    current_len = 0
    for anchor, digest in blocks:
        if current and current_len + len(digest) > pack_budget:
            packs.append(current)
            current = []
            current_len = 0
        current.append((anchor, digest))
        current_len += len(digest)
    if current:
        packs.append(current)

    for ridx, pack in enumerate(packs):
        anchor = cseg.rollup_anchor(section, 0, ridx)
        prompt = cseg.rollup_prompt(section, anchor, pack)
        try:
            status, data, run = rollup_agent.run_llm(
                db, project_id, f"{ROLLUP_TASK_PREFIX}:{section}:{ridx}",
                prompt, max_tokens=rollup_agent.max_output_tokens,
            )
        except HTTPException as exc:
            # Fail closed: a rollup agent that exhausts repair and raises 502
            # must be recorded as an unprocessed rollup (generation -> failed).
            complete = False
            reasons.append(f"{anchor}: rollup agent failed ({exc.status_code})")
            db.add(SolutionContextSegment(
                generation_id=generation_id,
                project_id=project_id,
                section=section,
                section_index=_ROLLUP_ROW_INDEX_BASE + ridx,
                sources=[{"child_anchor": a} for a, _ in pack],
                chunk_text=prompt,
                chunk_chars=len(prompt),
                chunk_sha256=cseg._sha256(prompt),
                split_source=False,
                status="failed",
                agent_run_id=None,
                wire_id=None,
                task=f"{ROLLUP_TASK_PREFIX}:{section}:{ridx}",
                digest={},
                detail={"child_anchors": [a for a, _ in pack],
                        "run_status": "failed"},
            ))
            db.commit()
            return failed_section()
        batch_run_ids.append(run.id)
        conclusion = pproof.substantive_digest(data)
        children_ok, child_reasons = cseg.verify_children_on_wire(db, run.id, pack)
        substantive = bool(conclusion) and cseg.is_substantive_digest(conclusion)
        if status != "success":
            children_ok = False
            child_reasons.append(f"rollup run status={status}")
        if not children_ok or not substantive:
            complete = False
            reasons.append(
                f"{anchor}: " + ("; ".join(child_reasons) or "non-substantive rollup output")
            )
            return failed_section()
        final_blocks.append((anchor, conclusion))
        # Persist the rollup as its own auditable segment row. A high index
        # base keeps it clear of the per-chunk unique (section, section_index)
        # constraint while `task` marks it as a rollup layer.
        db.add(SolutionContextSegment(
            generation_id=generation_id,
            project_id=project_id,
            section=section,
            section_index=_ROLLUP_ROW_INDEX_BASE + ridx,
            sources=[{"child_anchor": a} for a, _ in pack],
            chunk_text=prompt,
            chunk_chars=len(prompt),
            chunk_sha256=cseg._sha256(prompt),
            split_source=False,
            status="processed",
            agent_run_id=run.id,
            wire_id=_first_initial_wire_id(db, run.id),
            task=f"{ROLLUP_TASK_PREFIX}:{section}:{ridx}",
            digest={"digest": conclusion},
            detail={"child_anchors": [a for a, _ in pack],
                    "wire_reasons": child_reasons, "substantive": True},
        ))
        db.commit()
        rollup_payloads.append({
            "anchor": anchor, "run_id": run.id,
            "child_anchors": [a for a, _ in pack],
        })

    return {"section": section, "complete": complete, "planned": len(chunks),
            "blocks": final_blocks, "segments": segment_payloads,
            "rollups": rollup_payloads, "reasons": reasons}


def _render_section_conclusions(result: dict) -> str:
    title = _SECTION_TITLES.get(result["section"], result["section"])
    n = result["planned"]
    lines = [
        f"[{title}·分段处理结论（共 {n} 段，已全部完整处理并通过 wire 校验，"
        "未完整处理时不会进入此处）]",
    ]
    for anchor, conclusion in result["blocks"]:
        lines.append(f"{anchor}\n{conclusion}")
    if result.get("rollups"):
        lines.append("（上述结论来自分段综合，每个综合锚点覆盖其下列出的全部分段锚点）")
    return "\n".join(lines)


def build_context_for_batches(
    db: Session,
    *,
    generation_id: str,
    project,
    customer_inputs,
    clarifications,
    risks,
    requirements,
    deployment_basis: dict,
    batch_run_ids: list[str],
) -> tuple[str, dict]:
    """Assemble the global context handed to every domain batch.

    Sections that fit are inlined verbatim (legacy zero-cost path). Sections
    that do not fit are processed in controlled segments and replaced by their
    proven conclusions. Returns ``(global_context, completeness_partial)``.

    C-01: segmentation runs its own digest/rollup agents with a real
    ``ContextDigest`` Schema (no caller-supplied agent).
    """
    partials: list[dict] = []
    section_results: list[dict] = []
    rendered_sections: list[str] = []
    inline_truncated = False

    for section in ("customer_inputs", "clarifications", "risks"):
        units = cseg.section_units(
            section, customer_inputs=customer_inputs,
            clarifications=clarifications, risks=risks,
        )
        inline_budget = _GLOBAL_SECTION_BUDGETS[section]
        if not units or not cseg.needs_segmentation(units, inline_budget=inline_budget):
            text, manifest = _bounded_section(
                _SECTION_TITLES[section], [u["text"] for u in units], inline_budget,
            )
            if manifest.get("truncated") or manifest.get("dropped"):
                # Defensive: should be unreachable after needs_segmentation();
                # never let a cut inline section silently count as complete.
                inline_truncated = True
            rendered_sections.append(
                f"[{_SECTION_TITLES[section]}]\n{text}" if text else ""
            )
            continue
        result = _run_section_segments(
            db, generation_id=generation_id, project_id=project.id,
            section=section, units=units, batch_run_ids=batch_run_ids,
        )
        section_results.append(result)
        if result["complete"]:
            rendered_sections.append(_render_section_conclusions(result))
        else:
            partials.append(result)
            # Even on failure, render a clearly-marked placeholder so the run
            # cannot silently proceed as if the section existed.
            rendered_sections.append(
                f"[{_SECTION_TITLES[section]}·分段处理未完成："
                f"{'; '.join(result['reasons'][:3])}]"
            )
            # An incomplete section already prevents generation. Do not pay
            # for another section after an unrecoverable context failure.
            break

    # Direct runner-level callers may omit `project`; never crash on it.
    project_goal = ""
    if project is not None:
        project_goal = (
            getattr(project, "goals", None)
            or getattr(project, "background", None)
            or getattr(project, "name", "")
            or ""
        )
    lines = [
        "[输入形态] 全局业务上下文（分组生成，每批次都能看到完整需求全文 + 以下全局事实）",
        f"[项目目标]\n{project_goal}",
        *[s for s in rendered_sections if s],
        "[已确认部署约束]",
        render_deployment_approach(deployment_basis),
    ]
    return "\n\n".join(lines), {
        "sections": section_results, "partials": partials,
        "inline_truncated": inline_truncated,
    }


def synthesis_component_summary(fragments: list[list[dict]], *, token_budget: int = 30000,
                                reserved_text: str = "", global_context: str = "") -> str:
    """Pass actual generated obligations and their source IDs, not names only."""
    return render_component_summary(fragments, token_budget=token_budget,
                                    reserved_text=reserved_text, global_context=global_context)


def build_synthesis_context(*, global_context: str, batches_summary: str,
                            narratives: list[str], source_handoffs: list[str] | None = None) -> str:
    """Context for the global synthesis batch (F-02).

    The synthesis batch must synthesize the global ten-section plan from the
    REAL business input (global context) plus the per-batch outcomes — never
    from an empty form. Its wire records are the provenance for the global
    fields.
    """
    narrative_block = "\n".join(narratives)
    return (
        "[输入形态] 全局综合（各批次成果摘要 + 全局业务上下文）\n"
        "[全局业务上下文]\n" + global_context +
        "\n\n[各批次成果摘要]\n" + (batches_summary or "（各批次组件清单见下）") +
        "\n\n[批次承接说明]\n" + (narrative_block or "（无批次叙述）") +
        (("\n\n[批次来源定位与承接记录（input_sources为系统原始来源，其他为模型记录；仅作综合输入）]\n" + "\n".join(source_handoffs))
         if source_handoffs else "") +
        "\n\n请基于以上真实业务输入输出全局十节方案（components 可为空数组）；"
        "不编造物理部署位置；未确认事项写入 open_decisions；"
        "不得遗漏关键 SLA、团队与 PM 资质要求。"
        "最终 solution_overview 必须逐级承诺 SLA 的响应、到场、恢复/解决时限及替代处理方案，"
        "逐条保留 requirement_dispositions 的真实需求标识与来源；不能仅概述分级机制或引用原文。"
        "下方每一个 @@SEGMENT/@@ROLLUP 分段锚点代表一份已完整处理的业务上下文分段，"
        "其关键约束必须进入全局方案；每一个 @@BATCH 锚点代表一个已处理批次，"
        "其成果不得静默遗漏。"
    )


def _merge_components(fragments: list[list[dict]]) -> list[dict]:
    merged: dict[tuple[str, str], dict] = {}
    for fragment in fragments:
        for item in fragment:
            key = (str(item.get("name") or "").strip(), str(item.get("type") or "").strip())
            if not key[0]:
                continue
            existing = merged.get(key)
            if existing is None:
                merged[key] = dict(item)
                continue
            existing_ids = list(existing.get("related_requirement_ids") or [])
            for rid in item.get("related_requirement_ids") or []:
                if rid not in existing_ids:
                    existing_ids.append(rid)
            existing["related_requirement_ids"] = existing_ids
            caps = list(existing.get("capabilities") or [])
            for cap in item.get("capabilities") or []:
                if cap not in caps:
                    caps.append(cap)
            existing["capabilities"] = caps
            for field_name in ("description", "responsibility", "purpose"):
                incoming = item.get(field_name)
                current = existing.get(field_name)
                if incoming and (not current or len(str(incoming)) > len(str(current))):
                    existing[field_name] = incoming
            if not existing.get("technology") and item.get("technology"):
                existing["technology"] = item.get("technology")
    return list(merged.values())


def _disposition_for(requirement, component_ids_by_requirement: dict[str, str],
                     narrative: str, customer_inputs) -> tuple[str, str | None, str]:
    """Legal destination for a requirement (D-03).

    A requirement with no technical component is NOT an error: it may live in
    the blueprint narrative, a customer constraint, a clarification or a
    scored preference. `orphaned` is the only failing outcome.
    """
    component_id = component_ids_by_requirement.get(requirement.id)
    if component_id:
        return "component", component_id, f"solution_components:{component_id}"
    try:
        verdict = classify_requirement_semantics(requirement, customer_inputs or [])
        if verdict.kind == "scored_preference":
            return "scored_preference", None, "投标评分条件，不构成交付硬约束"
    except Exception:  # pragma: no cover - semantics must never break the ledger
        logger.exception("semantics classification failed for %s", requirement.id)
    if requirement.code and requirement.code in narrative:
        return "blueprint_narrative", None, "在方案叙述中被引用"
    return "orphaned", None, "未在任何合法去向中出现"


def run_grouped_generation(db: Session, *, project_id: str, requirements: list,
                           customer_inputs: list | None, snapshot_epoch: int,
                           context_truncated: bool = False,
                           project=None, clarifications: list | None = None,
                           risks: list | None = None) -> dict:
    """Run the grouped pipeline. Returns plan, components, generation, proof.

    The caller persists blueprint/components inside ONE transaction together
    with `generation.status='succeeded'`; until then the generation is not
    `succeeded` and therefore cannot back any proof (D-02/D-04).

    B2-R4-F-02 / P0-02: every batch carries the FULL global business context
    (project goals, customer material, answered clarifications, risks,
    deployment basis). Oversized customer material / clarifications / risks are
    no longer bounded-and-truncated: they are processed in controlled segments
    (each chunk in FULL on its own wire-audited provider run), optionally
    rolled up, and their proven conclusions + anchors are handed to every batch
    and the synthesis run. After the domain/critical batches a dedicated global
    synthesis batch (task=`solution-synthesis`) produces the ten-section global
    plan; its ACTUAL wire request is independently verified (every segment /
    batch anchor and every conclusion present, no truncation note), so a
    second-stage prompt cut has its own evidence and blocks FULL.

    P0-01: `process_ok` is never stamped. It is derived per requirement from
    real, substantive batch/synthesis outputs (see processing_proof).
    """
    settings = get_settings()
    budget_tokens, max_items = (
        settings.solution_batch_token_budget,
        settings.solution_batch_max_requirements,
    )

    generation = start_generation(
        db, project_id=project_id, requirements=requirements,
        snapshot_epoch=snapshot_epoch, strategy="grouped",
    )
    critical_ids = {req.id for req, _reason in derive_critical_set(requirements)}
    agent = SolutionAgent()
    # 旧S2保留冻结分批协议。其他路径为JSON结构和全局叙述留1024估算
    # token，使用剩余单次输出空间约束批次；估算不等于Provider分词保证。
    output_budget = (
        None if settings.llm_retest_mode and settings.llm_retest_profile == "s2"
        else max(1, agent.batch_max_output_tokens - 1024)
    )
    batches = build_batches(
        requirements,
        batch_token_budget=budget_tokens,
        batch_max_requirements=max_items,
        estimate=estimate_tokens,
        per_requirement_overhead=estimate_tokens(SOURCE_REF_BUDGET_LINE),
        batch_output_token_budget=output_budget,
    )
    if output_budget is not None and any(b.estimated_tokens > output_budget for b in batches):
        mark_failed(db, generation, "single requirement exceeds the estimated response/repair capacity; no Provider call sent")
        return {"status": "failed", "generation": generation, "components": [], "plan": {},
                "author_run": None, "proof": None, "context_truncated": False,
                "global_context_manifest": {"truncated": False, "capacity_error": True}}
    deployment_basis = build_deployment_basis(
        customer_inputs, requirements, clarifications
    )

    batch_run_ids: list[str] = []

    # ---- P0-02: controlled segmentation happens BEFORE domain batches so a
    # failed/unproved segment fails fast (no blueprint, false FULL impossible).
    global_context, ctx_info = build_context_for_batches(
        db, generation_id=generation.id, project=project,
        customer_inputs=customer_inputs, clarifications=clarifications, risks=risks,
        requirements=requirements, deployment_basis=deployment_basis,
        batch_run_ids=batch_run_ids,
    )
    segment_failure_reasons: list[str] = []
    for partial in ctx_info.get("partials", []):
        segment_failure_reasons.extend(partial.get("reasons", []))
    if ctx_info.get("inline_truncated"):
        segment_failure_reasons.append("an inline context section was cut")
    context_truncated = context_truncated or bool(segment_failure_reasons)
    generation.context_truncated = context_truncated
    db.add(generation)
    db.commit()  # independent short transaction, before domain provider calls

    if segment_failure_reasons:
        mark_failed(
            db, generation,
            "business context was not completely processed: "
            + "; ".join(segment_failure_reasons[:5]),
        )
        return {
            "status": "failed",
            "generation": generation,
            "components": [],
            "plan": {},
            "proof": None,
            "global_context_manifest": {"truncated": True,
                                        "reasons": segment_failure_reasons},
            "context_truncated": True,
        }

    if output_budget is not None:
        # 用实际全局上下文计算剩余输入空间；不能依靠后续_fit_prompt裁剪需求。
        input_room = (settings.llm_max_prompt_tokens - estimate_tokens(agent._prompt())
                      - estimate_tokens(global_context) - estimate_tokens(BATCH_HEADER) - 128)
        if input_room <= 0:
            mark_failed(db, generation, "global context leaves no complete batch input room")
            return {"status": "failed", "generation": generation, "components": [], "plan": {},
                    "author_run": None, "proof": None, "context_truncated": False,
                    "global_context_manifest": {"truncated": False, "capacity_error": True}}
        batches = build_batches(
            requirements, batch_token_budget=min(budget_tokens, input_room),
            batch_max_requirements=max_items, estimate=estimate_tokens,
            per_requirement_overhead=estimate_tokens(SOURCE_REF_BUDGET_LINE),
            batch_output_token_budget=output_budget,
        )
        if any(b.estimated_tokens > min(input_room, output_budget) for b in batches):
            mark_failed(db, generation, "single requirement exceeds complete batch input/output room")
            return {"status": "failed", "generation": generation, "components": [], "plan": {},
                    "author_run": None, "proof": None, "context_truncated": False,
                    "global_context_manifest": {"truncated": False, "capacity_error": True}}

    # Final context anchors/conclusions that must reach the synthesis wire.
    context_anchors: list[str] = []
    context_conclusions: list[str] = []
    section_stats: dict[str, dict] = {}
    rollup_records: list[dict] = []
    for result in ctx_info.get("sections", []):
        planned = result.get("planned", 0)
        processed = len(result.get("segments", []))
        section_stats[result["section"]] = {"planned": planned, "processed": processed}
        # `blocks` already holds the FINAL anchors for this section: segment
        # anchors when no rollup was needed, otherwise rollup anchors (whose
        # wire independently proves every child segment anchor + digest).
        for anchor, conclusion in result.get("blocks", []):
            context_anchors.append(anchor)
            context_conclusions.append(conclusion)
        for rollup in result.get("rollups", []):
            rollup_records.append(rollup)

    # One fragment per batch: a list of components produced by that batch.
    fragments: list[list[dict]] = []
    narratives: list[str] = []
    disposition_records: list[dict] = []
    source_handoffs: list[str] = []
    # P0-01: real outputs per run, used to derive processing attribution.
    outputs_by_run: dict[str, pproof.RunOutput] = {}
    last_run = None
    failed = False

    # B2-R4-F-06: batches run SERIALLY (correctness + replayable audit over
    # throughput). Each batch is its own short transaction: `run_llm` commits
    # the AgentRun + wire rows after the provider call, `record_batch_intake`
    # commits the intake rows, and the incremental `batch_run_ids` update
    # commits below — so a failing batch rolls back nothing that belongs to an
    # earlier batch, and no database lock is held across a provider call (the
    # only row lock, in the Solution agent, is taken in the brief persistence
    # phase). Real serial cost: wall-clock ≈ Σ batch provider latency + one
    # global synthesis call; ~30 batches × ~40 s ≈ 20 min at 838 requirements.
    failed_batches: list[str] = []
    for batch in batches:
        context = (
            global_context + "\n\n" +
            build_batch_context(batch.requirements, header=BATCH_HEADER, source_references=False)
        )
        task = f"solution-batch:{batch.batch_id}"
        try:
            status, data, run = agent.run_llm(
                db, project_id, task, context, max_tokens=agent.batch_max_output_tokens,
            )
        except Exception as exc:  # noqa: BLE001 - isolate batch fault so earlier work is preserved
            logger.exception("batch %s failed; continuing remaining batches", batch.batch_id)
            failed_batches.append(f"{batch.batch_id}: {exc}")
            continue

        wire_rows = wire_rows_for_run(db, run.id)
        record_batch_intake(
            db, generation_id=generation.id, project_id=project_id, batch=batch,
            agent_run_id=run.id, wire_rows=wire_rows,
            batch_status=("success" if status == "success" else status),
        )
        batch_run_ids.append(run.id)
        generation.batch_run_ids = list(batch_run_ids)
        last_run = run
        db.commit()

        if status != "success":
            failed_batches.append(f"{batch.batch_id}: status={status}")
            continue
        batch_components = list(data.get("components") or [])
        batch_narrative_parts = []
        from app.services.solution_semantics import disposition_narrative

        batch_records = list(data.get("requirement_dispositions") or [])
        disposition_records.extend(batch_records)
        source_catalog = disposition_source_catalog(batch_records, batch.requirements)
        if source_catalog:
            source_handoffs.append(source_catalog)
        handoff = disposition_source_context(batch_records, requirements)
        if handoff:
            source_handoffs.append(handoff)
        batch_narrative_parts.append(disposition_narrative(batch_records, requirements))
        for key in ("business_goal", "solution_overview", "security_approach",
                    "deployment_approach", "ai_approach"):
            value = data.get(key)
            if value:
                batch_narrative_parts.append(str(value))
        batch_narrative = "\n".join(batch_narrative_parts)
        # P0-01: retain the REAL output of this successful run for deterministic
        # processing attribution (never a blanket process_ok=True).
        outputs_by_run[run.id] = pproof.RunOutput(
            run_id=run.id, task=task, components=batch_components,
            narrative_text=batch_narrative,
        )
        fragments.append(batch_components)
        # P0-02: the batch anchor + outcome handed to synthesis must be
        # verifiable on the synthesis wire (no batch silently omitted).
        narratives.append(
            f"{cseg.batch_anchor(batch.batch_id)} 批次 {batch.batch_id}\n"
            + batch_narrative
        )

    if failed_batches and not fragments:
        mark_failed(db, generation, "all batches failed: " + "; ".join(failed_batches[:3]))
        failed = True
    if failed:
        return {
            "status": "failed",
            "generation": generation,
            "components": [],
            "plan": {},
            "proof": None,
            "global_context_manifest": {"truncated": context_truncated},
            "context_truncated": context_truncated,
        }

    # Global synthesis batch: pass clean human-readable component summaries
    # (no custom @a@ LZ77 dictionary compression fed to the LLM).
    compact_components = [
        {
            "name": c.get("name"),
            "type": c.get("type"),
            "purpose": c.get("purpose") or c.get("description"),
            "technology": c.get("technology"),
            "related_requirement_ids": c.get("related_requirement_ids", []),
        }
        for batch_list in fragments
        for c in batch_list
    ]
    batches_summary = json.dumps(compact_components, ensure_ascii=False)
    synthesis_context = build_synthesis_context(
        global_context=global_context, batches_summary=batches_summary,
        narratives=narratives,
        source_handoffs=source_handoffs,
    )
    synthesis_plan: dict = {}
    try:
        status, data, run = agent.run_llm(
            db, project_id, SYNTHESIS_TASK, synthesis_context,
            max_tokens=agent.batch_max_output_tokens,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("synthesis batch failed")
        mark_failed(db, generation, f"{SYNTHESIS_TASK} raised: {exc}")
        return {
            "status": "failed",
            "generation": generation,
            "components": [],
            "plan": {},
            "proof": None,
            "global_context_manifest": {"truncated": context_truncated},
            "context_truncated": context_truncated,
        }
    if status != "success":
        mark_failed(db, generation, f"{SYNTHESIS_TASK} status={status}")
        return {
            "status": "failed",
            "generation": generation,
            "components": [],
            "plan": {},
            "proof": None,
            "global_context_manifest": {"truncated": context_truncated},
            "context_truncated": context_truncated,
        }
    # Synthesis does not carry requirement text, so no RequirementBatchIntake;
    # its wire audit + AgentRun are the provenance for the global fields.
    batch_run_ids.append(run.id)
    generation.batch_run_ids = list(batch_run_ids)
    last_run = run
    db.commit()

    # P0-02: independently verify the synthesis run's ACTUAL wire request.
    # build_synthesis_context is only the INITIAL prompt; BaseAgent._fit_prompt
    # may cut it a second time. The recorded wire is the truth: every context
    # (segment/rollup) anchor + conclusion and every domain batch anchor must be
    # present on a non-truncated request. Any failure is an incompleteness, not
    # a warning — fail the generation (no blueprint, FULL impossible).
    synthesis_batch_anchors = [cseg.batch_anchor(b.batch_id) for b in batches]
    synthesis_wire_ok, synthesis_wire_info = cseg.verify_synthesis_wire(
        db, run_id=run.id, anchors=context_anchors,
        conclusions=context_conclusions, batch_anchors=synthesis_batch_anchors,
    )
    if not synthesis_wire_ok:
        # Persist the independent wire-failure proof so the failed generation
        # is replayable from the DB (not only from the status detail string).
        generation.context_completeness = {
            "complete": False,
            "planned_segments": sum(s.get("planned", 0) for s in section_stats.values()),
            "processed_segments": sum(s.get("processed", 0) for s in section_stats.values()),
            "sections": section_stats,
            "rollups": rollup_records,
            "synthesis": synthesis_wire_info,
            "reasons": synthesis_wire_info.get("reasons", []),
        }
        db.add(generation)
        db.commit()
        mark_failed(
            db, generation,
            f"{SYNTHESIS_TASK} wire incomplete: "
            + "; ".join(synthesis_wire_info.get("reasons", [])[:5]),
        )
        return {
            "status": "failed",
            "generation": generation,
            "components": [],
            "plan": {},
            "proof": None,
            "global_context_manifest": {
                "truncated": True, "reasons": synthesis_wire_info.get("reasons", []),
            },
            "context_truncated": True,
        }

    synthesis_narrative_parts: list[str] = []
    from app.services.solution_semantics import disposition_narrative

    synthesis_records = list(data.get("requirement_dispositions") or [])
    disposition_records.extend(synthesis_records)
    non_component_output = disposition_narrative(synthesis_records, requirements)
    synthesis_narrative_parts.append(non_component_output)
    if non_component_output:
        narratives.append(non_component_output)
    for key in ("business_goal", "solution_overview", "security_approach",
                "deployment_approach", "ai_approach"):
        value = data.get(key)
        if value:
            synthesis_narrative_parts.append(str(value))
            narratives.append(str(value))
    outputs_by_run[run.id] = pproof.RunOutput(
        run_id=run.id, task=SYNTHESIS_TASK,
        components=list(data.get("components") or []),
        narrative_text="\n".join(synthesis_narrative_parts),
    )
    synthesis_run_id = run.id
    for key in ("business_goal", "design_principles", "solution_overview",
                "key_integrations", "security_approach", "deployment_approach",
                "ai_approach", "key_assumptions", "open_decisions", "requirement_dispositions"):
        synthesis_plan[key] = data.get(key)
    synthesis_plan["requirement_dispositions"] = disposition_records
    synthesis_components = list(data.get("components") or [])
    if synthesis_components:
        fragments.append(synthesis_components)

    merged = _merge_components(fragments)
    narrative = "\n".join(narratives)

    # B2-R4 Final Proof Contract: a provider may legally answer with RQ codes
    # (the solution prompt allows compact references), so the runner must map
    # codes -> current-generation UUIDs before dispositions are recorded —
    # otherwise every compact-reference component orphans its requirements.
    # This mirrors the A03 mapping the Solution agent applies at persistence
    # time; ids that resolve to nothing in THIS generation are dropped.
    code_to_id = {r.code: r.id for r in requirements}
    project_requirement_ids = {r.id for r in requirements}
    component_ids_by_requirement: dict[str, str] = {}
    for component in merged:
        component["related_requirement_ids"] = list(dict.fromkeys(
            str(code_to_id.get(str(rid), rid))
            for rid in component.get("related_requirement_ids") or []
            if str(code_to_id.get(str(rid), rid)) in project_requirement_ids
        ))
        # Stable synthetic id so dispositions can be recorded before the real
        # rows exist; the caller maps them onto persisted component ids.
        synthetic = f"merged:{component.get('name')}:{component.get('type')}"
        for rid in component.get("related_requirement_ids") or []:
            if str(rid) in code_to_id:
                rid = code_to_id[str(rid)]
            if str(rid) in project_requirement_ids:
                component_ids_by_requirement.setdefault(str(rid), synthetic)

    intakes_by_requirement: dict[str, list[RequirementBatchIntake]] = {}
    intake_rows = db.execute(
        select(RequirementBatchIntake).where(
            RequirementBatchIntake.generation_id == generation.id
        )
    ).scalars().all()
    for intake in intake_rows:
        intakes_by_requirement.setdefault(intake.requirement_id, []).append(intake)

    for requirement in requirements:
        domain = classify_domain(requirement)
        row = upsert_ledger_row(
            db, generation_id=generation.id, project_id=project_id,
            requirement=requirement, domain=domain,
        )
        apply_intake_to_ledger(db, row, intakes_by_requirement.get(requirement.id, []), {})
        # C-03: Processing Evidence candidates must bind to the CURRENT
        # generation, a REAL AgentRun, a success status AND a trustworthy FULL
        # intake participation record for this requirement. A run whose intake
        # was compact / truncated / failed is not evidence that the run ever
        # received this requirement's full text — even when its batch_status
        # says success. When the same requirement participates in normal and
        # critical batches, only trusted participations may back processing.
        trusted_participations = [
            i for i in intakes_by_requirement.get(requirement.id, [])
            if i.batch_run_id and (i.batch_status or "") == "success"
            and i.intake_mode == INTAKE_FULL and not i.intake_truncated
        ]
        participant_run_ids = [str(i.batch_run_id) for i in trusted_participations]
        # C-03: the synthesis run may contribute processing evidence ONLY when
        # its global wire is independently verified (every batch/segment anchor
        # + conclusion present, no truncation) AND this requirement has at
        # least one trusted full-intake batch — its output then traces to a
        # valid upstream complete processing batch, never merely to the run id
        # existing on the generation.
        synthesis_eligible = (
            synthesis_wire_ok
            and bool(trusted_participations)
        )
        # P0-01: Processing Proof is derived from REAL, SUBSTANTIVE batch/
        # synthesis outputs attributable to this requirement — never from batch
        # success, full intake, or the automatic disposition classifier. A
        # scored preference with no real output is NOT processed.
        processed, process_evidence = pproof.evaluate_requirement_processing(
            requirement=requirement, participant_run_ids=participant_run_ids,
            outputs_by_run=outputs_by_run, synthesis_run_id=synthesis_run_id,
            synthesis_eligible=synthesis_eligible,
        )
        row.process_ok = processed
        row.process_evidence = process_evidence
        row.batch_run_ids = [
            i.batch_run_id for i in intakes_by_requirement.get(requirement.id, [])
            if i.batch_run_id
        ]
        row.merge_depth = max(
            (batch_index_of(i_batch) for i_batch in batches
             if requirement.id in {r.id for r in i_batch.requirements}),
            default=0,
        )
        disposition, ref, detail = _disposition_for(
            requirement, component_ids_by_requirement, narrative, customer_inputs,
        )
        row.disposition = disposition
        row.disposition_ref = ref
        detail_payload: dict[str, object] = {"detail": detail}

        # D-05: for the critical set, carry-over is mandatory — a linked
        # requirement whose quantified facts vanished is not carried over, and
        # `ledger_proof` refuses FULL on it.
        facts = extract_critical_facts(requirement) or theme_terms_for(
            requirement, domain
        )
        row.critical_facts = facts
        if requirement.id in critical_ids:
            landing = landing_text_for(
                requirement.id,
                component_ref=component_ids_by_requirement.get(requirement.id),
                components=merged,
                narrative=narrative,
            )
            carried, missing = verify_carryover(
                # Resolve the sourced contract in the shared verifier, just
                # as saved single/grouped semantic proof does. The lexical
                # observations in critical_facts are retained for audit; they
                # must not override a concrete obligation with a theme word.
                requirement, landing, domain=domain
            )
            row.carryover_ok = carried
            if missing:
                detail_payload["missing_facts"] = [f["token"] for f in missing]
        row.disposition_detail = detail_payload
        row.disposition_ok = disposition != "orphaned"
        db.add(row)

    # P0-02: persist the independently-recomputable context completeness proof
    # (segment coverage + synthesis wire verification), in the same short
    # transaction as the ledger rows.
    planned_segments = sum(s.get("planned", 0) for s in section_stats.values())
    processed_segments = sum(s.get("processed", 0) for s in section_stats.values())
    context_completeness = {
        "complete": True,
        "segmented_sections": list(section_stats.keys()),
        "planned_segments": planned_segments,
        "processed_segments": processed_segments,
        "truncated_segments": 0,
        "sections": section_stats,
        "rollups": rollup_records,
        "synthesis": synthesis_wire_info,
        "reasons": [],
    }
    generation.context_completeness = context_completeness
    db.add(generation)
    db.commit()

    from app.services.solution_integrity_v2 import ledger_proof

    proof = ledger_proof(
        db, generation_id=generation.id,
        requirement_ids=[r.id for r in requirements],
        critical_requirement_ids=list(critical_ids),
        context_truncated=context_truncated,
        context_completeness=context_completeness,
    )
    return {
        "status": "ok",
        "generation": generation,
        "components": merged,
        # The authoring run is a real AgentRun (the global synthesis batch), so
        # downstream `source_run_id` attribution keeps pointing at an actual
        # LLM run — but the completeness proof reads `generation_id`, never
        # this id.
        "author_run": last_run,
        "plan": synthesis_plan,
        "proof": proof,
        "batch_count": len(batches),
        "critical_ids": critical_ids,
        "fingerprint": requirements_fingerprint(requirements),
        "global_context_manifest": {
            "truncated": False,
            "context_completeness": context_completeness,
        },
        "context_truncated": context_truncated,
        "context_completeness": context_completeness,
    }


def should_use_grouped_path(requirement_count: int) -> bool:
    settings = get_settings()
    if not settings.solution_grouped_generation:
        return False
    if settings.solution_generation_strategy == "grouped":
        return True
    if settings.solution_generation_strategy == "auto":
        return requirement_count >= settings.solution_grouped_min_requirements
    return False


def generation_rows_for_project(db: Session, project_id: str) -> list[SolutionGeneration]:
    return list(
        db.execute(
            select(SolutionGeneration)
            .where(SolutionGeneration.project_id == project_id)
            .order_by(SolutionGeneration.attempt_no)
        ).scalars()
    )


def canonical_requirement_texts(requirements) -> dict[str, str]:
    return {r.id: requirement_text(r) for r in requirements}
