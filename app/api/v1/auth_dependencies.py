"""FastAPI authentication, RBAC, tenant-isolation, and CSRF dependencies."""

from __future__ import annotations

import hmac
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import (
    get_app_settings,
    get_audit_service,
    get_authz_service,
    get_db_session,
    get_identity_repo,
    get_session_service,
    get_token_service,
)
from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ResourceNotFoundError,
)
from app.core.security import AuthContext
from app.modules.audit.service import AuditService
from app.modules.authentication.tokens import TokenService
from app.modules.authorization.service import AuthorizationService, PrincipalContext
from app.modules.identity.models import UserStatus
from app.modules.identity.repository import IdentityRepository
from app.modules.organizations.repository import OrganizationRepository
from app.modules.sessions.service import SessionService


def extract_client_ip(request: Request) -> str | None:
    """Resolve client IP considering proxy headers when available."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return None


def enforce_csrf_for_cookie_request(request: Request, settings: Settings) -> None:
    """Enforce CSRF double-submit + Origin validation when refresh cookie is present."""
    refresh_cookie = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if not refresh_cookie:
        return

    origin = request.headers.get("origin")
    if (
        origin
        and settings.CORS_ORIGINS
        and "*" not in settings.CORS_ORIGINS
        and origin not in settings.CORS_ORIGINS
    ):
        raise AuthorizationError("Cross-origin cookie request rejected.")

    csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME)
    csrf_header = request.headers.get("x-csrf-token")
    if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
        raise AuthorizationError("CSRF token validation failed.")


async def require_authenticated_user(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    token_service: Annotated[TokenService, Depends(get_token_service)],
    identity_repo: Annotated[IdentityRepository, Depends(get_identity_repo)],
    session_service: Annotated[SessionService, Depends(get_session_service)],
    authz_service: Annotated[AuthorizationService, Depends(get_authz_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> PrincipalContext:
    """Validate Bearer JWT, token_version, session revocation, and load DB RBAC grants."""
    if not authorization:
        raise AuthenticationError("Missing Bearer authentication token.")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("Authorization header must use the Bearer scheme.")

    claims = token_service.verify_access_token(token.strip())
    user = await identity_repo.get_by_id(db_session, claims.sub)
    if user is None:
        raise AuthenticationError("Authentication credentials are invalid or expired.")

    allowed_statuses = (
        {UserStatus.ACTIVE.value}
        if settings.REQUIRE_EMAIL_VERIFICATION
        else {UserStatus.ACTIVE.value, UserStatus.PENDING_VERIFICATION.value}
    )
    if user.status not in allowed_statuses:
        raise AuthenticationError("Account is not active.")

    if user.locked_until is not None and user.locked_until > datetime.now(tz=UTC):
        raise AuthenticationError("Account is temporarily locked.")

    if user.token_version != claims.ver:
        raise AuthenticationError("Access token has been revoked.")

    if claims.sid is not None and await session_service.is_session_revoked(db_session, claims.sid):
        raise AuthenticationError("Session has been revoked.")

    principal = await authz_service.resolve_principal(db_session, user=user, session_id=claims.sid)
    request.state.auth_context = AuthContext(
        is_authenticated=True,
        actor_id=principal.user_id,
        organization_id=None,
        roles=principal.platform_roles,
    )
    return principal


async def require_platform_admin(
    principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
) -> PrincipalContext:
    """Require platform_admin role."""
    if not principal.is_platform_admin:
        await audit_service.record_event(
            db_session,
            event_type="authz.platform_admin_denied",
            resource_type="platform",
            actor_user_id=principal.user_id,
        )
        await db_session.commit()
        raise AuthorizationError("Platform administrator privileges are required.")
    return principal


def require_permission(
    permission_key: str,
    *,
    allow_platform_admin: bool = True,
) -> Callable[..., Coroutine[Any, Any, PrincipalContext]]:
    """Dependency enforcing a permission either within path org_id or platform scope."""

    async def _dependency(
        principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
        db_session: Annotated[AsyncSession, Depends(get_db_session)],
        audit_service: Annotated[AuditService, Depends(get_audit_service)],
        org_id: UUID | None = None,
    ) -> PrincipalContext:
        if org_id is not None:
            allowed = (
                allow_platform_admin and principal.is_platform_admin
            ) or principal.has_org_permission(org_id, permission_key)
            if not allowed:
                await audit_service.record_event(
                    db_session,
                    event_type="authz.permission_denied",
                    resource_type="organization",
                    resource_id=org_id,
                    actor_user_id=principal.user_id,
                    organization_id=org_id,
                    metadata={"required_permission": permission_key},
                )
                await db_session.commit()
                raise AuthorizationError("Insufficient permissions for this organization.")
            return principal

        allowed_platform = principal.has_platform_permission(permission_key)
        if not allowed_platform:
            await audit_service.record_event(
                db_session,
                event_type="authz.permission_denied",
                resource_type="platform",
                actor_user_id=principal.user_id,
                metadata={"required_permission": permission_key},
            )
            await db_session.commit()
            raise AuthorizationError("Insufficient permissions.")
        return principal

    return _dependency


def require_role(
    role_name: str,
    *,
    allow_platform_admin: bool = True,
) -> Callable[..., Coroutine[Any, Any, PrincipalContext]]:
    """Dependency enforcing a named role within path org_id or platform scope."""

    async def _dependency(
        principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
        db_session: Annotated[AsyncSession, Depends(get_db_session)],
        audit_service: Annotated[AuditService, Depends(get_audit_service)],
        org_id: UUID | None = None,
    ) -> PrincipalContext:
        if org_id is not None:
            allowed = (
                allow_platform_admin and principal.is_platform_admin
            ) or principal.has_org_role(org_id, role_name)
        else:
            allowed = role_name in principal.platform_roles or (
                allow_platform_admin and principal.is_platform_admin
            )

        if not allowed:
            await audit_service.record_event(
                db_session,
                event_type="authz.role_denied",
                resource_type="organization" if org_id else "platform",
                resource_id=org_id,
                actor_user_id=principal.user_id,
                organization_id=org_id,
                metadata={"required_role": role_name},
            )
            await db_session.commit()
            raise AuthorizationError("Required role not held in this scope.")
        return principal

    return _dependency


@dataclass(frozen=True, slots=True)
class TenantContext:
    """Verified caller identity + server-validated active organization boundary."""

    principal: PrincipalContext
    organization_id: UUID


def require_org_permission(
    permission_key: str,
    *,
    allow_platform_admin: bool = True,
) -> Callable[..., Coroutine[Any, Any, TenantContext]]:
    """Resolve and enforce active organization tenant + RBAC permission for M3+ endpoints."""

    async def _dependency(
        request: Request,
        principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
        db_session: Annotated[AsyncSession, Depends(get_db_session)],
        audit_service: Annotated[AuditService, Depends(get_audit_service)],
        x_organization_id: Annotated[str | None, Header()] = None,
    ) -> TenantContext:
        resolved_org_id: UUID | None = None

        if x_organization_id is not None and x_organization_id.strip():
            try:
                requested_org_id = UUID(x_organization_id.strip())
            except ValueError as exc:
                raise BadRequestError("Invalid X-Organization-ID header format.") from exc

            if allow_platform_admin and principal.is_platform_admin:
                org = await OrganizationRepository().get_by_id(db_session, requested_org_id)
                if org is None:
                    raise ResourceNotFoundError("Organization not found.")
                resolved_org_id = org.id
            elif requested_org_id in principal.memberships:
                resolved_org_id = requested_org_id
            else:
                await audit_service.record_event(
                    db_session,
                    event_type="authz.tenant_spoofing_denied",
                    resource_type="organization",
                    resource_id=requested_org_id,
                    actor_user_id=principal.user_id,
                    organization_id=None,
                    metadata={
                        "attempted_organization_id": str(requested_org_id),
                        "required_permission": permission_key,
                    },
                )
                await db_session.commit()
                raise AuthorizationError(
                    "You do not hold an active membership in this organization."
                )
        else:
            active_orgs = principal.active_organization_ids
            if len(active_orgs) == 1:
                resolved_org_id = active_orgs[0]
            elif len(active_orgs) == 0:
                await audit_service.record_event(
                    db_session,
                    event_type="authz.permission_denied",
                    resource_type="organization",
                    actor_user_id=principal.user_id,
                    metadata={"required_permission": permission_key, "reason": "no_membership"},
                )
                await db_session.commit()
                raise AuthorizationError("An active organization membership is required.")
            else:
                raise BadRequestError(
                    "Multiple active organization memberships found; specify X-Organization-ID."
                )

        allowed = (
            allow_platform_admin and principal.is_platform_admin
        ) or principal.has_org_permission(resolved_org_id, permission_key)
        if not allowed:
            await audit_service.record_event(
                db_session,
                event_type="authz.permission_denied",
                resource_type="organization",
                resource_id=resolved_org_id,
                actor_user_id=principal.user_id,
                organization_id=resolved_org_id,
                metadata={"required_permission": permission_key},
            )
            await db_session.commit()
            raise AuthorizationError("Insufficient permissions for this organization.")

        request.state.auth_context = AuthContext(
            is_authenticated=True,
            actor_id=principal.user_id,
            organization_id=resolved_org_id,
            roles=(
                principal.platform_roles
                if principal.is_platform_admin
                else principal.memberships[resolved_org_id].roles
            ),
        )
        return TenantContext(principal=principal, organization_id=resolved_org_id)

    return _dependency
