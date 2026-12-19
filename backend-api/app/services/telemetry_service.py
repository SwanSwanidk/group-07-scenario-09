from datetime import datetime, timedelta, timezone
import re
from configurations.constants import S09_RUN_ID
from app.entities.telemetry_repository_port import TelemetryRepositoryPort

S09_EVENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}")


class TelemetryService:
    """Coordinate read-only dashboard and trace use cases."""
    def __init__(self, repository: TelemetryRepositoryPort):
        self.repository = repository

    def health(self):
        """Confirm the data store is reachable."""
        self.repository.health()
        return {"status": "ok", "database": "ok", "checked_at": datetime.now(timezone.utc)}

    def history(self, start, end, device_id, metric, limit, offset):
        """Apply the default time window and return a history page."""
        end = end or datetime.now(timezone.utc)
        start = start or end - timedelta(minutes=5)
        if start >= end:
            raise ValueError("start must be earlier than end")
        rows, total = self.repository.history(dict(start=start, end=end, device_id=device_id, metric=metric), limit, offset)
        return dict(items=rows, total=total, limit=limit, offset=offset)

    def latest(self, device_id, metric):
        """Return current readings without inventing absent sensors."""
        return dict(items=self.repository.latest(dict(device_id=device_id, metric=metric)), checked_at=datetime.now(timezone.utc))

    def traces(self, filters, page, page_size):
        """Return a trace page and its total page count."""
        if filters.get("start") and filters.get("end") and filters["start"] >= filters["end"]:
            raise ValueError("start must be earlier than end")
        rows, total = self.repository.traces(filters, page_size, (page - 1) * page_size)
        return dict(items=rows, page=page, page_size=page_size, total=total, total_pages=(total + page_size - 1) // page_size)

    # --- S09 Oil Registration (US-01, Aung) --------------------------------
    @staticmethod
    def s09_event_id(event_id):
        if type(event_id) is not str or not S09_EVENT_ID.fullmatch(event_id):
            raise ValueError("event_id must be 1-100 letters, digits or . _ : -")
        return event_id

    def s09_event(self, event_id):
        """Raw row and SQL row side by side, so they can be compared by ID."""
        raw, processed = self.repository.s09_event(self.s09_event_id(event_id))
        return dict(event_id=event_id, run_id=S09_RUN_ID, raw=raw, processed=processed,
                    checked_at=datetime.now(timezone.utc))

    def s09_latest(self):
        return dict(run_id=S09_RUN_ID, items=self.repository.s09_latest(S09_RUN_ID),
                    checked_at=datetime.now(timezone.utc))
