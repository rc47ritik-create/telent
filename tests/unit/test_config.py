"""Unit tests for strongly typed configuration and fail-fast security validation."""

from __future__ import annotations

import pytest
from app.core.config import AppEnv, Settings
from pydantic import ValidationError


@pytest.mark.unit
def test_development_settings_defaults() -> None:
    settings = Settings(_env_file=None, APP_ENV=AppEnv.DEVELOPMENT)
    assert settings.APP_ENV == AppEnv.DEVELOPMENT
    assert settings.is_docs_enabled is True
    assert settings.API_V1_PREFIX == "/api/v1"
    assert settings.sqlalchemy_database_url.startswith("postgresql+asyncpg://")
    assert settings.redis_connection_url.startswith("redis://")


@pytest.mark.unit
def test_production_forbids_debug_mode() -> None:
    with pytest.raises(ValidationError, match="DEBUG=true is forbidden"):
        Settings(
            _env_file=None,
            APP_ENV=AppEnv.PRODUCTION,
            DEBUG=True,
            SECRET_KEY="x" * 40,
            CORS_ORIGINS=["https://app.talentpulse.example"],
            POSTGRES_PASSWORD="StrongPgPassword_9918!",
            REDIS_PASSWORD="StrongRedisPassword_9918!",
        )


@pytest.mark.unit
def test_production_forbids_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        Settings(
            _env_file=None,
            APP_ENV=AppEnv.PRODUCTION,
            SECRET_KEY="x" * 40,
            CORS_ORIGINS=["*"],
            POSTGRES_PASSWORD="StrongPgPassword_9918!",
            REDIS_PASSWORD="StrongRedisPassword_9918!",
        )


@pytest.mark.unit
def test_production_forbids_placeholder_secret_key() -> None:
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(
            _env_file=None,
            APP_ENV=AppEnv.PRODUCTION,
            SECRET_KEY="dev-only-change-me-before-production-32chars",
            CORS_ORIGINS=["https://app.talentpulse.example"],
            POSTGRES_PASSWORD="StrongPgPassword_9918!",
            REDIS_PASSWORD="StrongRedisPassword_9918!",
        )


@pytest.mark.unit
def test_production_valid_config_disables_docs_by_default() -> None:
    settings = Settings(
        _env_file=None,
        APP_ENV=AppEnv.PRODUCTION,
        DEBUG=False,
        DB_ECHO=False,
        SECRET_KEY="9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f0a",
        CORS_ORIGINS="https://app.talentpulse.example,https://admin.talentpulse.example",
        POSTGRES_PASSWORD="StrongPgPassword_9918!",
        REDIS_PASSWORD="StrongRedisPassword_9918!",
    )
    assert settings.is_production is True
    assert settings.is_docs_enabled is False
    assert settings.CORS_ORIGINS == [
        "https://app.talentpulse.example",
        "https://admin.talentpulse.example",
    ]


@pytest.mark.unit
def test_invalid_database_scheme_rejected() -> None:
    with pytest.raises(ValidationError, match="postgresql\\+asyncpg://"):
        Settings(
            _env_file=None,
            DATABASE_URL="postgresql://user:pass@localhost:5432/db",
        )


@pytest.mark.unit
def test_invalid_redis_scheme_rejected() -> None:
    with pytest.raises(ValidationError, match="redis://"):
        Settings(
            _env_file=None,
            REDIS_URL="http://localhost:6379/0",
        )


@pytest.mark.unit
def test_redacted_summary_excludes_secrets() -> None:
    settings = Settings(
        _env_file=None,
        SECRET_KEY="super-secret-value-that-must-not-appear",
        POSTGRES_PASSWORD="pg-secret-password",
        REDIS_PASSWORD="redis-secret-password",
    )
    summary = settings.redacted_summary()
    serialized = str(summary)
    assert "super-secret-value" not in serialized
    assert "pg-secret-password" not in serialized
    assert "redis-secret-password" not in serialized
