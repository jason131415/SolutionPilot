"""User authentication service (Sprint 21).

Password hashing (bcrypt), JWT issuance/validation (PyJWT, HS256),
register / login / refresh-rotation / logout, bootstrap superuser seeding
and legacy project ownership backfill.

Fail-closed: if SECRET_KEY is not configured, every JWT operation raises
RuntimeError, so auth endpoints refuse to issue tokens (spec §9.2).
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import HTTPException
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.password_reset_token import PasswordResetToken
from app.models.project import Project
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.schemas.auth import RegisterRequest, _check_password_strength
from app.services import reset_delivery

ALGORITHM = "HS256"


def _settings() -> Settings:
    s = get_settings()
    if not s.secret_key:
        raise RuntimeError(
            "SECRET_KEY is not configured — refusing to issue/validate tokens "
            "(set SECRET_KEY in .env / environment)"
        )
    return s


# ---- passwords -------------------------------------------------------------


def hash_password(password: str, rounds: int | None = None) -> str:
    rounds = rounds or get_settings().bcrypt_rounds
    return bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt(rounds=rounds)
    ).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except ValueError:
        return False


# ---- JWT -------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(
    user_id: str, org_id: str | None = None, token_version: int = 0
) -> str:
    s = _settings()
    payload = {
        "sub": user_id,
        "org_id": org_id,
        "tv": token_version,  # Sprint 23 / P3-1: logout bumps it -> old access dies
        "type": "access",
        "jti": uuid.uuid4().hex,
        "iat": _now(),
        "exp": _now() + timedelta(minutes=s.access_token_expire_minutes),
    }
    return jwt.encode(payload, s.secret_key, algorithm=ALGORITHM)


def _new_refresh_jti(user_id: str, family_id: str | None = None) -> RefreshToken:
    s = _settings()
    token_id = uuid.uuid4().hex
    token_row = RefreshToken(
        id=token_id,
        user_id=user_id,
        # first token of a chain is its own family; rotated children inherit it
        family_id=family_id or token_id,
        expires_at=_now() + timedelta(days=s.refresh_token_expire_days),
    )
    return token_row


def _encode_refresh(token_row: RefreshToken) -> str:
    s = _settings()
    payload = {
        "sub": token_row.user_id,
        "type": "refresh",
        "jti": token_row.id,
        "iat": _now(),
        "exp": token_row.expires_at,
    }
    return jwt.encode(payload, s.secret_key, algorithm=ALGORITHM)


def decode_token(token: str, expected_type: str) -> dict:
    s = _settings()
    try:
        payload = jwt.decode(token, s.secret_key, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc
    if payload.get("type") != expected_type:
        raise HTTPException(status_code=401, detail="Invalid token type")
    return payload


# ---- user / org helpers ----------------------------------------------------


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def primary_org(db: Session, user_id: str) -> OrganizationMember | None:
    return db.scalar(
        select(OrganizationMember)
        .where(OrganizationMember.user_id == user_id)
        .order_by(OrganizationMember.created_at.asc())
        .limit(1)
    )


def org_brief(db: Session, user_id: str):
    from app.schemas.auth import OrgBrief

    member = primary_org(db, user_id)
    if member is None:
        return None
    org = db.get(Organization, member.org_id)
    if org is None:
        return None
    return OrgBrief(id=org.id, name=org.name, role=member.role)


# ---- register / login / refresh / logout -----------------------------------


def register(db: Session, payload: RegisterRequest) -> User:
    email = payload.email.strip().lower()
    if not email:
        # EmailStr normally rejects this at the schema layer; keep the service
        # fail-closed against whitespace-only input regardless.
        raise HTTPException(status_code=422, detail="Email is required")
    if get_user_by_email(db, email) is not None:
        raise HTTPException(status_code=409, detail="Email already registered")

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name.strip() or email.split("@")[0],
    )
    try:
        db.add(user)
        db.flush()  # unique violation on users.email surfaces here

        org_name = (payload.organization_name or "").strip() or f"{user.display_name} 的组织"
        org = Organization(name=org_name)
        db.add(org)
        db.flush()
        db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="admin"))
        db.commit()
    except IntegrityError:
        # Race: another request created the same email between the pre-check
        # above and this flush/commit. Surface a clean 409 instead of a bare
        # 500, and roll back so the failed transaction never leaks rows.
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")
    db.refresh(user)
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = get_user_by_email(db, email)
    # P3-3 (workbuddy): bcrypt silently truncates at 72 bytes; rejecting
    # oversized input before hashing closes the truncation loophole on the
    # login path (registration rejects it at the schema layer too).
    if user is not None and len(password.encode("utf-8")) > 72:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if not user.is_active:
        # P3-5 (workbuddy): disabled accounts answer 401 with the same wording
        # as unknown emails, so account existence/state cannot be enumerated.
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    return user


def issue_token_pair(db: Session, user: User) -> dict:
    token_row = _new_refresh_jti(user.id)
    db.add(token_row)
    db.commit()
    member = primary_org(db, user.id)
    return {
        "access_token": create_access_token(user.id, member.org_id if member else None, user.token_version),
        "refresh_token": _encode_refresh(token_row),
        "token_type": "bearer",
        "expires_in": get_settings().access_token_expire_minutes * 60,
    }


def _prune_revoked(db: Session, user_id: str) -> None:
    """Delete this user's refresh-token rows revoked more than 30 days ago.

    Revoked rows must be kept long enough for reuse detection (Sprint 23 /
    P3-3: a replayed rotated token revokes its whole family); the 30-day
    window exceeds the configured refresh lifetime, so any row older than
    that can no longer serve as a live-reuse probe and is pure garbage.
    Runs on the two write paths (rotation, logout) so the table stays
    bounded without a background job (Sprint 36A).
    """
    cutoff = _now() - timedelta(days=30)
    db.execute(
        delete(RefreshToken).where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_not(None),
            RefreshToken.revoked_at < cutoff,
        )
    )


def rotate_refresh(db: Session, refresh_token: str) -> dict:
    """Rotation: the presented refresh token is revoked on use, and a new pair
    is issued, so the old refresh token becomes invalid immediately.

    Sprint 23 / P3-3: presenting an already-revoked token (reuse) is treated as
    theft — the entire token family is revoked and the caller gets a 401.
    """
    payload = decode_token(refresh_token, "refresh")
    # P3-11 (workbuddy): lock the row so concurrent rotation of the same
    # token cannot both pass the revoked_at check (TOCTOU) and mint two live
    # children in one family.
    row = db.get(RefreshToken, payload.get("jti"), with_for_update=True)
    if row is None:
        raise HTTPException(status_code=401, detail="Refresh token already used or revoked")
    if row.revoked_at is not None:
        # reuse of a rotated token: revoke every still-live member of the family
        family = list(
            db.scalars(
                select(RefreshToken)
                .where(
                    RefreshToken.family_id == row.family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .with_for_update()
            )
        )
        for tok in family:
            tok.revoked_at = _now()
        db.commit()
        raise HTTPException(
            status_code=401, detail="Refresh token reuse detected; session revoked"
        )
    if row.expires_at.tzinfo is None:
        expires_at = row.expires_at.replace(tzinfo=timezone.utc)
    else:
        expires_at = row.expires_at
    if expires_at < _now():
        raise HTTPException(status_code=401, detail="Refresh token expired")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid or inactive account")

    row.revoked_at = _now()
    # child token inherits the family so the whole chain stays revocable
    child = _new_refresh_jti(user.id, family_id=row.family_id)
    db.add(child)
    _prune_revoked(db, user.id)
    db.commit()
    member = primary_org(db, user.id)
    return {
        "access_token": create_access_token(user.id, member.org_id if member else None, user.token_version),
        "refresh_token": _encode_refresh(child),
        "token_type": "bearer",
        "expires_in": get_settings().access_token_expire_minutes * 60,
    }


def revoke_refresh(db: Session, refresh_token: str, user: User) -> None:
    """Logout: revoke the presented refresh token AND bump token_version so
    every previously-issued access token dies immediately (Sprint 23 / P3-1)."""
    payload = decode_token(refresh_token, "refresh")
    # P3-11: lock the row (logout is a write to a shared session record).
    row = db.get(RefreshToken, payload.get("jti"), with_for_update=True)
    if row is not None and row.user_id != user.id:
        # P3-2 (workbuddy): a logged-in user must not be able to revoke someone
        # else's refresh token (previously B submitting C's token returned 204,
        # revoked C's token AND bumped C's token_version, killing C's sessions).
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    if row is not None and row.revoked_at is None:
        row.revoked_at = _now()
    user.token_version += 1
    _prune_revoked(db, user.id)
    db.commit()


# ---- password change / reset (Sprint 24) ------------------------------------


def revoke_all_user_refresh(db: Session, user_id: str) -> None:
    """Revoke every still-live refresh token of a user (password changed)."""
    now = _now()
    rows = list(
        db.scalars(
            select(RefreshToken).where(
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
            )
        )
    )
    for row in rows:
        row.revoked_at = now


def change_password(db: Session, user: User, old_password: str, new_password: str) -> None:
    """Authenticated password change.

    The old password must verify; the new password is validated at the schema
    layer (strength + 72-byte cap). On success every outstanding access token
    dies (token_version bump) and all refresh tokens are revoked — the user
    signs in again with the new password.
    """
    if not verify_password(old_password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect password")
    user.password_hash = hash_password(new_password)
    user.token_version += 1
    revoke_all_user_refresh(db, user.id)
    db.commit()


def request_password_reset(db: Session, email: str) -> None:
    """Issue a one-time reset token for the account, if it exists and is active.

    Deliberately silent on unknown/inactive accounts so the endpoint cannot be
    used for email enumeration — the route always answers the same way. The
    token is delivered by printing it to the service log (this deployment has
    no SMTP); a production deployment should send it by email instead.
    """
    user = get_user_by_email(db, email)
    if user is None or not user.is_active:
        return
    # at most one live reset token per account: invalidate any outstanding one
    now = _now()
    outstanding = list(
        db.scalars(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.expires_at > now,
            )
        )
    )
    for row in outstanding:
        row.used_at = now

    # Sprint 32: the plaintext token is generated here and never persisted. Only
    # its sha256 goes in the row, so neither the table, a backup, nor the log
    # stream can be replayed into an account takeover. 32 bytes of `secrets`
    # randomness is why a plain hash is enough (no slow KDF needed as for
    # passwords — there is no guessable input space).
    token = secrets.token_urlsafe(32)
    row = PasswordResetToken(
        id=uuid.uuid4().hex,
        token_hash=_hash_reset_token(token),
        user_id=user.id,
        expires_at=now + timedelta(minutes=30),
    )
    db.add(row)
    db.commit()

    # Out of band (SMTP, or a 0600 file when SMTP is unconfigured). Never
    # logging: that was the §9 defect this replaces.
    reset_delivery.deliver_reset_token(user.email, token)


def _hash_reset_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _consume_reset_token(db: Session, token: str) -> tuple[User, PasswordResetToken]:
    # Lookup by hash, not by primary key: the plaintext never reaches the DB.
    row = db.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == _hash_reset_token(token)
        )
    )
    if row is None:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    if row.used_at is not None:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < _now():
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    return user, row


def reset_password(db: Session, token: str, new_password: str) -> None:
    """Consume a reset token and set a new password.

    The token is single-use; all outstanding sessions die with the old
    password (token_version bump + refresh revocation).
    """
    user, row = _consume_reset_token(db, token)
    user.password_hash = hash_password(new_password)
    user.token_version += 1
    revoke_all_user_refresh(db, user.id)
    row.used_at = _now()
    db.commit()


# ---- bootstrap & legacy backfill -------------------------------------------


def bootstrap_admin(db: Session) -> tuple[User | None, bool]:
    """Ensure the configured initial admin exists (idempotent).

    Returns (admin, created): `created` is True only when this call actually
    provisioned the admin (D9 / Sprint 28 workbuddy P3: callers can log an
    accurate "created" vs "already present" line instead of a misleading
    unconditional "created superuser"). Creates the admin as superuser with a
    default organization; unlike an "only when users table is empty" rule this
    also works when other users exist (e.g. users registered before the admin,
    or test users), so the bootstrap never silently skips provisioning the
    platform admin.
    """
    s = get_settings()
    if not (s.initial_admin_email and s.initial_admin_password):
        return None, False

    # P3-8 (workbuddy): the bootstrap admin must satisfy the same password
    # policy as registered users. A weak INITIAL_ADMIN_PASSWORD fails closed
    # (startup seeding is skipped and logged) instead of bypassing the policy.
    try:
        _check_password_strength(s.initial_admin_password)
    except ValueError as exc:
        raise RuntimeError(
            f"INITIAL_ADMIN_PASSWORD does not meet the password policy: {exc}"
        ) from exc

    email = s.initial_admin_email.strip().lower()
    existing = get_user_by_email(db, email)
    if existing is not None:
        return existing, False

    user = User(
        email=email,
        password_hash=hash_password(s.initial_admin_password),
        display_name="Platform Admin",
        is_active=True,
        is_superuser=True,
    )
    db.add(user)
    db.flush()
    org = Organization(name="Platform Default Org")
    db.add(org)
    db.flush()
    db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="admin"))
    db.commit()
    db.refresh(user)
    return user, True


def _admin_target(db: Session) -> tuple[User, Organization] | None:
    """Deterministic backfill target: the configured bootstrap admin first,
    falling back to the earliest superuser; org = that admin's first org.

    P2-1 fix (workbuddy): the previous code picked an arbitrary superuser /
    first organization via unsorted LIMIT 1, so legacy projects could be
    attributed to a random test account instead of the platform admin.
    """
    s = get_settings()
    admin = None
    if s.initial_admin_email:
        admin = get_user_by_email(db, s.initial_admin_email.strip().lower())
    if admin is None:
        admin = db.scalar(
            select(User)
            .where(User.is_superuser.is_(True))
            .order_by(User.created_at)
            .limit(1)
        )
    if admin is None:
        return None
    org_id = db.scalar(
        select(OrganizationMember.org_id)
        .where(OrganizationMember.user_id == admin.id)
        .order_by(OrganizationMember.created_at)
        .limit(1)
    )
    if org_id is None:
        return None
    org = db.get(Organization, org_id)
    return (admin, org) if org is not None else None


def backfill_project_ownership(db: Session) -> int:
    """Backfill legacy projects (owner_id/org_id NULL) to the platform admin.

    P2-2 fix (workbuddy): the predicate is now OR, so a project whose owner was
    deleted (FK SET NULL leaves org_id set) can also be repaired instead of
    becoming an unreachable orphan.
    """
    target = _admin_target(db)
    if target is None:
        return 0
    admin, org = target
    rows = list(
        db.scalars(
            select(Project).where(
                or_(Project.owner_id.is_(None), Project.org_id.is_(None))
            )
        )
    )
    for p in rows:
        if p.owner_id is None:
            p.owner_id = admin.id
        if p.org_id is None:
            p.org_id = org.id
    if rows:
        db.commit()
    return len(rows)
