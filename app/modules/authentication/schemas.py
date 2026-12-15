"""Authentication Pydantic request and response schemas with mass-assignment protection."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.modules.identity.schemas import UserPublicRead


class RegisterRequest(BaseModel):
    """Public candidate self-registration request (strictly forbids role/privilege fields)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    phone_number: str | None = Field(default=None, max_length=32)


class RegisterResponse(BaseModel):
    """Safe registration acknowledgement."""

    user: UserPublicRead
    verification_required: bool
    message: str


class LoginRequest(BaseModel):
    """Credentials sign-in request."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)


class TokenPairResponse(BaseModel):
    """Access token response (refresh_token omitted when issued via HttpOnly cookie)."""

    access_token: str
    token_type: str = "Bearer"  # noqa: S105
    expires_in: int
    refresh_token: str | None = None
    session_id: UUID
    user: UserPublicRead


class RefreshRequest(BaseModel):
    """Non-browser refresh token rotation request."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=16, max_length=512)


class LogoutRequest(BaseModel):
    """Optional refresh token for non-browser logout."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=16, max_length=512)


class MessageResponse(BaseModel):
    """Generic safe status response."""

    message: str


class VerifyEmailRequest(BaseModel):
    """One-time email verification request."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=16, max_length=512)


class ResendVerificationRequest(BaseModel):
    """Resend email verification request."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class ForgotPasswordRequest(BaseModel):
    """Initiate password recovery request."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class ResetPasswordRequest(BaseModel):
    """Complete password reset using one-time token."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=16, max_length=512)
    new_password: str = Field(min_length=1, max_length=1024)


class ChangePasswordRequest(BaseModel):
    """Authenticated password rotation request."""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


class OrganizationMembershipGrantRead(BaseModel):
    """Active organization membership and effective roles/permissions."""

    organization_id: UUID
    organization_name: str
    organization_slug: str
    membership_status: str
    roles: list[str]
    permissions: list[str]


class MeResponse(BaseModel):
    """Authenticated principal identity and server-resolved RBAC grants."""

    user: UserPublicRead
    platform_roles: list[str]
    platform_permissions: list[str]
    organizations: list[OrganizationMembershipGrantRead]
