"""Credential encryption at rest and CSRF-protected OAuth 2.0 state/PKCE management."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import BaseModel

from app.core.config import Settings
from app.integrations.email.exceptions import OAuthExchangeError
from app.integrations.redis.client import RedisManager


def derive_fernet_key(secret_material: str) -> bytes:
    """Derive a valid 32-byte urlsafe Fernet key using HKDF-SHA256."""
    raw = secret_material.strip().encode("utf-8")
    # If the user already supplied a valid 44-char Fernet key, validate and use directly.
    if len(raw) == 44:
        import contextlib

        with contextlib.suppress(Exception):
            decoded = base64.urlsafe_b64decode(raw)
            if len(decoded) == 32:
                Fernet(raw)
                return raw
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"talentpulse-m4-email-token-salt-v1",
        info=b"email-oauth-credentials",
    )
    derived = hkdf.derive(raw)
    return base64.urlsafe_b64encode(derived)


class CredentialCipher:
    """Authenticated encryption wrapper (Fernet AES-128-CBC + HMAC-SHA256) for OAuth tokens."""

    def __init__(self, secret_material: str) -> None:
        self._fernet = Fernet(derive_fernet_key(secret_material))

    def encrypt(self, plaintext: str) -> str:
        """Encrypt sensitive token string; returns UTF-8 encoded ciphertext."""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt token ciphertext; raises OAuthExchangeError on tampering or wrong key."""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise OAuthExchangeError(
                "Stored email credentials could not be decrypted; reconnect account."
            ) from exc


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class OAuthStateRecord(BaseModel):
    """Server-side OAuth authorization session bound to org, user, provider, and PKCE."""

    state: str
    nonce: str
    provider: str
    organization_id: UUID
    user_id: UUID
    redirect_uri: str
    code_verifier: str
    sync_interval_minutes: int
    filter_rules: dict[str, Any]
    created_at: datetime


class OAuthStateManager:
    """Single-use, CSRF-safe OAuth state storage backed by Redis with HMAC fallback."""

    _NAMESPACE = "email_oauth_state"

    def __init__(
        self,
        settings: Settings,
        redis_manager: RedisManager | None = None,
    ) -> None:
        self._settings = settings
        self._redis = redis_manager
        self._hmac_key = hashlib.sha256(
            settings.effective_email_token_encryption_secret.encode("utf-8")
        ).digest()
        self._memory_fallback: dict[str, str] = {}

    def _sign_state_token(self, raw_state: str) -> str:
        sig = hmac.new(self._hmac_key, raw_state.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
        return f"{raw_state}.{sig}"

    def _verify_state_signature(self, signed_state: str) -> bool:
        raw_state, sep, sig = signed_state.partition(".")
        if not sep or not raw_state or not sig:
            return False
        expected = hmac.new(
            self._hmac_key, raw_state.encode("utf-8"), hashlib.sha256
        ).hexdigest()[:24]
        return hmac.compare_digest(sig, expected)

    async def create_state(
        self,
        *,
        provider: str,
        organization_id: UUID,
        user_id: UUID,
        redirect_uri: str,
        sync_interval_minutes: int,
        filter_rules: dict[str, Any],
    ) -> tuple[str, str]:
        """Create and persist a single-use OAuth state and return (signed_state, code_challenge)."""
        raw_state = secrets.token_urlsafe(24)
        signed_state = self._sign_state_token(raw_state)
        verifier, challenge = generate_pkce_pair()
        record = OAuthStateRecord(
            state=signed_state,
            nonce=secrets.token_urlsafe(16),
            provider=provider,
            organization_id=organization_id,
            user_id=user_id,
            redirect_uri=redirect_uri,
            code_verifier=verifier,
            sync_interval_minutes=sync_interval_minutes,
            filter_rules=filter_rules,
            created_at=datetime.now(tz=UTC),
        )
        serialized = record.model_dump_json()
        ttl = self._settings.EMAIL_OAUTH_STATE_TTL_SECONDS

        stored_in_redis = False
        if self._redis is not None:
            try:
                await self._redis.cache.set(
                    self._NAMESPACE, signed_state, serialized, ttl_seconds=ttl
                )
                stored_in_redis = True
            except Exception:
                stored_in_redis = False

        if not stored_in_redis:
            self._memory_fallback[signed_state] = serialized

        return signed_state, challenge

    async def consume_state(self, *, provider: str, signed_state: str) -> OAuthStateRecord:
        """Validate signature + consume single-use OAuth state record."""
        if not self._verify_state_signature(signed_state):
            raise OAuthExchangeError("Invalid or tampered OAuth state parameter.")

        raw_payload: str | None = None
        if self._redis is not None:
            try:
                raw_payload = await self._redis.cache.get(self._NAMESPACE, signed_state)
                if raw_payload is not None:
                    await self._redis.cache.delete(self._NAMESPACE, signed_state)
            except Exception:
                raw_payload = None

        if raw_payload is None:
            raw_payload = self._memory_fallback.pop(signed_state, None)

        if raw_payload is None:
            raise OAuthExchangeError("OAuth state is missing, expired, or already consumed.")

        data = json.loads(raw_payload)
        record = OAuthStateRecord.model_validate(data)
        if record.provider != provider:
            raise OAuthExchangeError("OAuth state provider mismatch.")

        age_seconds = (datetime.now(tz=UTC) - record.created_at).total_seconds()
        if age_seconds > self._settings.EMAIL_OAUTH_STATE_TTL_SECONDS:
            raise OAuthExchangeError("OAuth authorization session has expired.")

        return record
