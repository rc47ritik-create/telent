"""Consistent exception handlers converting internal failures to safe JSON responses."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import ORJSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppError, ErrorCode
from app.core.logging import correlation_id_ctx, request_id_ctx
from app.schemas.common import ErrorDetail, ErrorResponse

logger = logging.getLogger("app.errors")


def _extract_trace_ids(request: Request) -> tuple[str | None, str | None]:
    req_id = getattr(request.state, "request_id", None) or request_id_ctx.get()
    corr_id = getattr(request.state, "correlation_id", None) or correlation_id_ctx.get()
    return req_id, corr_id


def _build_error_response(
    *,
    request: Request,
    status_code: int,
    error_code: ErrorCode,
    message: str,
    details: list[ErrorDetail] | None = None,
) -> ORJSONResponse:
    req_id, corr_id = _extract_trace_ids(request)
    payload = ErrorResponse(
        error_code=error_code,
        message=message,
        request_id=req_id,
        correlation_id=corr_id,
        details=details,
    )
    return ORJSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json", exclude_none=True),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers on the FastAPI instance."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> ORJSONResponse:
        log_fn = logger.error if exc.status_code >= 500 else logger.warning
        log_fn(
            "application.error",
            extra={
                "error_code": exc.error_code.value,
                "status_code": exc.status_code,
                "internal_message": exc.internal_message,
            },
            exc_info=exc.status_code >= 500,
        )
        details = (
            [
                ErrorDetail(
                    loc=item.get("loc"),
                    message=str(item.get("message", "")),
                    type=item.get("type"),
                )
                for item in exc.details
            ]
            if exc.details
            else None
        )
        resp = _build_error_response(
            request=request,
            status_code=exc.status_code,
            error_code=exc.error_code,
            message=exc.message,
            details=details,
        )
        if exc.headers:
            for header_key, header_val in exc.headers.items():
                resp.headers[header_key] = header_val
        return resp

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> ORJSONResponse:
        details: list[ErrorDetail] = []
        for err in exc.errors():
            loc_parts = [str(part) for part in err.get("loc", ())]
            details.append(
                ErrorDetail(
                    loc=".".join(loc_parts) if loc_parts else None,
                    message=str(err.get("msg", "Invalid input.")),
                    type=str(err.get("type", "validation_error")),
                )
            )
        logger.warning(
            "request.validation_failed",
            extra={"error_count": len(details), "http_path": request.url.path},
        )
        return _build_error_response(
            request=request,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            error_code=ErrorCode.VALIDATION_ERROR,
            message="Request validation failed.",
            details=details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> ORJSONResponse:
        error_code = (
            ErrorCode.NOT_FOUND
            if exc.status_code == status.HTTP_404_NOT_FOUND
            else ErrorCode.HTTP_ERROR
        )
        safe_message = (
            str(exc.detail)
            if isinstance(exc.detail, str) and exc.status_code < 500
            else "HTTP request failed."
        )
        logger.warning(
            "http.exception",
            extra={"status_code": exc.status_code, "http_path": request.url.path},
        )
        return _build_error_response(
            request=request,
            status_code=exc.status_code,
            error_code=error_code,
            message=safe_message,
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_sqlalchemy_error(request: Request, exc: SQLAlchemyError) -> ORJSONResponse:
        logger.exception(
            "database.unhandled_error",
            extra={"error_type": type(exc).__name__, "http_path": request.url.path},
        )
        return _build_error_response(
            request=request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code=ErrorCode.DATABASE_ERROR,
            message="A database operation failed.",
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(request: Request, exc: Exception) -> ORJSONResponse:
        logger.exception(
            "server.unhandled_exception",
            extra={"error_type": type(exc).__name__, "http_path": request.url.path},
        )
        # Never leak stack traces, file paths, or raw exception messages to clients.
        _: Any = exc
        return _build_error_response(
            request=request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error_code=ErrorCode.INTERNAL_ERROR,
            message="An unexpected internal error occurred.",
        )
