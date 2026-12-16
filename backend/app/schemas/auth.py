import re

from pydantic import BaseModel, EmailStr, Field, field_validator

# Sprint 23 / P3-4: password must be >= 8 chars and draw from at least 3 of the
# four character classes (lowercase / uppercase / digit / symbol). Reasonable
# minimum for a dev-tool MVP without forcing a full NIST-style ruleset.
# P3-4 (workbuddy): "symbol" means printable ASCII punctuation ONLY —
# whitespace and CJK no longer count, so "        1A" is 2 classes (rejected)
# instead of passing as a 3-class password.
_PASSWORD_CLASS_RE = [
    re.compile(r"[a-z]"),
    re.compile(r"[A-Z]"),
    re.compile(r"\d"),
    re.compile(r"""[!"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~]"""),
]


def _check_password_strength(v: str) -> str:
    # P3-3 (workbuddy): bcrypt truncates at 72 bytes; reject oversized
    # passwords at the schema layer so the stored hash can never be weaker
    # than the policy implies (login also guards at 72 bytes).
    if len(v.encode("utf-8")) > 72:
        raise ValueError("Password must not exceed 72 bytes (UTF-8 encoded)")
    classes = sum(1 for pat in _PASSWORD_CLASS_RE if pat.search(v))
    if len(v) < 8 or classes < 3:
        raise ValueError(
            "Password must be at least 8 characters and include at least 3 of: "
            "uppercase letters, lowercase letters, digits, symbols"
        )
    return v


class RegisterRequest(BaseModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=100)
    organization_name: str | None = Field(default=None, max_length=200)

    _password_strength = field_validator("password")(_check_password_strength)


class LoginRequest(BaseModel):
    email: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    _new_password_strength = field_validator("new_password")(_check_password_strength)


class PasswordResetRequest(BaseModel):
    email: EmailStr = Field(max_length=255)


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=1, max_length=64)
    new_password: str = Field(min_length=8, max_length=128)

    _new_password_strength = field_validator("new_password")(_check_password_strength)


class UserRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    email: str
    display_name: str
    is_active: bool
    is_superuser: bool


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class OrgBrief(BaseModel):
    id: str
    name: str
    role: str


class MeRead(BaseModel):
    user: UserRead
    organization: OrgBrief | None
