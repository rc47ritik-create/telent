"""FastAPI dependency injection providers for infrastructure and domain services."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import AuthContext
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from app.modules.applications.service import ApplicationService
from app.modules.audit.service import AuditService
from app.modules.authentication.email import EmailProviderProtocol
from app.modules.authentication.passwords import PasswordService
from app.modules.authentication.rate_limiter import AuthRateLimiter
from app.modules.authentication.service import AuthService
from app.modules.authentication.tokens import TokenService
from app.modules.authorization.service import AuthorizationService
from app.modules.candidates.service import CandidateService
from app.modules.email_ingestion.service import EmailIngestionService
from app.modules.identity.repository import IdentityRepository
from app.modules.jobs.service import JobService
from app.modules.notes.service import NoteService
from app.modules.organizations.service import OrganizationService
from app.modules.resume_processing.service import ResumeProcessingService
from app.modules.sessions.service import SessionService
from app.services.health_service import HealthService
from app.services.recruitment_service import RecruitmentStatisticsService
from app.services.system_service import SystemService


def get_app_settings(request: Request) -> Settings:
    """Resolve immutable application Settings from app state."""
    return request.app.state.settings  # type: ignore[no-any-return]


def get_db_manager(request: Request) -> DatabaseManager:
    """Resolve DatabaseManager from app state."""
    return request.app.state.db_manager  # type: ignore[no-any-return]


def get_redis_manager(request: Request) -> RedisManager:
    """Resolve RedisManager from app state."""
    return request.app.state.redis_manager  # type: ignore[no-any-return]


async def get_db_session(
    db_manager: Annotated[DatabaseManager, Depends(get_db_manager)],
) -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped async SQLAlchemy session."""
    async with db_manager.session() as session:
        yield session


def get_health_service(
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_manager: Annotated[DatabaseManager, Depends(get_db_manager)],
    redis_manager: Annotated[RedisManager, Depends(get_redis_manager)],
) -> HealthService:
    """Construct HealthService with injected infrastructure managers."""
    return HealthService(
        settings=settings,
        db_manager=db_manager,
        redis_manager=redis_manager,
    )


def get_system_service(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> SystemService:
    """Construct SystemService with injected settings."""
    return SystemService(settings=settings)


def get_password_service(request: Request) -> PasswordService:
    return request.app.state.password_service  # type: ignore[no-any-return]


def get_token_service(request: Request) -> TokenService:
    return request.app.state.token_service  # type: ignore[no-any-return]


def get_email_provider(request: Request) -> EmailProviderProtocol:
    return request.app.state.email_provider  # type: ignore[no-any-return]


def get_rate_limiter(request: Request) -> AuthRateLimiter:
    return request.app.state.rate_limiter  # type: ignore[no-any-return]


def get_audit_service(request: Request) -> AuditService:
    return request.app.state.audit_service  # type: ignore[no-any-return]


def get_session_service(request: Request) -> SessionService:
    return request.app.state.session_service  # type: ignore[no-any-return]


def get_authz_service(request: Request) -> AuthorizationService:
    return request.app.state.authz_service  # type: ignore[no-any-return]


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service  # type: ignore[no-any-return]


def get_org_service(request: Request) -> OrganizationService:
    return request.app.state.org_service  # type: ignore[no-any-return]


def get_job_service(request: Request) -> JobService:
    return request.app.state.job_service  # type: ignore[no-any-return]


def get_candidate_service(request: Request) -> CandidateService:
    return request.app.state.candidate_service  # type: ignore[no-any-return]


def get_application_service(request: Request) -> ApplicationService:
    return request.app.state.application_service  # type: ignore[no-any-return]


def get_note_service(request: Request) -> NoteService:
    return request.app.state.note_service  # type: ignore[no-any-return]


def get_recruitment_stats_service(request: Request) -> RecruitmentStatisticsService:
    return request.app.state.recruitment_stats_service  # type: ignore[no-any-return]


def get_email_ingestion_service(request: Request) -> EmailIngestionService:
    return request.app.state.email_ingestion_service  # type: ignore[no-any-return]


def get_resume_processing_service(request: Request) -> ResumeProcessingService:
    return request.app.state.resume_processing_service  # type: ignore[no-any-return]


def get_identity_repo() -> IdentityRepository:
    return IdentityRepository()


async def get_auth_context(request: Request) -> AuthContext:
    """Resolve current AuthContext (populated by require_authenticated_user when authenticated)."""
    existing = getattr(request.state, "auth_context", None)
    if isinstance(existing, AuthContext):
        return existing
    return AuthContext(is_authenticated=False)
