"""JWT/JWS access token lifecycle with key rotation (kid) and opaque token HMAC hashing."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from jwt import InvalidTokenError

from app.common.ids import generate_request_id
from app.core.config import Settings
from app.core.exceptions import AuthenticationError


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    """Validated server-side representation of a decoded JWT access token."""

    sub: UUID
    jti: str
    ver: int
    sid: UUID | None
    iat: int
    exp: int
    iss: str
    aud: str
    kid: str


class TokenService:
    """Issues and validates signed JWT access tokens and opaque HMAC-hashed tokens."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def create_access_token(
        self,
        *,
        user_id: UUID,
        token_version: int,
        session_id: UUID | None = None,
    ) -> tuple[str, int]:
        """Issue a short-lived JWT access token and return (token, expires_in_seconds)."""
        now = datetime.now(tz=UTC)
        ttl_seconds = self._settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        exp_dt = now + timedelta(seconds=ttl_seconds)

        kid = self._settings.JWT_ACTIVE_KID
        key_ring = self._settings.jwt_key_ring
        signing_key = key_ring[kid]

        payload: dict[str, str | int] = {
            "sub": str(user_id),
            "jti": generate_request_id(),
            "ver": int(token_version),
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "exp": int(exp_dt.timestamp()),
            "iss": self._settings.JWT_ISSUER,
            "aud": self._settings.JWT_AUDIENCE,
        }
        if session_id is not None:
            payload["sid"] = str(session_id)

        token = jwt.encode(
            payload,
            signing_key,
            algorithm=self._settings.JWT_ALGORITHM,
            headers={"kid": kid, "typ": "JWT"},
        )
        return token, ttl_seconds

    def verify_access_token(self, token: str) -> AccessTokenClaims:
        """Strictly verify signature, explicit algorithm, kid, issuer, audience, and claims."""
        if not token or len(token) > 8192:
            raise AuthenticationError("Invalid or malformed access token.")

        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise AuthenticationError("Invalid access token header.") from exc

        alg = header.get("alg")
        if alg != self._settings.JWT_ALGORITHM:
            raise AuthenticationError("Unsupported or mismatched token signing algorithm.")

        kid = header.get("kid")
        key_ring = self._settings.jwt_key_ring
        if not isinstance(kid, str) or kid not in key_ring:
            raise AuthenticationError("Unknown or rotated-out signing key identifier.")

        verification_key = key_ring[kid]
        try:
            decoded = jwt.decode(
                token,
                verification_key,
                algorithms=[self._settings.JWT_ALGORITHM],
                issuer=self._settings.JWT_ISSUER,
                audience=self._settings.JWT_AUDIENCE,
                options={
                    "require": ["sub", "jti", "ver", "iat", "exp", "iss", "aud"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_nbf": True,
                    "verify_iat": True,
                    "verify_iss": True,
                    "verify_aud": True,
                },
            )
        except InvalidTokenError as exc:
            raise AuthenticationError("Access token is invalid or expired.") from exc

        try:
            sub_uuid = UUID(str(decoded["sub"]))
            sid_raw = decoded.get("sid")
            sid_uuid = UUID(str(sid_raw)) if sid_raw is not None else None
            ver_int = int(decoded["ver"])
            if ver_int < 1:
                raise ValueError("Invalid token version.")
            return AccessTokenClaims(
                sub=sub_uuid,
                jti=str(decoded["jti"]),
                ver=ver_int,
                sid=sid_uuid,
                iat=int(decoded["iat"]),
                exp=int(decoded["exp"]),
                iss=str(decoded["iss"]),
                aud=str(decoded["aud"]),
                kid=kid,
            )
        except (ValueError, TypeError, KeyError) as exc:
            raise AuthenticationError("Access token claims are malformed.") from exc

    @staticmethod
    def generate_opaque_token() -> str:
        """Generate a 384-bit cryptographically random URL-safe token."""
        return secrets.token_urlsafe(48)

    @staticmethod
    def generate_csrf_token() -> str:
        """Generate a 256-bit CSRF token."""
        return secrets.token_urlsafe(32)

    def hash_opaque_token(self, raw_token: str) -> str:
        """Return deterministic HMAC-SHA256 hex digest for storage and lookup."""
        return hmac.new(
            self._settings.refresh_hmac_secret,
            raw_token.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
