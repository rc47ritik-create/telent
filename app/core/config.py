"""Strongly typed application settings with strict environment validation."""

from __future__ import annotations

import json
from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Any, Literal
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_PLACEHOLDER_SUBSTRINGS = frozenset(
    {
        "change_me",
        "changeme",
        "dev-only",
        "placeholder",
        "your_",
        "replace_me",
    }
)

_EXACT_WEAK_VALUES = frozenset(
    {
        "example",
        "secret",
        "password",
        "postgres",
        "redis",
        "default",
        "insecure",
        "admin",
        "root",
        "test",
    }
)

_ALLOWED_JWT_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})


class AppEnv(StrEnum):
    """Supported runtime environments."""

    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogFormat(StrEnum):
    """Supported structured log output formats."""

    JSON = "json"
    CONSOLE = "console"


class EmailProviderType(StrEnum):
    """Supported email delivery adapters."""

    DEV_CAPTURE = "dev_capture"
    DISABLED = "disabled"


def _parse_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("["):
            parsed = json.loads(raw)
            if not isinstance(parsed, list):
                raise ValueError("Expected a JSON array of strings.")
            return [str(item).strip() for item in parsed if str(item).strip()]
        return [part.strip() for part in raw.split(",") if part.strip()]
    raise ValueError("Must be a list of strings or a comma-separated/JSON string.")


def _looks_like_placeholder(value: str | None) -> bool:
    if value is None:
        return True
    normalized = value.strip().lower()
    if not normalized:
        return True
    if normalized in _EXACT_WEAK_VALUES:
        return True
    return any(marker in normalized for marker in _PLACEHOLDER_SUBSTRINGS)


