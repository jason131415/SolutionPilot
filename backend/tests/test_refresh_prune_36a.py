"""Sprint 36A: revoked refresh-token rows older than 30 days get pruned.

The table used to grow without bound (revoked rows kept forever; dev DB had
843 rows). Rotation/logout now prune this user's rows whose `revoked_at` is
older than the 30-day window — long enough to keep the family-reuse theft
detection (Sprint 23 / P3-3) working, short enough to bound the table.
"""
from datetime import timedelta

from sqlalchemy import delete, select

from app.core.database import SessionLocal
from app.models.refresh_token import RefreshToken
from app.services.auth import _now, _prune_revoked


def _session():
    return SessionLocal()


def _insert_refresh(db, user_id: str, revoked_days_ago: float | None) -> None:
    import uuid

    row = RefreshToken(
        id=str(uuid.uuid4()),
        user_id=user_id,
        family_id=str(uuid.uuid4()),
        expires_at=_now() + timedelta(days=7),
        revoked_at=(_now() - timedelta(days=revoked_days_ago)) if revoked_days_ago is not None else None,
    )
    db.add(row)
    db.flush()


def test_prune_revoked_deletes_only_stale_rows(test_user) -> None:
    db = _session()
    try:
        cleanup = delete(RefreshToken).where(RefreshToken.user_id == test_user.id)
        db.execute(cleanup)
        db.commit()

        # 31 days ago (stale -> pruned), 5 days ago (kept for reuse detection),
        # still live (must never be touched)
        _insert_refresh(db, test_user.id, 31)
        _insert_refresh(db, test_user.id, 5)
        _insert_refresh(db, test_user.id, None)
        db.commit()

        _prune_revoked(db, test_user.id)
        db.commit()

        remaining = db.scalars(
            select(RefreshToken).where(RefreshToken.user_id == test_user.id)
        ).all()
        assert len(remaining) == 2, f"expected 2 rows, got {len(remaining)}"
        assert all(r.revoked_at is None or r.revoked_at > _now() - timedelta(days=30) for r in remaining)
    finally:
        db.execute(delete(RefreshToken).where(RefreshToken.user_id == test_user.id))
        db.commit()
        db.close()
