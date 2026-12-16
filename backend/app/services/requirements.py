import re
from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy import Integer, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.requirement import (
    REQUIREMENT_CATEGORIES,
    REQUIREMENT_PRIORITIES,
    REQUIREMENT_STATUSES,
    Requirement,
)
from app.schemas.requirement import (
    RequirementCreate,
    RequirementStatus,
    RequirementUpdate,
)
from app.services import extraction
from app.services import source_integrity
from app.services.context_revision import (
    stamp_context_rows,
    touch_project_context,
)
from app.services.inputs import list_inputs
from app.services.text_similarity import is_similar_text, normalize_text

DEFAULT_CONFIDENCE_MANUAL = 1.0

# B2-01 (P1-08): requirement *persistence* is serialized per project with a
# Postgres advisory transaction lock. Two concurrent analyze executions used to
# both decide from the same empty pre-run snapshot and both compute the same
# RQ-NNN sequence: the loser hit `uq_requirements_project_code` at commit
# (IntegrityError → 500 on the API / failed step in the workflow), or — when
# persists were staggered — silently re-persisted the same logical requirements
# under fresh codes. The lock covers ONLY the final persist critical section
# (re-read latest requirements → deterministic dedupe → safe code assignment →
# one commit). The advisory persistence lock never covers an LLM network call:
# LLM extraction and the semantic dedupe judge run outside it, and the
# optimistic recheck (requirement_agent._persist_llm) rolls back the
# transaction before re-running the judge. The lock is transaction-scoped and
# releases automatically at commit/rollback.
_REQUIREMENT_ANALYSIS_LOCK_NS = "solutionpilot:requirement-analysis:"


@contextmanager
def requirement_analysis_lock(db: Session, project_id: str):
    """Short-lived project-scoped mutual exclusion for requirement persistence.

    Cross-process / multi-worker safe (Postgres advisory lock, not an in-memory
    threading.Lock). Callers own the transaction: the lock is taken in the
    caller's current transaction and released by the caller's commit (or by the
    rollback here when the critical section fails).
    """
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"{_REQUIREMENT_ANALYSIS_LOCK_NS}{project_id}"},
    )
    try:
        yield
    except BaseException:
        # Never leave a dangling transaction holding the lock; the caller or the
        # pipeline's step isolation owns the error handling from here.
        db.rollback()
        raise


def _last_code_number(db: Session, project_id: str) -> int:
    # P3-2 (WorkBuddy): numeric max — string max makes 'RQ-999' > 'RQ-1000',
    # so the 4-digit boundary deterministically collides. cast the numeric
    # suffix in SQL; system-generated codes are always RQ-NNN/ADR-NNN.
    last = db.scalar(
        select(
            func.max(func.cast(func.split_part(Requirement.code, "-", 2), Integer))
        )
        .where(
            Requirement.project_id == project_id,
            Requirement.code.op("~")(r"^[A-Z]+-[0-9]+$"),
        )
    )
    return last or 0


def _next_code(db: Session, project_id: str) -> str:
    return f"RQ-{_last_code_number(db, project_id) + 1:03d}"


def _distinct_purchase_objects(a: str, b: str) -> bool:
    """True when two titles are procurement lines naming unrelated objects.

    ``text_similarity.normalize_text`` collapses digits to ``#``, so
    "2 套管理中心" and "34 套交换节点" compare as near-identical strings and the
    similarity threshold would silently drop the second one — losing a
    purchased object that coverage / delivery / acceptance all have to track
    (P0-Q3, brief §7-8). When both titles carry a quantity+unit+object phrase
    and those objects are unrelated, they are distinct requirements no matter
    how alike the surrounding text looks.
    """
    objects_a = extraction.purchase_objects(a)
    objects_b = extraction.purchase_objects(b)
    if not objects_a or not objects_b:
        return False

    def related(x: str, y: str) -> bool:
        # "交换节点" vs "交换节点软件" is the same object, just spelled longer.
        return x == y or x in y or y in x

    return not any(related(x, y) for x in objects_a for y in objects_b)


_NUMBERS = re.compile(r"\d+(?:\.\d+)?")
_LATIN_TOKENS = re.compile(r"[A-Za-z][A-Za-z0-9+#./-]{1,}")


def _distinct_numbers(a: str, b: str) -> bool:
    """Different numeric facts are different requirements.

    ``normalize_text`` collapses digits, so "2 套" and "34 套" compare as the
    same shape. Two titles that *state* different numbers are not restatements
    of one another.
    """
    na = set(_NUMBERS.findall(a))
    nb = set(_NUMBERS.findall(b))
    return bool(na) and bool(nb) and na != nb


