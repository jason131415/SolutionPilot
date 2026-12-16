"""Clarification Agent (spec table 8 / §17).

LLM-first with deterministic rule-engine fallback. On fallback the existing
rules-based generator runs and the AgentRun is recorded explicitly.

Duplicate control (2026-09-15): three layers.
1. The LLM generation context includes the project's existing clarification
   list (with answers), telling the model not to re-ask covered dimensions.
2. After generation, a cheap second LLM call judges which new questions are
   *semantically* covered by the existing list (rephrasings included) and
   drops them. If that call fails, we fall back to a deterministic
   character-similarity check.
3. Within one batch, near-identical questions collapse via the deterministic
   similarity check (`is_duplicate_question`).
"""
from __future__ import annotations

import json
import logging

from pydantic import BaseModel, Field

from app.agents.base_agent import BaseAgent, load_prompt
from app.services import source_integrity
from app.services.clarifications import (
    generate_clarifications,
    is_duplicate_question,
)
from app.services.context_revision import stamp_context_rows

logger = logging.getLogger(__name__)


class ClarificationItem(BaseModel):
    title: str = Field(min_length=2)
    question: str
    why: str | None = None
    priority: str = "high"


class ClarificationPlan(BaseModel):
    clarifications: list[ClarificationItem]


class ClarificationAgent(BaseAgent):
    name = "clarification"
    prompt_version = "clarification/v1"
    output_schema = ClarificationPlan


class ClarificationRunResult:
    def __init__(self, created: list, run_id: str | None, status: str):
        self.created = created
        self.run_id = run_id
        self.status = status


class _DedupeKeep(BaseModel):
    keep: list[int]


def _dedupe_with_llm(
    agent: ClarificationAgent, existing_questions: list[str], new_items: list[dict]
) -> list[int] | None:
    """Ask the LLM which new items are NOT semantically covered by the existing
    list. Returns kept indices (sorted, bounded). Returns None on any failure so
    the caller can fall back to the deterministic similarity check."""
    if not new_items:
        return []
    if not existing_questions:
        # First run: nothing to duplicate against — skip the judge call
        # entirely (it would burn one LLM round-trip for a guaranteed no-op).
        return list(range(len(new_items)))
    prompt = load_prompt("clarification/dedupe_v1")
    payload = {
        "existing": existing_questions,
        "new": [
            {"index": i, "question": item["question"]}
            for i, item in enumerate(new_items)
        ],
    }
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    try:
        data, _, _ = agent._call_with_retry(messages, max_tokens=1024)
        validated = _DedupeKeep.model_validate(data)
        return sorted({int(i) for i in validated.keep if 0 <= i < len(new_items)})
    except Exception as exc:  # noqa: BLE001 - fall back, never block generation
        logger.warning("clarification dedupe LLM call failed, using similarity fallback: %s", exc)
        return None


def run_clarification_agent(db, project_id: str) -> ClarificationRunResult:
    from app.services.inputs import list_inputs
    from app.services.requirements import list_requirements
    from app.services.clarifications import list_clarifications

    agent = ClarificationAgent()
    inputs = list_inputs(db, project_id)
    requirements = list_requirements(db, project_id)
    existing = list_clarifications(db, project_id)
    task = "识别输入中的信息缺口并生成澄清问题（Clarification Analysis）"
    input_context = "\n\n".join(
        f"[输入 {i.title}]\n{i.content}" for i in inputs
    )
    if requirements:
        input_context += "\n\n[已提取需求]\n" + "\n".join(f"- {r.code} {r.title}" for r in requirements)
    if existing:
        lines = ["\n[已提澄清问题（已覆盖的维度，禁止重复提问；已回答项含已确认答案）]"]
        for c in existing:
            if c.status == "answered" and c.answer:
                lines.append(f"- {c.question}（已回答：{c.answer[:200]}）")
            else:
                lines.append(f"- {c.question}（待答复）")
        input_context += "\n".join(lines)

    status, data, run = agent.run_llm(db, project_id, task, input_context)
    if status == "fallback":
        created = generate_clarifications(db, project_id)
        return ClarificationRunResult(created, run.id, "fallback")
    if status == "success":
        # persist generated clarifications (dedupe by question)
        from app.models.clarification import Clarification

        new_items = data["clarifications"]
        existing_questions = [c.question for c in existing]

        # Semantic layer: keep only questions the LLM judges genuinely new.
        keep_idx = _dedupe_with_llm(agent, existing_questions, new_items)
        if keep_idx is None:
            keep_idx = [
                i
                for i, item in enumerate(new_items)
                if not any(is_duplicate_question(item["question"], q) for q in existing_questions)
            ]

        # Deterministic layer: within the kept batch, collapse near-duplicates.
        created = []
        kept_questions = list(existing_questions)
        for i in keep_idx:
            item = new_items[i]
            if any(is_duplicate_question(item["question"], q) for q in kept_questions):
                continue
            c = Clarification(
                project_id=project_id,
                question=item["question"],
                why=item.get("why"),
                priority=item.get("priority", "high"),
                status="open",
            )
            db.add(c)
            created.append(c)
            kept_questions.append(item["question"])
        # Stamp only the rows this run re-verified: the new ones plus the open
        # template questions the material still leaves unanswered
        # (app.services.source_integrity).
        validated = source_integrity.validated_row_ids(
            db, project_id, "clarification"
        )
        stamp_context_rows(
            db,
            Clarification,
            project_id,
            "clarification",
            changed=bool(created),
            new_rows=created,
            validated_ids=validated,
        )
        db.commit()
        for c in created:
            db.refresh(c)
        return ClarificationRunResult(created, run.id, "success")
    raise RuntimeError("unreachable")
