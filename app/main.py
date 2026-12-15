"""FastAPI application factory and lifespan management."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import ORJSONResponse

from app.api.v1.router import api_v1_router
from app.core.config import Settings, load_settings
from app.core.error_handlers import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware, RequestSizeLimitMiddleware
from app.database.session import DatabaseManager
from app.integrations.email.base import EmailProvider
from app.integrations.redis.client import RedisManager
from app.modules.applications.repository import ApplicationRepository
from app.modules.applications.service import ApplicationService
from app.modules.audit.service import AuditService
from app.modules.authentication.email import EmailProviderProtocol, build_email_provider
from app.modules.authentication.passwords import PasswordService
from app.modules.authentication.rate_limiter import AuthRateLimiter
from app.modules.authentication.service import AuthService
from app.modules.authentication.tokens import TokenService
from app.modules.authorization.service import AuthorizationService
from app.modules.candidates.service import CandidateService
from app.modules.email_ingestion.models import EmailAccountProvider
from app.modules.email_ingestion.provider_factory import EmailProviderFactory
from app.modules.email_ingestion.service import EmailIngestionService
from app.modules.jobs.service import JobService
from app.modules.notes.service import NoteService
from app.modules.organizations.service import OrganizationService
from app.modules.resume_processing.extraction import DocumentExtractor
from app.modules.resume_processing.file_storage import (
    MalwareScannerProvider,
    ObjectStorageProvider,
    PolicyMalwareScanner,
    build_object_storage_provider,
)
from app.modules.resume_processing.ocr import OCRProvider, build_ocr_provider
from app.modules.resume_processing.parsing import ResumeParser, build_resume_parser
from app.modules.resume_processing.service import ResumeProcessingService
from app.modules.sessions.service import SessionService
from app.services.recruitment_service import RecruitmentStatisticsService
from app.workers.dispatcher import RedisTaskDispatcher

logger = logging.getLogger("app.lifecycle")


def create_app(
    settings: Settings | None = None,
    *,
    db_manager: DatabaseManager | None = None,
    redis_manager: RedisManager | None = None,
    email_provider: EmailProviderProtocol | None = None,
    email_provider_overrides: dict[EmailAccountProvider, EmailProvider] | None = None,
    object_storage: ObjectStorageProvider | None = None,
    malware_scanner: MalwareScannerProvider | None = None,
    ocr_provider: OCRProvider | None = None,
    resume_parser: ResumeParser | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or load_settings()
    configure_logging(resolved_settings)

    resolved_db = db_manager or DatabaseManager(resolved_settings)
    resolved_redis = redis_manager or RedisManager(resolved_settings)
    resolved_email = email_provider or build_email_provider(resolved_settings)

    password_service = PasswordService(resolved_settings)
    token_service = TokenService(resolved_settings)
    rate_limiter = AuthRateLimiter(resolved_settings, resolved_redis)
    audit_service = AuditService()
    session_service = SessionService(
        settings=resolved_settings,
        redis_manager=resolved_redis,
        audit_service=audit_service,
    )
    authz_service = AuthorizationService(audit_service=audit_service)
    auth_service = AuthService(
        settings=resolved_settings,
        password_service=password_service,
        token_service=token_service,
        email_provider=resolved_email,
        rate_limiter=rate_limiter,
        session_service=session_service,
        audit_service=audit_service,
    )
    org_service = OrganizationService(
        password_service=password_service,
        audit_service=audit_service,
    )

    app_repo = ApplicationRepository()
    job_service = JobService(audit_service=audit_service)
    candidate_service = CandidateService(
        audit_service=audit_service,
        application_counter=app_repo.count_for_candidate,
    )
    application_service = ApplicationService(
        app_repo=app_repo,
        job_service=job_service,
        candidate_service=candidate_service,
        authz_service=authz_service,
        audit_service=audit_service,
    )
    note_service = NoteService(
        candidate_service=candidate_service,
        application_service=application_service,
        audit_service=audit_service,
    )
    recruitment_stats_service = RecruitmentStatisticsService(
        job_service=job_service,
        candidate_service=candidate_service,
        application_service=application_service,
    )

    resolved_storage = object_storage or build_object_storage_provider(resolved_settings)
    resolved_scanner = malware_scanner or PolicyMalwareScanner(resolved_settings)
    resolved_ocr = ocr_provider or build_ocr_provider(resolved_settings)
    resolved_extractor = DocumentExtractor(resolved_settings, resolved_ocr)
    resolved_parser = resume_parser or build_resume_parser(resolved_settings)
    task_dispatcher = RedisTaskDispatcher(settings=resolved_settings, redis_manager=resolved_redis)

    resume_processing_service = ResumeProcessingService(
        settings=resolved_settings,
        storage=resolved_storage,
        scanner=resolved_scanner,
        extractor=resolved_extractor,
        parser=resolved_parser,
        candidate_service=candidate_service,
        job_service=job_service,
        application_service=application_service,
        authz_service=authz_service,
        audit_service=audit_service,
        dispatcher=task_dispatcher,
    )
    email_provider_factory = EmailProviderFactory(
        resolved_settings, overrides=email_provider_overrides
    )
    email_ingestion_service = EmailIngestionService(
        settings=resolved_settings,
        provider_factory=email_provider_factory,
        audit_service=audit_service,
        resume_intake=resume_processing_service,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = resolved_settings
        app.state.db_manager = resolved_db
        app.state.redis_manager = resolved_redis
        app.state.email_provider = resolved_email
        app.state.password_service = password_service
        app.state.token_service = token_service
        app.state.rate_limiter = rate_limiter
        app.state.audit_service = audit_service
        app.state.session_service = session_service
        app.state.authz_service = authz_service
        app.state.auth_service = auth_service
        app.state.org_service = org_service
        app.state.job_service = job_service
        app.state.candidate_service = candidate_service
        app.state.application_service = application_service
        app.state.note_service = note_service
        app.state.recruitment_stats_service = recruitment_stats_service
        app.state.email_ingestion_service = email_ingestion_service
        app.state.resume_processing_service = resume_processing_service
        app.state.task_dispatcher = task_dispatcher

        logger.info("app.startup.begin", extra=resolved_settings.redacted_summary())
        await resolved_db.startup()
        await resolved_redis.startup()
        logger.info("app.startup.complete")
        try:
            yield
        finally:
            logger.info("app.shutdown.begin")
            await resolved_redis.shutdown()
            await resolved_db.shutdown()
            logger.info("app.shutdown.complete")

    docs_url = "/docs" if resolved_settings.is_docs_enabled else None
    redoc_url = "/redoc" if resolved_settings.is_docs_enabled else None
    openapi_url = "/openapi.json" if resolved_settings.is_docs_enabled else None

    app = FastAPI(
        title=resolved_settings.APP_NAME,
        version=resolved_settings.APP_VERSION,
        description=(
            "Enterprise AI-powered recruitment and intelligent interviewing platform API. "
            "Includes Milestone 1 core infrastructure, Milestone 2 enterprise identity/RBAC/audit, "
            "Milestone 3 job/candidate/application management, and Milestone 4 email ingestion "
            "& intelligent resume processing."
        ),
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        default_response_class=ORJSONResponse,
        lifespan=lifespan,
    )

    if resolved_settings.CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.CORS_ORIGINS,
            allow_credentials=resolved_settings.CORS_ALLOW_CREDENTIALS,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "X-Request-ID",
                "X-Correlation-ID",
                "X-CSRF-Token",
                "X-Client-Type",
                "X-Organization-ID",
            ],
            expose_headers=["X-Request-ID", "X-Correlation-ID", "X-Process-Time-Ms"],
        )

    if resolved_settings.TRUSTED_HOSTS and "*" not in resolved_settings.TRUSTED_HOSTS:
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=resolved_settings.TRUSTED_HOSTS,
        )

    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_body_bytes=resolved_settings.MAX_REQUEST_BODY_BYTES,
        path_max_body_bytes={
            f"{resolved_settings.API_V1_PREFIX}/resumes/upload": (
                resolved_settings.RESUME_MAX_UPLOAD_REQUEST_BYTES
            ),
        },
    )
    app.add_middleware(
        RequestContextMiddleware,
        api_prefix=resolved_settings.API_V1_PREFIX,
    )
    register_exception_handlers(app)
    app.include_router(api_v1_router, prefix=resolved_settings.API_V1_PREFIX)

    return app
