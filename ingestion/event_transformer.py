import math
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from telemetry_event import TelemetryEvent


class EventTransformer:
    """Validate Gateway envelopes and convert them into telemetry entities."""

    def validate(self, raw):
        """Reject malformed identities, timestamps, metrics, and value types."""
        if not isinstance(raw, dict) or raw.get("type") != "telemetry":
            raise ValueError("Expected a telemetry envelope")
        try:
            if not isinstance(raw["event_id"], str):
                raise ValueError("event_id must be a UUID string")
            UUID(raw["event_id"])
            if "trace_id" in raw:
                UUID(str(raw["trace_id"]))
            device, metric, value, timestamp = (raw[k] for k in ("device_id", "metric", "value", "timestamp"))
            if not isinstance(device, str) or not device.strip():
                raise ValueError("device_id must be a non-empty string")
            if type(timestamp) is not int or timestamp < 0:
                raise ValueError("timestamp must be a non-negative Unix timestamp")
            datetime.fromtimestamp(timestamp, timezone.utc)
            if metric in ("temperature", "pm25"):
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError("numeric metric requires a finite number")
            elif metric in ("smoke", "leak"):
                if type(value) is not bool:
                    raise ValueError("Boolean metric requires a Boolean value")
            else:
                raise ValueError("Unknown metric")
            if raw.get("unit") is not None and not isinstance(raw["unit"], str):
                raise ValueError("unit must be a string or null")
        except (KeyError, TypeError, OverflowError, OSError) as exc:
            raise ValueError("Invalid telemetry envelope") from exc

    def transform(self, raw):
        """Convert a validated envelope without changing its original data."""
        metric, value = raw["metric"], raw["value"]
        return TelemetryEvent(event_id=UUID(raw["event_id"]), device_id=raw["device_id"],
                              metric=metric, observed_at=datetime.fromtimestamp(raw["timestamp"], timezone.utc),
                              numeric_value=Decimal(str(value)) if metric in ("temperature", "pm25") else None,
                              boolean_value=value if metric in ("smoke", "leak") else None,
                              unit=raw.get("unit"), raw_event=raw)
