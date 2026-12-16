from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class TelemetryEvent:
    """A transformed sensor reading, independent of its ingestion trace."""

    event_id: UUID
    device_id: str
    metric: str
    observed_at: datetime
    numeric_value: Decimal | None
    boolean_value: bool | None
    unit: str | None
    raw_event: dict[str, Any]
    received_at: datetime | None = None