def _distinct_latin_tokens(a: str, b: str) -> bool:
    """Different technical tokens are different requirements.

    The RFP's OS/DB clause ("…统信 UOS、中科方德…电科金仓、达梦…") and its chip
    clause ("…支持鲲鹏、飞腾…和兆芯国产芯片") are near-identical in Chinese
    surface form; the chip clause differs mainly by what it adds. Comparing the
    Latin tokens keeps the richer enumeration instead of collapsing it.
    """
    ta = {token.lower() for token in _LATIN_TOKENS.findall(a)}
    tb = {token.lower() for token in _LATIN_TOKENS.findall(b)}
    return bool(ta) and bool(tb) and ta != tb


def is_duplicate_title(new_title: str, existing_title: str) -> bool:
    """True when a new requirement title repeats an existing one.

    Deterministic backstop shared with the clarification pipeline
    (`text_similarity`): exact match after normalization, plus a
    character-similarity threshold. Deep semantic rephrasings are handled
    upstream — the Requirement Agent feeds the existing list into the LLM
    context and runs a post-generation semantic dedupe judge.

    Three P0-Q3 exemptions keep completeness from losing to the similarity
    threshold, none of which weakens a genuine repeat: distinct purchase
    objects, distinct numeric facts, and distinct technical tokens.
    """
    if _distinct_purchase_objects(new_title, existing_title):
        return False
    if _distinct_numbers(new_title, existing_title):
        return False
    if _distinct_latin_tokens(new_title, existing_title):
        return False
    return is_similar_text(new_title, existing_title)


def list_requirements(db: Session, project_id: str) -> list[Requirement]:
    return list(
        db.scalars(
            select(Requirement)
            .where(Requirement.project_id == project_id)
            .order_by(Requirement.priority.asc(), Requirement.created_at.asc())
        ).all()
    )


def require_requirements(db: Session, project_id: str, for_what: str) -> list[Requirement]:
    """Sprint 66 硬闸门：需求为 0 时拒绝生成下游内容产物。

    LLM 无米也会编——实测空输入（test/1111）跑流水线，requirement 诚实返回 0 条，
    solution 却编出 8 组件蓝图 + review 42 分的空洞方案。requirement 是流水线
    地基，0 需求则下游内容生成器（蓝图/AI 设计/PoC/交付）一律拒绝开工。
    review 是质检器而非生成器，不设此闸门（对空方案如实打低分正是其职责）。
    """
    reqs = list_requirements(db, project_id)
    if not reqs:
        raise HTTPException(
            status_code=422,
            detail=(
                f"暂无已识别需求（0 条），{for_what}已拦截："
                "请先在「客户材料」整理材料并运行需求分析拆出需求，再生成。"
            ),
        )
    return reqs


def get_requirement(db: Session, project_id: str, requirement_id: str) -> Requirement:
    item = db.get(Requirement, requirement_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=404, detail="Requirement not found")
    return item


def create_requirement(
    db: Session, project_id: str, payload: RequirementCreate
) -> Requirement:
    if payload.category not in REQUIREMENT_CATEGORIES:
        raise HTTPException(status_code=422, detail="Invalid category")
    if payload.priority not in REQUIREMENT_PRIORITIES:
        raise HTTPException(status_code=422, detail="Invalid priority")
    from app.services.requirement_review import validate_source
    validate_source(db, project_id, payload.source_id, payload.source_quote)
    # Touch first: the row must record the *resulting* clock value, otherwise
    # it would be born one revision behind and read as stale immediately.
    epoch = touch_project_context(db, project_id, "requirement")
    item = Requirement(
        project_id=project_id,
        code=_next_code(db, project_id),
        category=payload.category,
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        source_type="customer_input" if payload.source_id else "manual",
        source_id=payload.source_id,
        source_quote=payload.source_quote,
        confidence=DEFAULT_CONFIDENCE_MANUAL,
        status="proposed",
        assumption=payload.assumption,
        freshness_epoch=epoch,
    )
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="序号并发冲突（RQ 编号已被其他请求占用），请重试",
        ) from None
    db.refresh(item)
    return item


