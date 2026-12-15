"""Unit tests for Argon2id password policy, JWT key rotation, and opaque token hashing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from app.core.config import AppEnv, Settings, load_settings
from app.core.exceptions import AuthenticationError, BadRequestError
from app.modules.authentication.passwords import PasswordService
from app.modules.authentication.tokens import TokenService


def _make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "APP_ENV": AppEnv.TEST,
        "DATABASE_URL": "postgresql+asyncpg://postgres:test_pass@localhost:5432/recruitment_test",
        "REDIS_URL": "redis://localhost:6379/15",
        "SECRET_KEY": "unit-test-secret-key-at-least-32-chars!!",
        "JWT_SIGNING_KEYS": (
            '{"k1":"key-one-unit-test-secret-at-least-32-chars",'
            '"k2":"key-two-unit-test-secret-at-least-32-chars"}'
        ),
        "JWT_ACTIVE_KID": "k2",
        "REFRESH_TOKEN_HMAC_SECRET": "refresh-hmac-unit-test-secret-at-least-32-chars",
        "PASSWORD_ARGON2_TIME_COST": 2,
        "PASSWORD_ARGON2_MEMORY_COST_KIB": 19456,
        "PASSWORD_ARGON2_PARALLELISM": 1,
    }
    base.update(overrides)
    return load_settings(**base)  # type: ignore[arg-type]


def test_argon2id_hash_verify_and_rehash_detection() -> None:
    settings = _make_settings()
    service = PasswordService(settings)

    pw = "Correct-Horse-Battery-Staple-99!"
    hashed = service.hash_password(pw)
    assert hashed.startswith("$argon2id$")
    assert service.verify_password(pw, hashed) is True
    assert service.verify_password("WrongPassword-99!", hashed) is False
    assert service.verify_password(pw, "not-a-valid-phc-hash") is False
    assert service.needs_rehash(hashed) is False

    # Increasing cost factor triggers rehash check cleanly
    harder_settings = _make_settings(PASSWORD_ARGON2_TIME_COST=3)
    harder_service = PasswordService(harder_settings)
    assert harder_service.needs_rehash(hashed) is True


def test_password_policy_bounds_and_dos_length_protection() -> None:
    settings = _make_settings()
    service = PasswordService(settings)

    with pytest.raises(BadRequestError, match="at least 10"):
        service.hash_password("Short1!")

    with pytest.raises(BadRequestError, match="must not exceed 128"):
        service.hash_password("A1b2c3d4" * 20)

    # Verify PASSWORD_MAX_LENGTH=300 still enforces the 1024-byte UTF-8 DoS ceiling
    wide_settings = _make_settings(PASSWORD_MAX_LENGTH=300)
    wide_service = PasswordService(wide_settings)
    over_byte_limit = "😀" * 260  # 260 chars <= 300, but 1040 bytes > 1024
    with pytest.raises(BadRequestError, match="byte length"):
        wide_service.hash_password(over_byte_limit)

    with pytest.raises(BadRequestError, match="blank"):
        service.hash_password(" " * 16)

    with pytest.raises(BadRequestError, match="distinct"):
        service.hash_password("aaaaabbbbbccccc")

    # verify_password never raises on oversized or empty input
    hashed = service.hash_password("ValidStrongPassphrase_2026!")
    assert service.verify_password("X" * 200, hashed) is False
    assert service.verify_password("", hashed) is False


def test_jwt_sign_verify_and_kid_key_rotation() -> None:
    # Issue with k1 active
    settings_k1 = _make_settings(JWT_ACTIVE_KID="k1")
    svc_k1 = TokenService(settings_k1)
    user_id = uuid4()
    session_id = uuid4()

    token_k1, expires_in = svc_k1.create_access_token(
        user_id=user_id,
        token_version=2,
        session_id=session_id,
    )
    assert expires_in == settings_k1.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    header = jwt.get_unverified_header(token_k1)
    assert header["kid"] == "k1"
    assert header["alg"] == "HS256"

    # Rotate active key to k2 while k1 remains in ring -> k1 token still verifies
    settings_k2 = _make_settings(JWT_ACTIVE_KID="k2")
    svc_k2 = TokenService(settings_k2)
    claims = svc_k2.verify_access_token(token_k1)
    assert claims.sub == user_id
    assert claims.sid == session_id
    assert claims.ver == 2
    assert claims.kid == "k1"

    # Once k1 is retired from ring, k1 token is rejected
    settings_k2_only = _make_settings(
        JWT_SIGNING_KEYS='{"k2":"key-two-unit-test-secret-at-least-32-chars"}',
        JWT_ACTIVE_KID="k2",
    )
    svc_k2_only = TokenService(settings_k2_only)
    with pytest.raises(AuthenticationError, match="Unknown or rotated-out"):
        svc_k2_only.verify_access_token(token_k1)


def test_jwt_rejects_alg_none_wrong_alg_wrong_iss_aud_and_expired() -> None:
    settings = _make_settings()
    svc = TokenService(settings)
    now = datetime.now(tz=UTC)
    base_payload = {
        "sub": str(uuid4()),
        "jti": "jti-1",
        "ver": 1,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
    }

    # Unsigned alg=none token
    none_tok = jwt.encode(base_payload, "", algorithm="none", headers={"kid": "k2"})
    with pytest.raises(AuthenticationError):
        svc.verify_access_token(none_tok)

    # Wrong algorithm (HS512 instead of HS256)
    hs512_tok = jwt.encode(
        base_payload,
        settings.jwt_key_ring["k2"],
        algorithm="HS512",
        headers={"kid": "k2"},
    )
    with pytest.raises(AuthenticationError):
        svc.verify_access_token(hs512_tok)

    # Wrong issuer
    bad_iss_payload = {**base_payload, "iss": "evil-issuer"}
    bad_iss_tok = jwt.encode(
        bad_iss_payload,
        settings.jwt_key_ring["k2"],
        algorithm="HS256",
        headers={"kid": "k2"},
    )
    with pytest.raises(AuthenticationError):
        svc.verify_access_token(bad_iss_tok)

    # Wrong audience
    bad_aud_payload = {**base_payload, "aud": "wrong-aud"}
    bad_aud_tok = jwt.encode(
        bad_aud_payload,
        settings.jwt_key_ring["k2"],
        algorithm="HS256",
        headers={"kid": "k2"},
    )
    with pytest.raises(AuthenticationError):
        svc.verify_access_token(bad_aud_tok)

    # Expired token
    expired_payload = {
        **base_payload,
        "iat": int((now - timedelta(minutes=10)).timestamp()),
        "nbf": int((now - timedelta(minutes=10)).timestamp()),
        "exp": int((now - timedelta(minutes=1)).timestamp()),
    }
    expired_tok = jwt.encode(
        expired_payload,
        settings.jwt_key_ring["k2"],
        algorithm="HS256",
        headers={"kid": "k2"},
    )
    with pytest.raises(AuthenticationError):
        svc.verify_access_token(expired_tok)


def test_opaque_tokens_and_hmac_hashing() -> None:
    settings = _make_settings()
    svc = TokenService(settings)

    raw_a = svc.generate_opaque_token()
    raw_b = svc.generate_opaque_token()
    assert raw_a != raw_b
    assert len(raw_a) >= 48

    digest_a1 = svc.hash_opaque_token(raw_a)
    digest_a2 = svc.hash_opaque_token(raw_a)
    digest_b = svc.hash_opaque_token(raw_b)
    assert digest_a1 == digest_a2
    assert digest_a1 != raw_a
    assert digest_a1 != digest_b
    assert len(digest_a1) == 64
