from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class IngestionTraceEvent:
    """One append-only stage in an ingestion trace."""
    trace_event_id: int
    trace_id: UUID
    event_id: UUID | None
    stage: str
    outcome: str
    occurred_at: datetime
    device_id: str | None
    worker_name: str | None
    duration_ms: int | None
    error_type: str | None
    error_message: str | None
    details: dict[str, Any]
