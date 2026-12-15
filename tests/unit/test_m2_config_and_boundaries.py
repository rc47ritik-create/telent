"""Unit tests for M2 production configuration validation and email adapter boundaries."""

from __future__ import annotations

import pytest
from app.core.config import AppEnv, EmailProviderType, load_settings
from app.modules.authentication.email import (
    DevCaptureEmailProvider,
    DisabledEmailProvider,
    EmailDeliveryError,
    build_email_provider,
)
from pydantic import ValidationError


def _valid_prod_kwargs(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "_env_file": None,
        "APP_ENV": AppEnv.PRODUCTION,
        "DEBUG": False,
        "DB_ECHO": False,
        "DOCS_ENABLED": False,
        "DATABASE_URL": "postgresql+asyncpg://svc:StrongProdDbPass_9918!@db.internal:5432/prod_db",
        "REDIS_URL": "redis://:StrongProdRedisPass_9918!@redis.internal:6379/0",
        "CORS_ORIGINS": ["https://app.talentpulse.example"],
        "TRUSTED_HOSTS": ["api.talentpulse.example"],
        "SECRET_KEY": "prod-master-secret-key-with-entropy-32chars!!",
        "JWT_SIGNING_KEYS": '{"k1":"prod-jwt-signing-key-with-entropy-32chars!!"}',
        "JWT_ACTIVE_KID": "k1",
        "REFRESH_TOKEN_HMAC_SECRET": "prod-refresh-hmac-secret-with-entropy-32chars!!",
        "EMAIL_PROVIDER": EmailProviderType.DISABLED,
        "COOKIE_SECURE": True,
        "COOKIE_SAMESITE": "lax",
    }
    base.update(overrides)
    return base


def test_production_forbids_dev_capture_email_provider() -> None:
    with pytest.raises(ValidationError, match="dev_capture"):
        load_settings(**_valid_prod_kwargs(EMAIL_PROVIDER=EmailProviderType.DEV_CAPTURE))  # type: ignore[arg-type]

    prod_settings = load_settings(**_valid_prod_kwargs())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="forbidden in production"):
        DevCaptureEmailProvider(prod_settings)

    provider = build_email_provider(prod_settings)
    assert isinstance(provider, DisabledEmailProvider)


async def test_disabled_email_provider_fails_honestly_with_503() -> None:
    provider = DisabledEmailProvider()
    with pytest.raises(EmailDeliveryError) as exc_info:
        await provider.send_verification_email(to_email="a@example.com", token="tok")
    assert exc_info.value.status_code == 503


def test_production_validates_jwt_key_ring_active_kid_and_cookie_samesite() -> None:
    with pytest.raises(ValidationError, match="JWT_ACTIVE_KID"):
        load_settings(**_valid_prod_kwargs(JWT_ACTIVE_KID="missing-kid"))  # type: ignore[arg-type]

    with pytest.raises(ValidationError, match="JWT signing key"):
        load_settings(
            **_valid_prod_kwargs(
                JWT_SIGNING_KEYS='{"k1":"change_me_jwt_key_with_placeholder_text"}'
            )  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError, match="COOKIE_SECURE=true"):
        load_settings(
            **_valid_prod_kwargs(COOKIE_SAMESITE="none", COOKIE_SECURE=False)  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError, match="REFRESH_TOKEN_HMAC_SECRET"):
        load_settings(
            **_valid_prod_kwargs(REFRESH_TOKEN_HMAC_SECRET="too-short")  # type: ignore[arg-type]
        )