class Settings(BaseSettings):
    """Application configuration loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application Runtime --------------------------------------------------
    APP_NAME: str = Field(default="TalentPulse AI Platform", min_length=1, max_length=120)
    APP_VERSION: str = Field(default="0.1.0", min_length=1, max_length=40)
    APP_ENV: AppEnv = Field(default=AppEnv.DEVELOPMENT)
    DEBUG: bool = Field(default=False)
    API_V1_PREFIX: str = Field(default="/api/v1")
    SERVICE_NAME: str = Field(default="recruitment-api", min_length=1, max_length=80)

    # --- HTTP Server ----------------------------------------------------------
    HOST: str = Field(default="0.0.0.0")
    PORT: int = Field(default=8000, ge=1, le=65535)
    WORKERS: int = Field(default=1, ge=1, le=64)
    REQUEST_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0.0, le=300.0)
    MAX_REQUEST_BODY_BYTES: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    APP_URL: str = Field(default="http://localhost:8000")

    # --- Security & CORS ------------------------------------------------------
    SECRET_KEY: SecretStr | None = Field(default=None)
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )
    CORS_ALLOW_CREDENTIALS: bool = Field(default=False)
    TRUSTED_HOSTS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "api", "testserver"]
    )
    DOCS_ENABLED: bool | None = Field(default=None)

    # --- M2 Authentication, JWT & Key Rotation --------------------------------
    JWT_ALGORITHM: str = Field(default="HS256")
    JWT_ACTIVE_KID: str = Field(default="v1", min_length=1, max_length=32)
    JWT_SIGNING_KEYS: SecretStr | None = Field(default=None)
    JWT_ISSUER: str = Field(default="talentpulse-auth", min_length=1, max_length=120)
    JWT_AUDIENCE: str = Field(default="talentpulse-api", min_length=1, max_length=120)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, ge=1, le=60)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=14, ge=1, le=90)
    REFRESH_TOKEN_HMAC_SECRET: SecretStr | None = Field(default=None)

    # --- M2 Browser Refresh Cookies & CSRF ------------------------------------
    REFRESH_COOKIE_NAME: str = Field(default="tp_refresh_token", min_length=1, max_length=64)
    CSRF_COOKIE_NAME: str = Field(default="tp_csrf_token", min_length=1, max_length=64)
    COOKIE_DOMAIN: str | None = Field(default=None)
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = Field(default="lax")
    COOKIE_SECURE: bool | None = Field(default=None)

    # --- M2 Password Security (Argon2id) --------------------------------------
    PASSWORD_ARGON2_TIME_COST: int = Field(default=3, ge=1, le=20)
    PASSWORD_ARGON2_MEMORY_COST_KIB: int = Field(default=65536, ge=4096, le=1_048_576)
    PASSWORD_ARGON2_PARALLELISM: int = Field(default=1, ge=1, le=16)
    PASSWORD_MIN_LENGTH: int = Field(default=10, ge=8, le=128)
    PASSWORD_MAX_LENGTH: int = Field(default=128, ge=64, le=1024)

    # --- M2 Registration, Verification & Recovery -----------------------------
    ALLOW_CANDIDATE_SELF_REGISTRATION: bool = Field(default=True)
    REQUIRE_EMAIL_VERIFICATION: bool = Field(default=True)
    EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES: int = Field(default=1440, ge=5, le=10080)
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = Field(default=30, ge=5, le=1440)
    EMAIL_PROVIDER: EmailProviderType | None = Field(default=None)

    # --- M2 Account Protection & Rate Limiting --------------------------------
    LOGIN_MAX_FAILED_ATTEMPTS: int = Field(default=5, ge=1, le=50)
    LOGIN_LOCKOUT_MINUTES: int = Field(default=15, ge=1, le=1440)
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS: int = Field(default=10, ge=1, le=1000)
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=300, ge=10, le=86400)
    RECOVERY_RATE_LIMIT_MAX_ATTEMPTS: int = Field(default=5, ge=1, le=100)
    RECOVERY_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=900, ge=10, le=86400)
    RATE_LIMIT_REDIS_OUTAGE_POLICY: Literal["fallback_memory", "fail_closed"] = Field(
        default="fallback_memory"
    )

    # --- PostgreSQL 16 + pgvector ---------------------------------------------
    POSTGRES_HOST: str = Field(default="localhost", min_length=1)
    POSTGRES_PORT: int = Field(default=5432, ge=1, le=65535)
    POSTGRES_DB: str = Field(default="recruitment_db", min_length=1)
    POSTGRES_USER: str = Field(default="recruitment_app", min_length=1)
    POSTGRES_PASSWORD: SecretStr | None = Field(default=None)
    DATABASE_URL: SecretStr | None = Field(default=None)

    DB_POOL_SIZE: int = Field(default=10, ge=1, le=200)
    DB_MAX_OVERFLOW: int = Field(default=20, ge=0, le=200)
    DB_POOL_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0.0, le=120.0)
    DB_POOL_RECYCLE_SECONDS: int = Field(default=1800, ge=60, le=86400)
    DB_COMMAND_TIMEOUT_SECONDS: float = Field(default=15.0, gt=0.0, le=120.0)
    DB_ECHO: bool = Field(default=False)

    # --- Redis ----------------------------------------------------------------
    REDIS_HOST: str = Field(default="localhost", min_length=1)
    REDIS_PORT: int = Field(default=6379, ge=1, le=65535)
    REDIS_DB: int = Field(default=0, ge=0, le=15)
    REDIS_PASSWORD: SecretStr | None = Field(default=None)
    REDIS_URL: SecretStr | None = Field(default=None)

    REDIS_MAX_CONNECTIONS: int = Field(default=20, ge=1, le=500)
    REDIS_SOCKET_TIMEOUT_SECONDS: float = Field(default=3.0, gt=0.0, le=60.0)
    REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS: float = Field(default=3.0, gt=0.0, le=60.0)
    REDIS_KEY_PREFIX: str = Field(default="tp", min_length=1, max_length=32)

    # --- Health & Observability -----------------------------------------------
    HEALTH_CHECK_TIMEOUT_SECONDS: float = Field(default=2.5, gt=0.1, le=30.0)
    LOG_LEVEL: str = Field(default="INFO")
    LOG_FORMAT: LogFormat = Field(default=LogFormat.JSON)
    LOG_REDACT_SENSITIVE: bool = Field(default=True)

    # --- M4 Email Integration & OAuth Credentials -----------------------------
    EMAIL_TOKEN_ENCRYPTION_KEY: SecretStr | None = Field(default=None)
    EMAIL_OAUTH_STATE_TTL_SECONDS: int = Field(default=600, ge=60, le=3600)
    EMAIL_DEFAULT_SYNC_INTERVAL_MINUTES: int = Field(default=15, ge=1, le=1440)
    EMAIL_SYNC_MAX_MESSAGES_PER_RUN: int = Field(default=50, ge=1, le=500)

    GMAIL_CLIENT_ID: str | None = Field(default=None)
    GMAIL_CLIENT_SECRET: SecretStr | None = Field(default=None)
    GMAIL_OAUTH_REDIRECT_URI: str | None = Field(default=None)
    GMAIL_WEBHOOK_VERIFICATION_TOKEN: SecretStr | None = Field(default=None)

    MICROSOFT_CLIENT_ID: str | None = Field(default=None)
    MICROSOFT_CLIENT_SECRET: SecretStr | None = Field(default=None)
    MICROSOFT_TENANT_ID: str = Field(default="common", min_length=1, max_length=128)
    MICROSOFT_OAUTH_REDIRECT_URI: str | None = Field(default=None)
    MICROSOFT_WEBHOOK_CLIENT_STATE: SecretStr | None = Field(default=None)

    # --- M4 Resume Upload, Storage & Malware Scanning -------------------------
    RESUME_MAX_FILE_SIZE_BYTES: int = Field(default=10_485_760, ge=1024, le=52_428_800)
    RESUME_MAX_FILES_PER_UPLOAD: int = Field(default=10, ge=1, le=25)
    RESUME_MAX_UPLOAD_REQUEST_BYTES: int = Field(default=110_000_000, ge=10_485_760, le=300_000_000)
    RESUME_STORAGE_BACKEND: Literal["local", "s3"] = Field(default="local")
    RESUME_LOCAL_STORAGE_PATH: str = Field(default="/tmp/talentpulse_resumes")  # noqa: S108
    S3_ENDPOINT_URL: str | None = Field(default=None)
    S3_REGION: str = Field(default="us-east-1", min_length=1, max_length=64)
    S3_BUCKET_NAME: str = Field(default="talentpulse-resumes", min_length=1, max_length=128)
    S3_ACCESS_KEY_ID: SecretStr | None = Field(default=None)
    S3_SECRET_ACCESS_KEY: SecretStr | None = Field(default=None)
    S3_USE_SSL: bool = Field(default=True)

    MALWARE_SCAN_POLICY: Literal["clamav", "quarantine_unscanned", "allow_unscanned_dev"] = Field(
        default="quarantine_unscanned"
    )
    CLAMAV_HOST: str | None = Field(default=None)
    CLAMAV_PORT: int = Field(default=3310, ge=1, le=65535)
    CLAMAV_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0.1, le=60.0)

    # --- M4 Extraction, OCR & Intelligent Resume Parsing ----------------------
    OCR_PROVIDER: Literal["tesseract", "disabled"] = Field(default="tesseract")
    OCR_LANGUAGES: str = Field(default="eng+hin", min_length=2, max_length=64)
    OCR_MIN_TEXT_CHARS_THRESHOLD: int = Field(default=120, ge=20, le=5000)
    OCR_MAX_PAGES: int = Field(default=15, ge=1, le=50)

    RESUME_PARSER_MODE: Literal["deterministic", "nvidia_hybrid"] = Field(default="deterministic")
    NVIDIA_API_KEY: SecretStr | None = Field(default=None)
    NVIDIA_API_BASE_URL: str = Field(default="https://integrate.api.nvidia.com/v1")
    NVIDIA_RESUME_MODEL: str = Field(default="meta/llama-3.1-70b-instruct")
    NVIDIA_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=1.0, le=120.0)
    NVIDIA_MAX_RETRIES: int = Field(default=2, ge=0, le=5)

    # --- M4 Pipeline & Background Worker --------------------------------------
    RESUME_PIPELINE_MAX_RETRIES: int = Field(default=3, ge=0, le=10)
    RESUME_PIPELINE_RETRY_BASE_SECONDS: int = Field(default=15, ge=1, le=3600)
    RESUME_WORKER_POLL_INTERVAL_SECONDS: float = Field(default=1.0, gt=0.05, le=60.0)
    RESUME_WORKER_HEARTBEAT_TTL_SECONDS: int = Field(default=30, ge=5, le=300)

    @field_validator("API_V1_PREFIX")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith("/"):
            raise ValueError("API_V1_PREFIX must start with '/'.")
        if len(cleaned) > 1 and cleaned.endswith("/"):
            cleaned = cleaned.rstrip("/")
        return cleaned

    @field_validator("CORS_ORIGINS", "TRUSTED_HOSTS", mode="before")
    @classmethod
    def parse_string_lists(cls, value: Any) -> list[str]:
        return _parse_str_list(value)

    @field_validator("JWT_ALGORITHM")
    @classmethod
    def validate_jwt_algorithm(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in _ALLOWED_JWT_ALGORITHMS:
            raise ValueError(f"JWT_ALGORITHM must be one of {sorted(_ALLOWED_JWT_ALGORITHMS)}.")
        return normalized

    @field_validator("LOG_LEVEL")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if normalized not in allowed:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(allowed)}.")
        return normalized

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if not raw:
            return None
        if not raw.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "DATABASE_URL must use the asyncpg driver scheme 'postgresql+asyncpg://'."
            )
        return SecretStr(raw)

    @field_validator("REDIS_URL")
    @classmethod
    def validate_redis_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if not raw:
            return None
        if not (raw.startswith("redis://") or raw.startswith("rediss://")):
            raise ValueError("REDIS_URL must start with 'redis://' or 'rediss://'.")
        return SecretStr(raw)

    @model_validator(mode="after")
    def validate_security_boundaries(self) -> Settings:
        if self.PASSWORD_MAX_LENGTH < self.PASSWORD_MIN_LENGTH:
            raise ValueError("PASSWORD_MAX_LENGTH must be >= PASSWORD_MIN_LENGTH.")

        if self.CORS_ALLOW_CREDENTIALS and "*" in self.CORS_ORIGINS:
            raise ValueError(
                "Wildcard '*' in CORS_ORIGINS cannot be combined with CORS_ALLOW_CREDENTIALS=true."
            )

        if self.COOKIE_SAMESITE == "none" and not self.effective_cookie_secure:
            raise ValueError("COOKIE_SAMESITE='none' requires COOKIE_SECURE=true.")

        parsed_keys = self._parse_jwt_signing_keys()
        if parsed_keys is not None:
            if self.JWT_ACTIVE_KID not in parsed_keys:
                raise ValueError(
                    f"JWT_ACTIVE_KID '{self.JWT_ACTIVE_KID}' must exist in JWT_SIGNING_KEYS."
                )
            for kid, key_val in parsed_keys.items():
                if len(key_val) < 32 or (self.is_production and _looks_like_placeholder(key_val)):
                    raise ValueError(
                        f"JWT signing key '{kid}' must be >= 32 chars and non-placeholder."
                    )

        if self.APP_ENV == AppEnv.PRODUCTION:
            if self.DEBUG:
                raise ValueError("DEBUG=true is forbidden when APP_ENV=production.")
            if self.DB_ECHO:
                raise ValueError("DB_ECHO=true is forbidden when APP_ENV=production.")

            if parsed_keys is None:
                secret_val = self.SECRET_KEY.get_secret_value() if self.SECRET_KEY else ""
                if len(secret_val) < 32 or _looks_like_placeholder(secret_val):
                    raise ValueError(
                        "SECRET_KEY must be at least 32 characters and non-placeholder "
                        "in production."
                    )

            if self.REFRESH_TOKEN_HMAC_SECRET is not None:
                hmac_val = self.REFRESH_TOKEN_HMAC_SECRET.get_secret_value()
                if len(hmac_val) < 32 or _looks_like_placeholder(hmac_val):
                    raise ValueError(
                        "REFRESH_TOKEN_HMAC_SECRET must be >= 32 characters and non-placeholder."
                    )

            if self.EMAIL_PROVIDER == EmailProviderType.DEV_CAPTURE:
                raise ValueError("EMAIL_PROVIDER=dev_capture is forbidden when APP_ENV=production.")

            if not self.CORS_ORIGINS or "*" in self.CORS_ORIGINS:
                raise ValueError(
                    "CORS_ORIGINS must define explicit origins (no wildcard '*') in production."
                )

            if self.DATABASE_URL is None:
                pg_pw = self.POSTGRES_PASSWORD.get_secret_value() if self.POSTGRES_PASSWORD else ""
                if _looks_like_placeholder(pg_pw):
                    raise ValueError(
                        "Production requires DATABASE_URL or a non-placeholder POSTGRES_PASSWORD."
                    )

            if self.REDIS_URL is None:
                redis_pw = self.REDIS_PASSWORD.get_secret_value() if self.REDIS_PASSWORD else ""
                if _looks_like_placeholder(redis_pw):
                    raise ValueError(
                        "Production requires REDIS_URL or a non-placeholder REDIS_PASSWORD."
                    )

            if self.MALWARE_SCAN_POLICY == "allow_unscanned_dev":
                raise ValueError(
                    "MALWARE_SCAN_POLICY=allow_unscanned_dev is forbidden when APP_ENV=production."
                )

            if self.EMAIL_TOKEN_ENCRYPTION_KEY is not None:
                enc_val = self.EMAIL_TOKEN_ENCRYPTION_KEY.get_secret_value()
                if len(enc_val) < 32 or _looks_like_placeholder(enc_val):
                    raise ValueError(
                        "EMAIL_TOKEN_ENCRYPTION_KEY must be >= 32 characters and non-placeholder."
                    )

        return self

    def _parse_jwt_signing_keys(self) -> dict[str, str] | None:
        if self.JWT_SIGNING_KEYS is None:
            return None
        raw = self.JWT_SIGNING_KEYS.get_secret_value().strip()
        if not raw:
            return None
        loaded = json.loads(raw)
        if not isinstance(loaded, dict) or not loaded:
            raise ValueError("JWT_SIGNING_KEYS must be a non-empty JSON object mapping kid -> key.")
        return {str(k).strip(): str(v) for k, v in loaded.items() if str(k).strip()}

    @property
    def jwt_key_ring(self) -> dict[str, str]:
        """Return mapping of kid -> signing secret for JWT issuance and verification."""
        parsed = self._parse_jwt_signing_keys()
        if parsed is not None:
            return parsed
        fallback = (
            self.SECRET_KEY.get_secret_value()
            if self.SECRET_KEY is not None and self.SECRET_KEY.get_secret_value().strip()
            else "dev-only-insecure-ephemeral-signing-key-32chars"
        )
        return {self.JWT_ACTIVE_KID: fallback}

    @property
    def refresh_hmac_secret(self) -> bytes:
        """Return HMAC-SHA256 key bytes for hashing refresh and one-time tokens."""
        if self.REFRESH_TOKEN_HMAC_SECRET is not None:
            raw = self.REFRESH_TOKEN_HMAC_SECRET.get_secret_value().strip()
            if raw:
                return raw.encode("utf-8")
        return self.jwt_key_ring[self.JWT_ACTIVE_KID].encode("utf-8")

    @property
    def effective_cookie_secure(self) -> bool:
        """Default to Secure cookies in production unless explicitly configured."""
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return self.is_production

    @property
    def effective_email_provider(self) -> EmailProviderType:
        """Return configured email provider (dev_capture in dev/test, disabled in prod)."""
        if self.EMAIL_PROVIDER is not None:
            return self.EMAIL_PROVIDER
        if self.is_production:
            return EmailProviderType.DISABLED
        return EmailProviderType.DEV_CAPTURE

    @property
    def is_production(self) -> bool:
        """Return True when running in production mode."""
        return self.APP_ENV == AppEnv.PRODUCTION

    @property
    def is_docs_enabled(self) -> bool:
        """Disable interactive API docs by default in production unless explicitly enabled."""
        if self.DOCS_ENABLED is not None:
            return self.DOCS_ENABLED
        return not self.is_production

    @property
    def sqlalchemy_database_url(self) -> str:
        """Return the asyncpg SQLAlchemy connection URL."""
        if self.DATABASE_URL is not None:
            return self.DATABASE_URL.get_secret_value()
        password = self.POSTGRES_PASSWORD.get_secret_value() if self.POSTGRES_PASSWORD else ""
        if password:
            auth = f"{quote_plus(self.POSTGRES_USER)}:{quote_plus(password)}"
        else:
            auth = quote_plus(self.POSTGRES_USER)
        return (
            f"postgresql+asyncpg://{auth}@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}"
            f"/{self.POSTGRES_DB}"
        )

    @property
    def redis_connection_url(self) -> str:
        """Return the Redis connection URL."""
        if self.REDIS_URL is not None:
            return self.REDIS_URL.get_secret_value()
        password = self.REDIS_PASSWORD.get_secret_value() if self.REDIS_PASSWORD else ""
        if password:
            return (
                f"redis://:{quote_plus(password)}@{self.REDIS_HOST}:{self.REDIS_PORT}"
                f"/{self.REDIS_DB}"
            )
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    @property
    def effective_email_token_encryption_secret(self) -> str:
        """Return secret material used to encrypt stored OAuth credentials at rest."""
        if self.EMAIL_TOKEN_ENCRYPTION_KEY is not None:
            raw = self.EMAIL_TOKEN_ENCRYPTION_KEY.get_secret_value().strip()
            if raw:
                return raw
        return self.jwt_key_ring[self.JWT_ACTIVE_KID]

    @property
    def effective_gmail_redirect_uri(self) -> str:
        if self.GMAIL_OAUTH_REDIRECT_URI:
            return self.GMAIL_OAUTH_REDIRECT_URI.strip()
        base = self.APP_URL.rstrip("/")
        return f"{base}{self.API_V1_PREFIX}/email-accounts/gmail/callback"

    @property
    def effective_microsoft_redirect_uri(self) -> str:
        if self.MICROSOFT_OAUTH_REDIRECT_URI:
            return self.MICROSOFT_OAUTH_REDIRECT_URI.strip()
        base = self.APP_URL.rstrip("/")
        return f"{base}{self.API_V1_PREFIX}/email-accounts/microsoft/callback"

    def redacted_summary(self) -> dict[str, Any]:
        """Return non-sensitive metadata suitable for diagnostics or startup logs."""
        return {
            "app_name": self.APP_NAME,
            "app_version": self.APP_VERSION,
            "app_env": self.APP_ENV.value,
            "service_name": self.SERVICE_NAME,
            "api_v1_prefix": self.API_V1_PREFIX,
            "docs_enabled": self.is_docs_enabled,
            "jwt_algorithm": self.JWT_ALGORITHM,
            "jwt_active_kid": self.JWT_ACTIVE_KID,
            "access_token_expire_minutes": self.ACCESS_TOKEN_EXPIRE_MINUTES,
            "email_provider": self.effective_email_provider.value,
            "resume_storage_backend": self.RESUME_STORAGE_BACKEND,
            "malware_scan_policy": self.MALWARE_SCAN_POLICY,
            "resume_parser_mode": self.RESUME_PARSER_MODE,
            "ocr_provider": self.OCR_PROVIDER,
            "db_pool_size": self.DB_POOL_SIZE,
            "db_max_overflow": self.DB_MAX_OVERFLOW,
            "redis_max_connections": self.REDIS_MAX_CONNECTIONS,
            "log_format": self.LOG_FORMAT.value,
        }


def load_settings(**overrides: Any) -> Settings:
    """Instantiate a fresh Settings object (preferable for tests and app factories)."""
    return Settings(**overrides)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings for CLI utilities (e.g., Alembic migrations)."""
    return Settings()
