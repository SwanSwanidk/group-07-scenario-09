"""PostgreSQL registration adapter; never stores volatile activation state."""
from contextlib import contextmanager
import os
from pathlib import Path
import psycopg
from psycopg.rows import dict_row


class RegistrationRepository:
    def __init__(self, url=None):
        self.url = url or os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/postgres")

    def _connection(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    def ensure_schema(self):
        # Source checkout and packaged backend both carry the same SQL file.
        roots = (Path(__file__).resolve().parents[2], Path(__file__).resolve().parents[3])
        sql_path = next(root / "database/registration.sql" for root in roots
                        if (root / "database/registration.sql").is_file())
        with self._connection() as connection:
            connection.execute(sql_path.read_text(encoding="utf-8"))

    def register(self, device_id):
        with self._connection() as connection:
            inserted = connection.execute(
                "INSERT INTO device_registrations (device_id) VALUES (%s) ON CONFLICT DO NOTHING RETURNING device_id",
                (device_id,)).fetchone() is not None
            row = connection.execute(
                "SELECT device_id, registered_at FROM device_registrations WHERE device_id = %s",
                (device_id,)).fetchone()
        return row, inserted

    @contextmanager
    def locked_rows(self):
        with self._connection() as connection:
            # SHARE blocks concurrent INSERTs until acknowledgement/state projection
            # finishes. Reads use READ COMMITTED after acquiring this lock.
            connection.execute("LOCK TABLE device_registrations IN SHARE MODE")
            rows = connection.execute("SELECT device_id, registered_at FROM device_registrations ORDER BY device_id").fetchall()
            yield rows
