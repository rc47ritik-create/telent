"""Shared live-PostgreSQL + Redis test harness helpers for Milestone 2 integration tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from alembic import command
from alembic.config import Config
from app.core.config import AppEnv, LogFormat, Settings, load_settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from app.main import create_app
from app.modules.authentication.email import DevCaptureEmailProvider, EmailProviderProtocol
from fastapi import FastAPI
from httpx import ASGITransport
from sqlalchemy import text


def make_m2_test_settings(base_settings: Settings, **overrides: object) -> Settings:
    """Clone test settings with fast Argon2id parameters and explicit overrides."""
    params: dict[str, object] = {
        "_env_file": None,
        "APP_ENV": AppEnv.TEST,
        "DEBUG": False,
        "LOG_FORMAT": LogFormat.JSON,
        "LOG_LEVEL": "INFO",
        "DOCS_ENABLED": True,
        "DATABASE_URL": base_settings.sqlalchemy_database_url,
        "REDIS_URL": base_settings.redis_connection_url,
        "CORS_ORIGINS": ["http://testserver", "http://localhost:3000"],
        "TRUSTED_HOSTS": ["testserver", "localhost", "127.0.0.1"],
        "SECRET_KEY": "m2-integration-secret-key-at-least-32-chars!!",
        "JWT_SIGNING_KEYS": '{"k1":"m2-integration-jwt-key-at-least-32-chars!!"}',
        "JWT_ACTIVE_KID": "k1",
        "REFRESH_TOKEN_HMAC_SECRET": "m2-integration-refresh-hmac-at-least-32-chars!!",
        "PASSWORD_ARGON2_TIME_COST": 1,
        "PASSWORD_ARGON2_MEMORY_COST_KIB": 8192,
        "PASSWORD_ARGON2_PARALLELISM": 1,
        "LOGIN_MAX_FAILED_ATTEMPTS": 4,
        "LOGIN_LOCKOUT_MINUTES": 15,
        "LOGIN_RATE_LIMIT_MAX_ATTEMPTS": 8,
        "LOGIN_RATE_LIMIT_WINDOW_SECONDS": 60,
        "RECOVERY_RATE_LIMIT_MAX_ATTEMPTS": 5,
        "RECOVERY_RATE_LIMIT_WINDOW_SECONDS": 60,
    }
    params.update(overrides)
    return load_settings(**params)  # type: ignore[arg-type]


async def prepare_clean_m2_state(
    settings: Settings,
    db_manager: DatabaseManager,
    redis_manager: RedisManager,
) -> None:
    """Ensure Alembic is at head, clear mutable M2 tables, and flush Redis test DB."""
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", settings.sqlalchemy_database_url)
    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

    async with db_manager.transaction() as session:
        for table in (
            "audit_logs",
            "resume_review_tasks",
            "candidate_profile_change_history",
            "resume_extraction_evidence",
            "resume_extractions",
            "resume_processing_jobs",
            "resume_documents",
            "email_attachments",
            "ingested_emails",
            "email_sync_history",
            "email_accounts",
            "recruitment_notes",
            "application_status_history",
            "applications",
            "candidates",
            "job_requirements",
            "jobs",
            "password_reset_tokens",
            "email_verification_tokens",
            "auth_sessions",
            "user_role_assignments",
            "organization_memberships",
            "organizations",
            "users",
        ):
            await session.execute(text(f"DELETE FROM {table}"))  # noqa: S608
    await redis_manager.client.flushdb()


@dataclass
class M2LiveHarness:
    """Live FastAPI ASGI app + HTTPX client + real PG16 + real Redis 7."""

    app: FastAPI
    client: httpx.AsyncClient
    settings: Settings
    db_manager: DatabaseManager
    redis_manager: RedisManager
    email_provider: EmailProviderProtocol


@asynccontextmanager
async def open_m2_harness(
    base_settings: Settings,
    db_manager: DatabaseManager,
    redis_manager: RedisManager,
    *,
    email_provider: EmailProviderProtocol | None = None,
    **setting_overrides: object,
) -> AsyncIterator[M2LiveHarness]:
    """Yield an isolated live ASGI client backed by PG16 and Redis 7."""
    settings = make_m2_test_settings(base_settings, **setting_overrides)
    await prepare_clean_m2_state(settings, db_manager, redis_manager)
    resolved_email: EmailProviderProtocol = email_provider or DevCaptureEmailProvider(settings)

    app = create_app(
        settings=settings,
        email_provider=resolved_email,
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield M2LiveHarness(
                app=app,
                client=client,
                settings=settings,
                db_manager=db_manager,
                redis_manager=redis_manager,
                email_provider=resolved_email,
            )


async def register_and_verify_candidate(
    harness: M2LiveHarness,
    *,
    email: str,
    password: str = "CandidateStrongPass_2026!",  # noqa: S107
    first_name: str = "Alice",
    last_name: str = "Candidate",
) -> tuple[str, str]:
    """Register and verify a candidate via DevCaptureEmailProvider; return (user_id, email)."""
    assert isinstance(harness.email_provider, DevCaptureEmailProvider)
    before = len(harness.email_provider.captured)
    reg_resp = await harness.client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "first_name": first_name,
            "last_name": last_name,
        },
    )
    assert reg_resp.status_code == 201, reg_resp.text
    user_data = reg_resp.json()["user"]

    captured = harness.email_provider.captured[before:]
    assert len(captured) == 1
    verify_resp = await harness.client.post(
        "/api/v1/auth/verify-email",
        json={"token": captured[0].token},
    )
    assert verify_resp.status_code == 200, verify_resp.text
    return str(user_data["id"]), str(user_data["email"])


async def login_bearer(
    client: httpx.AsyncClient, *, email: str, password: str
) -> dict[str, object]:
    """Login as non-browser API client and return token bundle JSON."""
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return dict(resp.json())
