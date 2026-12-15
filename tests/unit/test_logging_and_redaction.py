"""Unit tests for structured JSON logging, trace propagation, and PII/secret redaction."""

from __future__ import annotations

import json
import logging

import pytest
from app.core.logging import (
    REDACTED_VALUE,
    JsonLogFormatter,
    RequestContextAndRedactionFilter,
    correlation_id_ctx,
    request_id_ctx,
    scrub_text,
)


@pytest.mark.unit
def test_json_formatter_includes_trace_ids_and_redacts_secrets() -> None:
    req_token = request_id_ctx.set("req-123")
    corr_token = correlation_id_ctx.set("corr-456")
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="Connecting with Bearer my-jwt-secret-token to postgresql+asyncpg://u:pw123@db/app",
            args=(),
            exc_info=None,
        )
        record.authorization = "Bearer top-secret"
        record.candidate_payload = {
            "email": "candidate@example.com",
            "resume_text": "Confidential resume content",
            "role": "Backend Engineer",
        }

        log_filter = RequestContextAndRedactionFilter(
            service_name="recruitment-api",
            environment="test",
            redact=True,
        )
        assert log_filter.filter(record) is True

        formatted = JsonLogFormatter().format(record)
        parsed = json.loads(formatted)

        assert parsed["service"] == "recruitment-api"
        assert parsed["environment"] == "test"
        assert parsed["severity"] == "INFO"
        assert parsed["request_id"] == "req-123"
        assert parsed["correlation_id"] == "corr-456"
        assert "my-jwt-secret-token" not in parsed["message"]
        assert "pw123" not in parsed["message"]
        assert parsed["context"]["authorization"] == REDACTED_VALUE
        assert parsed["context"]["candidate_payload"]["email"] == REDACTED_VALUE
        assert parsed["context"]["candidate_payload"]["resume_text"] == REDACTED_VALUE
        assert parsed["context"]["candidate_payload"]["role"] == "Backend Engineer"
    finally:
        request_id_ctx.reset(req_token)
        correlation_id_ctx.reset(corr_token)


@pytest.mark.unit
def test_scrub_text_redacts_api_keys_and_passwords() -> None:
    raw = "api_key=supersecret123 sk-abc123def456ghi789 AIzaSyD12345678901234567890123"
    scrubbed = scrub_text(raw)
    assert "supersecret123" not in scrubbed
    assert "sk-abc123def456ghi789" not in scrubbed
    assert "AIzaSyD" not in scrubbed
