"""Background job contracts and queue namespaces for future async workers.

Queue concerns are intentionally separated from Redis cache keys.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel, Field

from app.common.ids import generate_uuid


class QueueNamespace(StrEnum):
    """Logical queues reserved for future asynchronous processing."""

    INGESTION = "ingestion"
    RESUME_PARSING = "resume_parsing"
    EMBEDDINGS = "embeddings"
    INTERVIEW_POSTPROCESS = "interview_postprocess"
    REPORTING = "reporting"


class TaskEnvelope(BaseModel):
    """Versioned task message contract for future queue workers."""

    task_id: UUID = Field(default_factory=generate_uuid)
    task_name: str = Field(min_length=1, max_length=128)
    queue: QueueNamespace
    organization_id: UUID | None = None
    correlation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    enqueued_at: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))
    schema_version: int = Field(default=1, ge=1)


@runtime_checkable
class BackgroundTaskDispatcher(Protocol):
    """Extension point for dispatching background tasks onto a queue backend."""

    async def dispatch(self, envelope: TaskEnvelope) -> str:
        """Enqueue a task envelope and return the task identifier."""
        ...