def update_requirement(
    db: Session, project_id: str, requirement_id: str, payload: RequirementUpdate, actor_id: str | None = None
) -> Requirement:
    from app.models.project import Project
    db.scalar(select(Project).where(Project.id == project_id).with_for_update().execution_options(populate_existing=True))
    item = get_requirement(db, project_id, requirement_id)
    before = {k: getattr(item, k) for k in ("title", "description", "category", "priority", "source_id", "source_quote", "status", "assumption")}
    data = payload.model_dump(exclude_unset=True)
    if "category" in data and data["category"] not in REQUIREMENT_CATEGORIES:
        raise HTTPException(status_code=422, detail="Invalid category")
    if "priority" in data and data["priority"] not in REQUIREMENT_PRIORITIES:
        raise HTTPException(status_code=422, detail="Invalid priority")
    if "status" in data and data["status"] not in REQUIREMENT_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status")
    from app.services.requirement_review import validate_source
    validate_source(db, project_id, data.get("source_id", item.source_id), data.get("source_quote", item.source_quote))
    changed = any(getattr(item, k) != v for k, v in data.items() if k != "status")
    if changed and item.status == "confirmed":
        data["status"] = "proposed"
    if "source_id" in data:
        data["source_type"] = "customer_input" if data["source_id"] else "manual"
    for key, value in data.items():
        setattr(item, key, value)
    item.freshness_epoch = touch_project_context(db, project_id, "requirement")
    if actor_id:
        from uuid import uuid4
        from app.models.requirement_review import RequirementReviewEvent
        from app.models.customer_input import CustomerInput
        from app.services.requirement_review import fingerprint
        db.add(RequirementReviewEvent(project_id=project_id, request_id=str(uuid4()), actor_id=actor_id,
            action="individual_review" if set(data) == {"status"} else "edit",
            details={"changes": [{"id": item.id, "code": item.code, "before": before["status"], "after": item.status,
                     "previous_fields": before, "new_fields": data,
                     "source_fingerprint": fingerprint(item, db.get(CustomerInput, item.source_id) if item.source_id else None)}], "succeeded": 1, "failed": 0}))
    db.commit()
    db.refresh(item)
    return item


def set_status(
    db: Session, project_id: str, requirement_id: str, status: RequirementStatus, actor_id: str | None = None
) -> Requirement:
    if status not in REQUIREMENT_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status")
    return update_requirement(
        db, project_id, requirement_id, RequirementUpdate(status=status), actor_id
    )


def delete_requirement(db: Session, item: Requirement) -> None:
    project_id = item.project_id
    db.delete(item)
    touch_project_context(db, project_id, "requirement")
    db.commit()


def analyze_requirements(db: Session, project_id: str) -> list[Requirement]:
    """Run the rule engine and persist proposed requirements (deduplicated).

    Dedup (2026-09-15): exact titles AND near-rephrased titles (similarity
    threshold) are skipped against both the existing list and the current
    batch, so re-running the analyzer cannot pile up duplicate requirements.

    B2-01: inputs are read before the lock (requirement analysis never mutates
    them); the advisory lock then covers the fresh existing/code re-read and the
    single commit, so two concurrent analyses of the same project cannot both
    decide from the same empty snapshot.
    """
    inputs = list_inputs(db, project_id)
    with requirement_analysis_lock(db, project_id):
        existing = list_requirements(db, project_id)
        code_number = _last_code_number(db, project_id)

        def next_code() -> str:
            nonlocal code_number
            code_number += 1
            return f"RQ-{code_number:03d}"

        created: list[Requirement] = []
        created_meta: list[tuple[str, str | None]] = []

        def is_taken(candidate: dict) -> bool:
            title = candidate["title"]
            group = candidate.get("atomic_group")
            norm = normalize_text(title)
            # Anything already persisted is already tracked — exact or fuzzy, no
            # exemption applies.
            if any(is_duplicate_title(title, r.title) for r in existing):
                return True
            for other_title, other_group in created_meta:
                # An exact repeat inside this batch is still a duplicate.
                if normalize_text(other_title) == norm:
                    return True
                # P0-Q3: siblings of one atomic split ("2 套管理中心" / "34 套交换
                # 节点") are distinct purchase objects. Fuzzy dedupe would collapse
                # them because digits normalize to '#', so the shared group id
                # exempts them. Cross-sentence repeats still dedupe normally.
                if group is not None and group == other_group:
                    continue
                if is_duplicate_title(title, other_title):
                    return True
            return False

        for candidate in extraction.extract_requirement_candidates(inputs):
            if is_taken(candidate):
                continue
            item = Requirement(
                project_id=project_id,
                code=next_code(),
                category=candidate["category"],
                title=candidate["title"],
                description=candidate["description"],
                priority=candidate["priority"],
                source_type=candidate["source_type"],
                source_id=candidate["source_id"],
                source_quote=candidate["source_quote"],
                confidence=candidate["confidence"],
                status=candidate["status"],
            )
            db.add(item)
            created.append(item)
            created_meta.append((candidate["title"], candidate.get("atomic_group")))
        # Only the rows this run can vouch for may advance their epoch: the ones it
        # just created, plus the pre-existing ones the current material still
        # supports (see app.services.source_integrity). Requiring the positive set
        # is the point — "present in the table" is not a verification, so a row whose
        # source is gone *or* whose key fact was revised by newer material must keep
        # its earlier epoch and stay needs-review.
        validated = source_integrity.validated_row_ids(db, project_id, "requirement")
        stamp_context_rows(
            db,
            Requirement,
            project_id,
            "requirement",
            changed=bool(created),
            new_rows=created,
            validated_ids=validated,
        )
        db.commit()
    for item in created:
        db.refresh(item)
    return created
