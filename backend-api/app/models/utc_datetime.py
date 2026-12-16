from datetime import datetime, timedelta, timezone


class UtcDateTime:
    """Validate optional ISO 8601 timestamps with an explicit UTC offset."""
    @staticmethod
    def parse(value: datetime | None) -> datetime | None:
        if value is not None and (value.utcoffset() is None or value.utcoffset() != timedelta(0)):
            raise ValueError("timestamps must include a UTC offset")
        return value.astimezone(timezone.utc) if value is not None else None
