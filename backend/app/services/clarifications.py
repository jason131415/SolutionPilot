from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.clarification import (
    CLARIFICATION_PRIORITIES,
    Clarification,
)
from app.schemas.clarification import ClarificationAnswer, ClarificationCreate
from app.services import extraction
from app.services import source_integrity
from app.services.inputs import list_inputs
from app.services.text_similarity import is_similar_text, normalize_text
from app.services.context_revision import (
    stamp_context_rows,
    touch_project_context,
)


def normalize_question(question: str) -> str:
    """Normalize a clarification question for comparison.

    Strips whitespace/punctuation, unifies digit runs (so "100并发" and
    "200并发" compare as the same shape) and lowercases. Keeps CJK semantics
    intact — the goal is to catch rephrased duplicates, not to analyze meaning.
    """
    return normalize_text(question)


def is_duplicate_question(new_question: str, existing_question: str) -> bool:
    """True when a new question repeats an existing one.

    Deterministic backstop: exact match after normalization, plus a
    character-similarity threshold (difflib ratio) for near-rephrased
    duplicates. Semantic rephrasings that share few characters are handled
    upstream — the Clarification Agent now feeds the existing list (with
    answers) into the LLM context so it does not re-ask covered dimensions.
    """
    return is_similar_text(new_question, existing_question)


def list_clarifications(db: Session, project_id: str) -> list[Clarification]:
    return list(
        db.scalars(
            select(Clarification)
            .where(Clarification.project_id == project_id)
            .order_by(Clarification.created_at.asc())
        ).all()
    )


def get_clarification(
    db: Session, project_id: str, clarification_id: str
) -> Clarification:
    item = db.get(Clarification, clarification_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Clarification not found")
    return item


def create_clarification(
    db: Session, project_id: str, payload: ClarificationCreate
) -> Clarification:
    if payload.priority not in CLARIFICATION_PRIORITIES:
        raise HTTPException(status_code=422, detail="Invalid priority")
    epoch = touch_project_context(db, project_id, "clarification")
    item = Clarification(
        project_id=project_id,
        question=payload.question,
        why=payload.why,
        priority=payload.priority,
        status="open",
        freshness_epoch=epoch,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def answer_clarification(
    db: Session, project_id: str, clarification_id: str, payload: ClarificationAnswer
) -> Clarification:
    item = get_clarification(db, project_id, clarification_id)
    item.answer = payload.answer
    item.status = "answered"
    item.freshness_epoch = touch_project_context(db, project_id, "clarification")
    db.commit()
    db.refresh(item)
    return item


def delete_clarification(db: Session, item: Clarification) -> None:
    project_id = item.project_id
    db.delete(item)
    touch_project_context(db, project_id, "clarification")
    db.commit()


def generate_clarifications(db: Session, project_id: str) -> list[Clarification]:
    """Detect unknown items that would materially affect solution design (spec §6)."""
    inputs = list_inputs(db, project_id)
    existing = list_clarifications(db, project_id)
    existing_questions = [c.question for c in existing]

    created: list[Clarification] = []
    for candidate in extraction.generate_clarification_candidates(inputs):
        if any(is_duplicate_question(candidate["question"], q) for q in existing_questions):
            continue
        item = Clarification(
            project_id=project_id,
            question=candidate["question"],
            why=candidate["why"],
            priority=candidate["priority"],
            status="open",
        )
        db.add(item)
        created.append(item)
        existing_questions.append(candidate["question"])
    # Stamp only the rows this run can vouch for (see stamp_context_rows).
    # A clarification template fires on the *absence* of a dimension, so a
    # deleted input can only add questions — but a *new* input can close the gap
    # a question was asked about, and that question is then no longer warranted.
    # Only open, verbatim-template questions are judged; human-authored ones are
    # never touched (app.services.source_integrity).
    validated = source_integrity.validated_row_ids(db, project_id, "clarification")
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
    for item in created:
        db.refresh(item)
    return created
