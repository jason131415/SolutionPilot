"""Minimal project context revision clock used by RC4 consistency checks.

The clock advances for mutations to customer evidence and structured upstream
facts.  It intentionally is not an event log: one monotonic integer is enough
to make creates, semantic edits, and deletes observable after the row itself is
gone.
"""
from __future__ import annotations

from typing import Iterable, Sequence

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.project import Project


def lock_project_context(db: Session, project_id: str) -> Project | None:
    """批量审核与来源变更共用锁顺序，并刷新鉴权阶段已加载的项目时钟。"""
    return db.scalar(select(Project).where(Project.id == project_id).with_for_update().execution_options(populate_existing=True))


def touch_project_context(
    db: Session, project_id: str, module: str = "project_context"
) -> int:
    """Advance a project's context revision inside the current transaction.

    Deliberately performs **no flush/commit**: callers own the transaction, and
    a flush here would emit the pending INSERTs of the same transaction before
    the caller's try/except can see them. Callers that turn a unique-constraint
    collision into an explicit 409 (requirements.create_requirement,
    pocs.create_test_case) must observe that IntegrityError from their own
    ``db.commit()`` — flushing early leaked it as an unhandled 500.
    """
    project = db.get(Project, project_id)
    if project is None:
        return 0
    project.context_revision = (project.context_revision or 0) + 1
    revisions = dict(project.context_revisions or {})
    revisions[module] = project.context_revision
    project.context_revisions = revisions
    # Keep project list ordering useful while making the context clock visible
    # to callers that only have the existing Project API.
    project.context_updated_at = func.now()
    project.updated_at = func.now()
    return project.context_revision


def current_context_revision(db: Session, project_id: str) -> int:
    project = db.get(Project, project_id)
    return int(project.context_revision or 0) if project else 0


def stamp_context_rows(
    db: Session,
    model,
    project_id: str,
    module: str,
    *,
    changed: bool,
    new_rows: Sequence[object] = (),
    validated_ids: Iterable[str] = frozenset(),
) -> int:
    """Advance ``freshness_epoch`` for exactly the rows this run re-verified.

    ``freshness_epoch`` means *"this row was last verified against the current
    upstream facts"*. Being present in the table is not a verification, and
    neither is being absent from a blocklist: the previous signature took
    ``skip_ids`` and therefore stamped **every other row in the project** with
    the new clock, so a re-run silently promoted rows whose evidence had been
    corrected or whose supporting material no longer said what the row claims.
    Including a row must now be an explicit act by the caller.

    * ``new_rows`` — rows created by this call. Assigned in the ORM. The
      statement-level UPDATE below deliberately does not touch them: this
      session factory runs with ``autoflush=False``, so a pending INSERT is
      invisible to any query. An earlier implementation forced a ``db.flush()``
      to work around that, which was a transaction hazard of its own — it
      emitted the pending INSERTs *inside* this helper, so a unique-constraint
      collision (a duplicate ``RQ-NNN`` code) escaped from a frame with no
      ``except IntegrityError`` and surfaced as a 500 instead of the caller's
      409. With no flush, the collision is raised by the caller's own
      ``db.commit()``, exactly where the 409 translation lives.
    * ``validated_ids`` — pre-existing rows the run re-verified against the
      current material. Computed by
      ``app.services.source_integrity.validated_row_ids``; an empty set is a
      legitimate value (a run may vouch for nothing) and stamps nothing.

    ``changed=True`` advances the clock first (the run produced new rows);
    ``changed=False`` merely adopts the current value, so a re-run that found
    nothing new can still restore freshness for the rows it re-verified.

    Does not commit — the caller owns the transaction.
    """
    epoch = (
        touch_project_context(db, project_id, module)
        if changed
        else current_context_revision(db, project_id)
    )
    for row in new_rows:
        row.freshness_epoch = epoch  # type: ignore[attr-defined]
    ids = {str(i) for i in validated_ids if i}
    if ids:
        db.execute(
            update(model)
            .where(model.project_id == project_id)
            .where(model.id.in_(sorted(ids)))
            .values(freshness_epoch=epoch)
        )
    return epoch
