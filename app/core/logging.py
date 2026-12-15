"""Structured JSON logging with request/correlation context and secret/PII redaction."""

from __future__ import annotations

import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

import orjson

from app.core.config import LogFormat, Settings

REDACTED_VALUE = "[REDACTED]"

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
correlation_id_ctx: ContextVar[str | None] = ContextVar("correlation_id", default=None)

_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api_key",
        "apikey",
        "password",
        "passwd",
        "password_hash",
        "current_password",
        "new_password",
        "secret",
        "secret_key",
        "jwt_signing_keys",
        "refresh_token_hmac_secret",
        "token",
        "access_token",
        "refresh_token",
        "reset_token",
        "verification_token",
        "csrf_token",
        "x-csrf-token",
        "tp_refresh_token",
        "tp_csrf_token",
        "id_token",
        "jwt",
        "bearer",
        "cookie",
        "set-cookie",
        "private_key",
        "database_url",
        "redis_url",
        "postgres_password",
        "redis_password",
        "gemini_api_key",
        "nvidia_api_key",
        "resume_text",
        "raw_resume",
        "extracted_text",
        "ocr_text",
        "raw_email_body",
        "transcript",
        "recording_url",
        "audio_bytes",
        "ssn",
        "national_id",
        "phone",
        "email",
        "oauth_code",
        "code_verifier",
        "client_secret",
        "encrypted_access_token",
        "encrypted_refresh_token",
        "webhook_secret",
        "s3_secret_access_key",
        "email_token_encryption_key",
    }
)

_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"),
        rf"\1{REDACTED_VALUE}",
    ),
    (
        re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?)([^'\"\s,}]+)"),
        rf"\1{REDACTED_VALUE}",
    ),
    (
        re.compile(r"([a-zA-Z0-9+.-]+://[^:/@\s]*:)([^@/\s]+)(@)"),
        rf"\1{REDACTED_VALUE}\3",
    ),
    (
        re.compile(r"\b(sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|ghp_[0-9A-Za-z]{20,})\b"),
        REDACTED_VALUE,
    ),
    (
        re.compile(r"(?i)(password|passwd|secret|secret_key|api_key|token)\s*=\s*([^\s,;]+)"),
        rf"\1={REDACTED_VALUE}",
    ),
)

_RESERVED_LOG_RECORD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
        "asctime",
    }
)


def scrub_text(text: str) -> str:
    """Scrub known credential/token patterns from free-form text."""
    result = text
    for pattern, replacement in _SENSITIVE_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact_mapping(value: Any, *, _depth: int = 0) -> Any:
    """Recursively redact sensitive keys and credential patterns in structured log payloads."""
    if _depth > 8:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if key_str.lower() in _SENSITIVE_KEYS:
                sanitized[key_str] = REDACTED_VALUE
            else:
                sanitized[key_str] = redact_mapping(item, _depth=_depth + 1)
        return sanitized
    if isinstance(value, list | tuple):
        return [redact_mapping(item, _depth=_depth + 1) for item in value]
    if isinstance(value, str):
        return scrub_text(value)
    return value


class RequestContextAndRedactionFilter(logging.Filter):
    """Injects request/correlation IDs and redacts sensitive fields on every log record."""

    def __init__(self, *, service_name: str, environment: str, redact: bool = True) -> None:
        super().__init__()
        self.service_name = service_name
        self.environment = environment
        self.redact = redact

    def filter(self, record: logging.LogRecord) -> bool:
        record.service = self.service_name
        record.environment = self.environment
        if not hasattr(record, "request_id") or record.request_id is None:
            record.request_id = request_id_ctx.get()
        if not hasattr(record, "correlation_id") or record.correlation_id is None:
            record.correlation_id = correlation_id_ctx.get()

        if self.redact:
            rendered = record.getMessage()
            record.msg = scrub_text(rendered)
            record.args = ()
            for attr in list(vars(record)):
                if attr in _RESERVED_LOG_RECORD_ATTRS or attr in {
                    "service",
                    "environment",
                    "request_id",
                    "correlation_id",
                }:
                    continue
                val = getattr(record, attr)
                if attr.lower() in _SENSITIVE_KEYS:
                    setattr(record, attr, REDACTED_VALUE)
                else:
                    setattr(record, attr, redact_mapping(val))
        return True


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line structured JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "severity": record.levelname,
            "service": getattr(record, "service", "recruitment-api"),
            "environment": getattr(record, "environment", "development"),
            "logger": record.name,
            "request_id": getattr(record, "request_id", None),
            "correlation_id": getattr(record, "correlation_id", None),
            "message": record.getMessage(),
        }

        extra_fields: dict[str, Any] = {}
        for attr, val in vars(record).items():
            if attr in _RESERVED_LOG_RECORD_ATTRS or attr in {
                "service",
                "environment",
                "request_id",
                "correlation_id",
            }:
                continue
            extra_fields[attr] = val

        if extra_fields:
            payload["context"] = extra_fields

        if record.exc_info:
            exc_type = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            exc_msg = scrub_text(str(record.exc_info[1])) if record.exc_info[1] else ""
            payload["exception"] = {
                "type": exc_type,
                "message": exc_msg,
                "traceback": scrub_text(self.formatException(record.exc_info)),
            }

        return orjson.dumps(payload, default=str).decode("utf-8")


class ConsoleLogFormatter(logging.Formatter):
    """Human-readable formatter for local development shells."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        req_id = getattr(record, "request_id", None) or "-"
        corr_id = getattr(record, "correlation_id", None) or "-"
        base = (
            f"{ts} [{record.levelname}] {record.name} "
            f"[req={req_id} corr={corr_id}] {record.getMessage()}"
        )
        if record.exc_info:
            return f"{base}\n{scrub_text(self.formatException(record.exc_info))}"
        return base


def configure_logging(settings: Settings) -> None:
    """Configure root and framework loggers cleanly without duplicate handlers."""
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(settings.LOG_LEVEL)

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(settings.LOG_LEVEL)
    handler.addFilter(
        RequestContextAndRedactionFilter(
            service_name=settings.SERVICE_NAME,
            environment=settings.APP_ENV.value,
            redact=settings.LOG_REDACT_SENSITIVE,
        )
    )
    if settings.LOG_FORMAT == LogFormat.CONSOLE:
        handler.setFormatter(ConsoleLogFormatter())
    else:
        handler.setFormatter(JsonLogFormatter())

    root_logger.addHandler(handler)

    for noisy_logger in ("uvicorn", "uvicorn.error", "uvicorn.access", "sqlalchemy.engine"):
        logger = logging.getLogger(noisy_logger)
        logger.handlers.clear()
        logger.propagate = True

    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(
        logging.INFO if settings.DB_ECHO else logging.WARNING
    )
