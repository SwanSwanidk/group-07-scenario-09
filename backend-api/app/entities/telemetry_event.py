from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class TelemetryEvent:
    """A stored sensor reading; the original envelope remains in storage."""
    event_id: UUID
    device_id: str
    metric: str
    observed_at: datetime
    numeric_value: Decimal | None
    boolean_value: bool | None
    unit: str | None
    raw_event: dict[str, Any]
    received_at: datetime | None = None
