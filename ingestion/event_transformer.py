import math
import re
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from telemetry_event import TelemetryEvent

# S09 contract shared with the Gateway (Sai) and PostgreSQL (Thein).
S09_TANK_ID = "TANK-01"
S09_FIELDS = {"tank_level": "L", "oil_temperature": "deg C", "flow_rate": "L/min", "pressure": "kPa"}
# F-03 (Thein): physically possible ranges for the synthetic 1000 L tank.
# The same limits are CHECK constraints in database/init.sql.
S09_RANGES = {"tank_level": (0, 1000), "oil_temperature": (-20, 120), "flow_rate": (0, 200), "pressure": (0, 1000)}
S09_EVENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}")
# Synthetic transaction IDs only (US-03), e.g. TX-RECEIPT-01.
S09_TRANSACTION_ID = re.compile(r"TX-[A-Z0-9-]{1,40}")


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

    # --- S09 Oil Registration (US-01, Zay) ---------------------------------
    def validate_s09(self, raw, topic_device, run_id):
        """Check one S09 envelope before any row is written; return its kind.

        A ValueError message is the rejection reason. It never echoes payload
        values, so it is safe to log.
        """
        if not isinstance(raw, dict):
            raise ValueError("S09 payload must be a JSON object")
        event_id = raw.get("event_id")
        if type(event_id) is not str or not S09_EVENT_ID.fullmatch(event_id):
            raise ValueError("event_id is missing or invalid")
        if raw.get("run_id") != run_id:
            raise ValueError("run_id is outside this run's namespace")
        if raw.get("device_id") != S09_TANK_ID or topic_device != S09_TANK_ID:
            raise ValueError("device_id must be TANK-01 and match the topic")
        self.s09_timestamp(raw.get("timestamp"))
        if "sensor_field" in raw:
            self._s09_reading(raw)
            return "reading"
        if "pressure_kpa" in raw or "tank_level_l" in raw:
            # US-02 S09-X09: combined safety interlock check.
            if not 0 <= self.s09_number(raw, "pressure_kpa") <= 1000:
                raise ValueError("pressure_kpa must be between 0 and 1000 kPa")
            if not 0 <= self.s09_number(raw, "tank_level_l") <= 1000:
                raise ValueError("tank_level_l must be between 0 and 1000 L")
            return "interlock"
        if "registered_volume_l" in raw or "metered_volume_l" in raw:
            # US-04 S09-X08: registered vs metered volume for one transaction.
            if type(raw.get("transaction_id")) is not str or not S09_TRANSACTION_ID.fullmatch(raw["transaction_id"]):
                raise ValueError("transaction_id must be a synthetic ID such as TX-01")
            for key in ("registered_volume_l", "metered_volume_l", "threshold_l"):
                if self.s09_number(raw, key) < 0:
                    raise ValueError(f"{key} must not be negative")
            return "discrepancy"
        if "kind" in raw:
            return self._s09_transaction(raw)
        if "opening_l" in raw or "receipt_l" in raw or "dispatch_l" in raw:
            # US-03 S09-X06: opening + receipt - dispatch.
            for key in ("opening_l", "receipt_l", "dispatch_l"):
                if self.s09_number(raw, key) < 0:
                    raise ValueError(f"{key} must not be negative")
            return "balance"
        raise ValueError("Unknown S09 record: expected sensor_field, interlock, transaction or balance fields")

    def _s09_transaction(self, raw):
        """US-03 S09-X05 / S09-X07: one receipt or dispatch movement."""
        if raw["kind"] not in ("receipt", "dispatch"):
            raise ValueError("kind must be receipt or dispatch")
        if type(raw.get("transaction_id")) is not str or not S09_TRANSACTION_ID.fullmatch(raw["transaction_id"]):
            raise ValueError("transaction_id must be a synthetic ID such as TX-RECEIPT-01")
        if self.s09_number(raw, "volume_l") <= 0:
            raise ValueError("volume_l must be greater than 0")
        if raw["kind"] == "dispatch" and type(raw.get("role")) is not str:
            raise ValueError("a dispatch needs the role that authorised it")
        return raw["kind"]

    @staticmethod
    def s09_timestamp(value):
        """Accept ISO 8601 UTC text such as 2026-11-25T12:00:00Z."""
        if type(value) is not str or not (value.endswith("Z") or value.endswith("+00:00")):
            raise ValueError("timestamp must be ISO 8601 UTC text")
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("timestamp must be ISO 8601 UTC text") from None

    @staticmethod
    def s09_number(raw, key):
        """Return a finite JSON number; reject strings, booleans, null and NaN."""
        value = raw.get(key)
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number")
        return value

    def _s09_reading(self, raw):
        field = raw["sensor_field"]
        if field not in S09_FIELDS:
            raise ValueError("sensor_field is not a TANK-01 field")
        value = self.s09_number(raw, "value")
        low, high = S09_RANGES[field]
        if not low <= value <= high:
            raise ValueError(f"{field} must be between {low} and {high} {S09_FIELDS[field]}")
        if raw.get("unit") != S09_FIELDS[field]:
            raise ValueError(f"unit for {field} must be {S09_FIELDS[field]}")

    def transform(self, raw):
        """Convert a validated envelope without changing its original data."""
        metric, value = raw["metric"], raw["value"]
        return TelemetryEvent(event_id=UUID(raw["event_id"]), device_id=raw["device_id"],
                              metric=metric, observed_at=datetime.fromtimestamp(raw["timestamp"], timezone.utc),
                              numeric_value=Decimal(str(value)) if metric in ("temperature", "pm25") else None,
                              boolean_value=value if metric in ("smoke", "leak") else None,
                              unit=raw.get("unit"), raw_event=raw)
