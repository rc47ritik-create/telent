"""Unit tests for consistent error responses and exception sanitization."""

from __future__ import annotations

import httpx
import pytest
from app.core.exceptions import DatabaseError, ErrorCode
from app.main import create_app
from fastapi import FastAPI
from httpx import ASGITransport
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from tests.conftest import FakeDatabaseManager, FakeRedisManager


class SampleBody(BaseModel):
    count: int


def _build_test_app_with_fault_routes(test_settings) -> FastAPI:
    app = create_app(
        settings=test_settings,
        db_manager=FakeDatabaseManager(),  # type: ignore[arg-type]
        redis_manager=FakeRedisManager(),  # type: ignore[arg-type]
    )

    @app.post("/_test/validate")
    async def validate_route(body: SampleBody) -> dict[str, int]:
        return {"count": body.count}

    @app.get("/_test/app-error")
    async def app_error_route() -> None:
        raise DatabaseError(
            message="Database temporarily unavailable.",
            internal_message="password=secret_internal_detail host=10.0.0.5",
        )

    @app.get("/_test/sa-error")
    async def sa_error_route() -> None:
        raise OperationalError("SELECT 1", {}, Exception("internal pg error"))

    @app.get("/_test/crash")
    async def crash_route() -> None:
        raise RuntimeError("sensitive internal stack message /var/private/key")

    return app


@pytest.mark.unit
async def test_validation_error_returns_standard_envelope(test_settings) -> None:
    app = _build_test_app_with_fault_routes(test_settings)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/_test/validate",
            json={"count": "not-an-int"},
            headers={"X-Request-ID": "req-val-1"},
        )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error_code"] == ErrorCode.VALIDATION_ERROR.value
    assert body["request_id"] == "req-val-1"
    assert len(body["details"]) == 1
    assert "body.count" in body["details"][0]["loc"]


@pytest.mark.unit
async def test_app_error_hides_internal_diagnostics(test_settings) -> None:
    app = _build_test_app_with_fault_routes(test_settings)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/_test/app-error")
    assert resp.status_code == 503
    body = resp.json()
    assert body["error_code"] == ErrorCode.DATABASE_ERROR.value
    assert "secret_internal_detail" not in resp.text
    assert "10.0.0.5" not in resp.text


@pytest.mark.unit
async def test_unhandled_and_sqlalchemy_errors_never_leak_stack_traces(test_settings) -> None:
    app = _build_test_app_with_fault_routes(test_settings)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        sa_resp = await client.get("/_test/sa-error")
        crash_resp = await client.get("/_test/crash")

    assert sa_resp.status_code == 503
    assert sa_resp.json()["error_code"] == ErrorCode.DATABASE_ERROR.value
    assert "internal pg error" not in sa_resp.text

    assert crash_resp.status_code == 500
    assert crash_resp.json()["error_code"] == ErrorCode.INTERNAL_ERROR.value
    assert "/var/private/key" not in crash_resp.text
    assert "Traceback" not in crash_resp.text
