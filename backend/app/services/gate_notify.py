"""Release-gate change notifications (Sprint 27 D1).

On every `GET /projects/{id}/health`, compare the freshly computed gate status
against the persisted last-known state. Notify exactly once per
阻断 <-> 通过 transition; the first observation only records the baseline so a
healthy historical project is not announced at startup.

Concurrency (Sprint 27 workbuddy P1-1/P1-2): the read-modify-write is fully
race-safe against concurrent `GET /health` on the same project:

- first observation: `INSERT ... ON CONFLICT DO NOTHING RETURNING` — exactly
  one concurrent caller wins the row (records the baseline, does not notify);
  the losers fall through to the update path and see no transition.
- transition: `UPDATE ... WHERE gate_passed IS DISTINCT FROM :new RETURNING`
  — the Postgres row lock + WHERE makes exactly one concurrent caller get a
  returned row, so the notification is sent exactly once.
- any DB error is caught and rolled back; /health never breaks because of
  gate bookkeeping.
"""

import logging

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.project_gate_state import ProjectGateState
from app.services import notifications
from app.core.config import get_settings

logger = logging.getLogger(__name__)


def sync_gate_notification(db: Session, project: Project, health: dict) -> bool:
    """Persist gate state and send an IM notification on transitions.

    Returns True when a notification was sent (or channel disabled => no-op
    success); never raises.
    """
    if not get_settings().gate_notify_enabled:
        return True

    passed = bool(health["gate"]["passed"])
    score = int(health["score"])

    try:
        # First observation: atomically claim the baseline row. Exactly one
        # concurrent caller gets a RETURNING row (records baseline, no
        # notification); the others fall through to the update path.
        claimed = db.execute(
            pg_insert(ProjectGateState)
            .values(project_id=project.id, gate_passed=passed, score=score)
            .on_conflict_do_nothing(index_elements=[ProjectGateState.project_id])
            .returning(ProjectGateState.project_id)
        ).first()
        if claimed is not None:
            db.commit()
            logger.info("gate baseline recorded for %s: passed=%s score=%s", project.id, passed, score)
            return True

        # Baseline exists. Transition via conditional UPDATE: the Postgres row
        # lock + WHERE guarantees exactly one concurrent caller gets a row back
        # (and only that caller notifies).
        updated = db.execute(
            update(ProjectGateState)
            .where(
                ProjectGateState.project_id == project.id,
                ProjectGateState.gate_passed.is_distinct_from(passed),
            )
            .values(gate_passed=passed, score=score)
            .returning(ProjectGateState.project_id)
        ).first()
        if updated is None:
            # No transition: still refresh the score so it does not go stale.
            db.execute(
                update(ProjectGateState)
                .where(ProjectGateState.project_id == project.id)
                .values(score=score)
            )
            db.commit()
            return True
        db.commit()
    except Exception as exc:  # noqa: BLE001 — gate bookkeeping must never break /health
        db.rollback()
        logger.warning("gate state sync failed for %s: %s", project.id, exc)
        return True

    if not notifications.feishu_webhook_enabled():
        logger.info(
            "gate transition for %s (now passed=%s) skipped: webhook not configured",
            project.id, passed,
        )
        return True

    text = _build_message(project, health)
    try:
        ok = notifications.send_feishu_message(text)
    except Exception as exc:  # noqa: BLE001 — notifications must never break the API
        logger.warning("gate transition notification failed for %s: %s", project.id, exc)
        ok = False
    logger.info(
        "gate transition notified for %s (now passed=%s): %s", project.id, passed, ok,
    )
    return ok


def _build_message(project: Project, health: dict) -> str:
    score = health["score"]
    level = health["level"]
    passed = health["gate"]["passed"]
    name = project.name
    if passed:
        status_line = f"✅ 发布门禁已通过（{score} 分 · {level}）"
    else:
        blocked = "\n".join(f"  • {b}" for b in health["gate"]["blocked_by"])
        status_line = f"🚫 发布门禁未通过（{score} 分 · {level}）\n阻断项：\n{blocked}"
    return (
        f"【SolutionPilot · 项目门禁】\n"
        f"项目：{name}\n"
        f"{status_line}"
    )
