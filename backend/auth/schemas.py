"""Request/response models for authentication and user management."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _valid_email(value: str) -> str:
    value = value.strip()
    if len(value) > 320 or value.count("@") != 1 or any(c.isspace() for c in value):
        raise ValueError("Enter a valid email address.")
    local, domain = value.rsplit("@", 1)
    if not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        raise ValueError("Enter a valid email address.")
    return value.lower()


def _clean_name(value: str) -> str:
    value = " ".join(value.split())
    if len(value) < 2:
        raise ValueError("Enter a name of at least 2 characters.")
    return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)

    _email = field_validator("email")(_valid_email)


class AuthUserResponse(BaseModel):
    user_id: int
    email: str
    role: str
    role_label: str
    full_name: str | None = None
    account_status: str | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: AuthUserResponse


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


class OwnerSelfRegistrationRequest(BaseModel):
    """Self-service Vehicle Owner sign-up. The account starts PENDING_APPROVAL."""
    model_config = ConfigDict(extra="forbid")
    full_name: str = Field(min_length=2, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=1024)
    phone_number: str | None = Field(default=None, max_length=40)

    _email = field_validator("email")(_valid_email)
    _name = field_validator("full_name")(_clean_name)


class UserCreateRequest(BaseModel):
    """Admin-created account (Fleet Manager or Vehicle Owner), active immediately."""
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=2, max_length=200)
    role: str = Field(pattern="^(FLEET_OPERATOR|VEHICLE_OWNER)$")
    initial_password: str = Field(min_length=12, max_length=1024)
    phone_number: str | None = Field(default=None, max_length=40)

    _email = field_validator("email")(_valid_email)
    _name = field_validator("full_name")(_clean_name)


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    is_active: bool | None = None
    role: str | None = Field(default=None, pattern="^(FLEET_OPERATOR|VEHICLE_OWNER)$",
                             description="Switch between Fleet Manager and Vehicle Owner")
    phone_number: str | None = Field(default=None, max_length=40)

    @field_validator("full_name")
    @classmethod
    def clean(cls, value):
        return _clean_name(value) if value is not None else value


class PasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_password: str = Field(min_length=12, max_length=1024)


class OwnerStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_status: str = Field(pattern="^(ACTIVE|SUSPENDED|REJECTED)$")


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)

    _email = field_validator("email")(_valid_email)
