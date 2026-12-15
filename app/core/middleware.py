"""ASGI middleware for request/correlation IDs, timing, size limits, and security headers."""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi.responses import ORJSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.common.ids import generate_request_id
from app.core.exceptions import ErrorCode
from app.core.logging import correlation_id_ctx, request_id_ctx
from app.core.security import sanitize_header_identifier
from app.schemas.common import ErrorResponse

logger = logging.getLogger("app.http")

REQUEST_ID_HEADER = "X-Request-ID"
CORRELATION_ID_HEADER = "X-Correlation-ID"


class _BodyTooLargeError(Exception):
    """Internal sentinel raised when streamed request body exceeds limit."""


class RequestSizeLimitMiddleware:
    """Enforces maximum HTTP request body bytes on Content-Length and streamed chunks."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_body_bytes: int,
        path_max_body_bytes: dict[str, int] | None = None,
    ) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.path_max_body_bytes = path_max_body_bytes or {}

    def _effective_limit(self, scope: Scope) -> int:
        path = str(scope.get("path", ""))
        for prefix, limit in self.path_max_body_bytes.items():
            if path == prefix or path.startswith(f"{prefix}/"):
                return limit
        return self.max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        effective_limit = self._effective_limit(scope)
        headers = Headers(scope=scope)
        content_length_raw = headers.get("content-length")
        if content_length_raw is not None:
            try:
                if int(content_length_raw) > effective_limit:
                    await self._send_too_large(scope, send, effective_limit=effective_limit)
                    return
            except ValueError:
                pass

        received_bytes = 0
        response_started = False

        async def guarded_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                received_bytes += len(chunk)
                if received_bytes > effective_limit:
                    raise _BodyTooLargeError()
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, guarded_receive, tracked_send)
        except _BodyTooLargeError:
            if not response_started:
                await self._send_too_large(scope, send, effective_limit=effective_limit)

    async def _send_too_large(
        self, scope: Scope, send: Send, *, effective_limit: int | None = None
    ) -> None:
        limit = effective_limit if effective_limit is not None else self.max_body_bytes
        state = scope.get("state", {})
        req_id = state.get("request_id") or request_id_ctx.get()
        corr_id = state.get("correlation_id") or correlation_id_ctx.get()
        payload = ErrorResponse(
            error_code=ErrorCode.PAYLOAD_TOO_LARGE,
            message=f"Request body exceeds maximum allowed size of {limit} bytes.",
            request_id=req_id,
            correlation_id=corr_id,
        )
        response = ORJSONResponse(
            status_code=413,
            content=payload.model_dump(mode="json", exclude_none=True),
        )
        await response(scope, _empty_receive, send)


async def _empty_receive() -> Message:
    return {"type": "http.request", "body": b"", "more_body": False}


class RequestContextMiddleware:
    """Pure ASGI middleware propagating trace IDs, timing, and defensive headers."""

    def __init__(self, app: ASGIApp, *, api_prefix: str = "/api/v1") -> None:
        self.app = app
        self.api_prefix = api_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request_id = (
            sanitize_header_identifier(headers.get(REQUEST_ID_HEADER)) or generate_request_id()
        )
        correlation_id = (
            sanitize_header_identifier(headers.get(CORRELATION_ID_HEADER)) or request_id
        )

        state: dict[str, Any] = scope.setdefault("state", {})
        state["request_id"] = request_id
        state["correlation_id"] = correlation_id

        req_token = request_id_ctx.set(request_id)
        corr_token = correlation_id_ctx.set(correlation_id)

        start_time = time.perf_counter()
        status_code = 500
        path = str(scope.get("path", "/"))
        method = str(scope.get("method", "UNKNOWN"))

        async def send_with_headers(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
                mutable_headers = MutableHeaders(scope=message)
                mutable_headers[REQUEST_ID_HEADER] = request_id
                mutable_headers[CORRELATION_ID_HEADER] = correlation_id
                mutable_headers["X-Process-Time-Ms"] = f"{duration_ms:.2f}"
                mutable_headers.setdefault("X-Content-Type-Options", "nosniff")
                mutable_headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                mutable_headers.setdefault(
                    "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
                )
                mutable_headers.setdefault("X-XSS-Protection", "0")
                if path.startswith(self.api_prefix):
                    mutable_headers.setdefault("Cache-Control", "no-store")
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
            log_level = logging.DEBUG if path.endswith("/health/live") else logging.INFO
            logger.log(
                log_level,
                "http.request.completed",
                extra={
                    "http_method": method,
                    "http_path": path,
                    "http_status": status_code,
                    "duration_ms": duration_ms,
                },
            )
            request_id_ctx.reset(req_token)
            correlation_id_ctx.reset(corr_token)
