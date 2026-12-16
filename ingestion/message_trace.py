from datetime import datetime, timezone
from threading import Lock
from time import monotonic
from uuid import uuid4


class MessageTrace:
    """Carry the identity and ordered stages of one received MQTT packet."""

    def __init__(self, event_id, trace_id, device_id, raw_event):
        self.event_id = event_id
        self.trace_id = trace_id or uuid4()
        self.device_id = device_id
        self.raw_event = raw_event
        self.received_at = datetime.now(timezone.utc)
        self.enqueued_at = None
        self.stages = []
        self.lock = Lock()

    def record(self, store, stage, outcome, *, worker_name=None, duration_ms=None, error=None):
        """Append and log a stage, attempting durable storage independently."""
        occurred_at = datetime.now(timezone.utc)
        row = dict(trace_id=self.trace_id, event_id=self.event_id, stage=stage,
                   outcome=outcome, occurred_at=occurred_at, device_id=self.device_id,
                   worker_name=worker_name, duration_ms=duration_ms,
                   error_type=type(error).__name__ if error else None,
                   error_message=str(error) if error else None, details={})
        self.stages.append(row)
        store.record_stage(row)

    def mark_enqueued(self):
        """Start measuring queue wait using a monotonic clock."""
        self.enqueued_at = monotonic()
