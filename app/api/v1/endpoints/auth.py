"""Authentication, verification, recovery, and session management API endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import (
    enforce_csrf_for_cookie_request,
    extract_client_ip,
    require_authenticated_user,
)
from app.api.v1.dependencies import (
    get_app_settings,
    get_auth_service,
    get_db_session,
    get_session_service,
    get_token_service,
)
from app.core.config import Settings
from app.core.exceptions import AuthenticationError
from app.modules.authentication.schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    MessageResponse,
    OrganizationMembershipGrantRead,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    ResetPasswordRequest,
    TokenPairResponse,
    VerifyEmailRequest,
)
from app.modules.authentication.service import AuthService
from app.modules.authentication.tokens import TokenService
from app.modules.authorization.service import PrincipalContext
from app.modules.identity.schemas import UserPublicRead
from app.modules.sessions.schemas import SessionListResponse, SessionRead
from app.modules.sessions.service import SessionService

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_auth_cookies(
    response: Response,
    *,
    settings: Settings,
    refresh_token: str,
    csrf_token: str,
) -> None:
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=max_age,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
        path=f"{settings.API_V1_PREFIX}/auth",
    )
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.effective_cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
        path="/",
    )


def _clear_auth_cookies(response: Response, *, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        domain=settings.COOKIE_DOMAIN,
        path=f"{settings.API_V1_PREFIX}/auth",
    )
    response.delete_cookie(
        key=settings.CSRF_COOKIE_NAME,
        domain=settings.COOKIE_DOMAIN,
        path="/",
    )


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register candidate account",
    description="Self-register a candidate account. Role or privilege fields are rejected.",
)
async def register(
    payload: RegisterRequest,
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> RegisterResponse:
    user, verification_required = await auth_service.register_candidate(db_session, payload=payload)
    return RegisterResponse(
        user=UserPublicRead.model_validate(user),
        verification_required=verification_required,
        message=(
            "Registration succeeded. Please verify your email address."
            if verification_required
            else "Registration succeeded."
        ),
    )


@router.post(
    "/login",
    response_model=TokenPairResponse,
    status_code=status.HTTP_200_OK,
    summary="Sign in with email and password",
    description=(
        "Authenticates credentials and issues short-lived Bearer access token plus rotated "
        "refresh token (returned in JSON for non-browser clients, or HttpOnly cookie + CSRF "
        "token when X-Client-Type: browser)."
    ),
)
async def login(
    request: Request,
    response: Response,
    payload: LoginRequest,
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    token_service: Annotated[TokenService, Depends(get_token_service)],
    x_client_type: Annotated[str | None, Header()] = None,
) -> TokenPairResponse:
    bundle = await auth_service.login(
        db_session,
        email=str(payload.email),
        password=payload.password,
        client_ip=extract_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )

    is_browser = (x_client_type or "").strip().lower() == "browser"
    returned_refresh: str | None = bundle.refresh_token
    if is_browser:
        csrf_token = token_service.generate_csrf_token()
        _set_auth_cookies(
            response,
            settings=settings,
            refresh_token=bundle.refresh_token,
            csrf_token=csrf_token,
        )
        returned_refresh = None

    return TokenPairResponse(
        access_token=bundle.access_token,
        expires_in=bundle.expires_in,
        refresh_token=returned_refresh,
        session_id=bundle.session_id,
        user=UserPublicRead.model_validate(bundle.user),
    )


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    status_code=status.HTTP_200_OK,
    summary="Rotate refresh token and issue new access token",
)
async def refresh_token(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    token_service: Annotated[TokenService, Depends(get_token_service)],
    payload: RefreshRequest | None = None,
    x_client_type: Annotated[str | None, Header()] = None,
) -> TokenPairResponse:
    cookie_refresh = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if cookie_refresh:
        enforce_csrf_for_cookie_request(request, settings)
        raw_refresh = cookie_refresh
        cookie_mode = True
    elif payload and payload.refresh_token:
        raw_refresh = payload.refresh_token
        cookie_mode = (x_client_type or "").strip().lower() == "browser"
    else:
        raise AuthenticationError("Refresh token is required.")

    bundle = await auth_service.refresh_tokens(
        db_session,
        raw_refresh_token=raw_refresh,
        client_ip=extract_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )

    returned_refresh: str | None = bundle.refresh_token
    if cookie_mode:
        csrf_token = token_service.generate_csrf_token()
        _set_auth_cookies(
            response,
            settings=settings,
            refresh_token=bundle.refresh_token,
            csrf_token=csrf_token,
        )
        returned_refresh = None

    return TokenPairResponse(
        access_token=bundle.access_token,
        expires_in=bundle.expires_in,
        refresh_token=returned_refresh,
        session_id=bundle.session_id,
        user=UserPublicRead.model_validate(bundle.user),
    )


@router.post(
    "/logout",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke current refresh session",
)
async def logout(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    token_service: Annotated[TokenService, Depends(get_token_service)],
    payload: LogoutRequest | None = None,
    authorization: Annotated[str | None, Header()] = None,
) -> MessageResponse:
    cookie_refresh = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if cookie_refresh:
        enforce_csrf_for_cookie_request(request, settings)
        raw_refresh: str | None = cookie_refresh
    else:
        raw_refresh = payload.refresh_token if payload else None

    actor_user_id: UUID | None = None
    current_sid: UUID | None = None
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            claims = token_service.verify_access_token(token.strip())
            actor_user_id = claims.sub
            current_sid = claims.sid

    await auth_service.logout(
        db_session,
        raw_refresh_token=raw_refresh,
        actor_user_id=actor_user_id,
        current_session_id=current_sid,
    )
    if cookie_refresh:
        _clear_auth_cookies(response, settings=settings)

    return MessageResponse(message="Signed out successfully.")


@router.post(
    "/logout-all",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke all sessions and invalidate all access tokens for caller",
)
async def logout_all(
    request: Request,
    response: Response,
    principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    enforce_csrf_for_cookie_request(request, settings)
    revoked = await auth_service.logout_all(
        db_session,
        user=principal.user,
        current_session_id=principal.session_id,
    )
    if request.cookies.get(settings.REFRESH_COOKIE_NAME):
        _clear_auth_cookies(response, settings=settings)
    return MessageResponse(message=f"Revoked {revoked} active session(s).")


@router.post(
    "/verify-email",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify user email address",
)
async def verify_email(
    payload: VerifyEmailRequest,
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    await auth_service.verify_email(db_session, raw_token=payload.token)
    return MessageResponse(message="Email address verified successfully.")


@router.post(
    "/resend-verification",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Resend verification email",
)
async def resend_verification(
    request: Request,
    payload: ResendVerificationRequest,
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    await auth_service.resend_verification(
        db_session,
        email=str(payload.email),
        client_ip=extract_client_ip(request),
    )
    return MessageResponse(
        message="If an unverified account exists for that email, a verification link has been sent."
    )


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request password reset email",
)
async def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    await auth_service.forgot_password(
        db_session,
        email=str(payload.email),
        client_ip=extract_client_ip(request),
    )
    return MessageResponse(
        message="If an account with that email exists, password reset instructions have been sent."
    )


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Reset password with single-use recovery token",
)
async def reset_password(
    payload: ResetPasswordRequest,
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    await auth_service.reset_password(
        db_session,
        raw_token=payload.token,
        new_password=payload.new_password,
    )
    return MessageResponse(message="Password has been reset and all sessions were revoked.")


@router.post(
    "/change-password",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Change password for authenticated user",
)
async def change_password(
    request: Request,
    response: Response,
    payload: ChangePasswordRequest,
    principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    enforce_csrf_for_cookie_request(request, settings)
    await auth_service.change_password(
        db_session,
        user=principal.user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        current_session_id=principal.session_id,
    )
    if request.cookies.get(settings.REFRESH_COOKIE_NAME):
        _clear_auth_cookies(response, settings=settings)
    return MessageResponse(message="Password updated and active sessions revoked.")


@router.get(
    "/me",
    response_model=MeResponse,
    status_code=status.HTTP_200_OK,
    summary="Get authenticated user identity and effective RBAC grants",
)
async def get_me(
    principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
) -> MeResponse:
    return MeResponse(
        user=UserPublicRead.model_validate(principal.user),
        platform_roles=list(principal.platform_roles),
        platform_permissions=sorted(principal.platform_permissions),
        organizations=[
            OrganizationMembershipGrantRead(
                organization_id=grant.organization_id,
                organization_name=grant.organization_name,
                organization_slug=grant.organization_slug,
                membership_status=grant.membership_status,
                roles=list(grant.roles),
                permissions=sorted(grant.permissions),
            )
            for grant in principal.memberships.values()
        ],
    )


@router.get(
    "/sessions",
    response_model=SessionListResponse,
    status_code=status.HTTP_200_OK,
    summary="List caller's active refresh sessions",
)
async def list_sessions(
    principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    session_service: Annotated[SessionService, Depends(get_session_service)],
) -> SessionListResponse:
    sessions = await session_service.list_user_sessions(db_session, user_id=principal.user_id)
    return SessionListResponse(
        items=[
            SessionRead(
                id=item.id,
                family_id=item.family_id,
                created_at=item.created_at,
                expires_at=item.expires_at,
                revoked_at=item.revoked_at,
                revoked_reason=item.revoked_reason,
                ip_prefix=item.ip_prefix,
                user_agent_summary=item.user_agent_summary,
                is_current=(principal.session_id == item.id),
            )
            for item in sessions
        ]
    )


@router.delete(
    "/sessions/{session_id}",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke a specific session belonging to the caller",
)
async def revoke_session(
    request: Request,
    session_id: UUID,
    principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    session_service: Annotated[SessionService, Depends(get_session_service)],
) -> MessageResponse:
    enforce_csrf_for_cookie_request(request, settings)
    await session_service.revoke_own_session(
        db_session,
        user_id=principal.user_id,
        target_session_id=session_id,
    )
    await db_session.commit()
    return MessageResponse(message="Session revoked.")
