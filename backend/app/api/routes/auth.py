from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    MeRead,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserRead,
)
from app.services import auth as service
from app.services.rate_limit import (
    clear_login_bucket,
    login_rate_limit,
    password_reset_request_limit,
    refresh_rate_limit,
    register_rate_limit,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=TokenPair,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user + default organization",
)
def register(
    payload: RegisterRequest,
    _limit: None = Depends(register_rate_limit),
    db: Session = Depends(get_db),
) -> dict:
    user = service.register(db, payload)
    return service.issue_token_pair(db, user)


@router.post("/login", response_model=TokenPair, summary="Login with email + password")
def login(
    payload: LoginRequest,
    request: Request,
    _limit: None = Depends(login_rate_limit),
    db: Session = Depends(get_db),
) -> dict:
    # Sprint 47 (P1-9): the dependency already consumed this attempt's quota
    # atomically (no more peek-then-record race), so a rejection needs nothing
    # further. A success proves identity: reset this account's own bucket
    # (P3-1), refunding every attempt in the window including this one.
    user = service.authenticate(db, payload.email, payload.password)
    clear_login_bucket(request, payload.email)
    return service.issue_token_pair(db, user)


@router.post("/refresh", response_model=TokenPair, summary="Rotate refresh token")
def refresh(
    payload: RefreshRequest,
    _limit: None = Depends(refresh_rate_limit),
    db: Session = Depends(get_db),
) -> dict:
    return service.rotate_refresh(db, payload.refresh_token)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Logout: revoke refresh token and invalidate all access tokens",
)
def logout(
    payload: RefreshRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    # Sprint 23 / P3-1: bumping token_version kills every outstanding access token
    service.revoke_refresh(db, payload.refresh_token, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=MeRead, summary="Current user + primary organization")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    return {
        "user": UserRead.model_validate(user),
        "organization": service.org_brief(db, user.id),
    }


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change password (authenticated); all existing sessions die",
)
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    service.change_password(db, user, payload.old_password, payload.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/reset-password/request",
    status_code=status.HTTP_200_OK,
    summary="Request a password-reset token (anti-enumeration: always 200)",
)
def reset_password_request(
    payload: PasswordResetRequest,
    _limit: None = Depends(password_reset_request_limit),
    db: Session = Depends(get_db),
) -> dict:
    service.request_password_reset(db, payload.email)
    # identical response whether or not the account exists (no enumeration)
    return {
        "detail": "如果该邮箱存在，重置令牌已生成并投递（开发环境见后端日志）"
    }


@router.post(
    "/reset-password/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Consume a reset token and set a new password",
)
def reset_password_confirm(
    payload: PasswordResetConfirm,
    db: Session = Depends(get_db),
) -> Response:
    service.reset_password(db, payload.token, payload.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
