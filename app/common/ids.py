"""Identifier generation helpers."""

from __future__ import annotations

from uuid import UUID, uuid4


def generate_uuid() -> UUID:
    """Return a new UUID4 identifier."""
    return uuid4()


def generate_request_id() -> str:
    """Return a compact, URL-safe request identifier."""
    return uuid4().hex


def generate_correlation_id() -> str:
    """Return a compact correlation identifier for distributed request tracing."""
    return uuid4().hex
