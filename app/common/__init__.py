"""Shared cross-cutting helpers, ID generators, pagination contracts, and protocols."""

from app.common.ids import generate_correlation_id, generate_request_id, generate_uuid
from app.common.pagination import PageMeta, PaginationParams
from app.common.protocols import HealthCheckable, LifecycleManaged

__all__ = [
    "HealthCheckable",
    "LifecycleManaged",
    "PageMeta",
    "PaginationParams",
    "generate_correlation_id",
    "generate_request_id",
    "generate_uuid",
]
