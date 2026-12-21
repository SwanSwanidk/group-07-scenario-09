import logging
import os
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


class TelemetryRepository:
    """Read telemetry and trace rows using parameterised PostgreSQL queries."""
    def __init__(self):
        self.url = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/postgres")
        if not os.getenv("DATABASE_URL"):
            logging.warning("DATABASE_URL is missing; using the local Compose default")

    def _connection(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    def health(self):
        """Check database connectivity."""
        with self._connection() as conn:
            conn.execute("SELECT 1")

    def _where(self, filters, time_column):
        # Column names come from a fixed server-side allowlist, never from SQL input.
        clauses, values = [], []
        for key, value in filters.items():
            if value is None:
                continue
            column = time_column if key in ("start", "end") else key
            if column not in {"device_id", "metric", "trace_id", "event_id", "stage", "outcome", "observed_at", "occurred_at"}:
                raise ValueError("Unsupported filter")
            operator = ">=" if key == "start" else "<" if key == "end" else "="
            clauses.append(f"{column} {operator} %s")
            values.append(value)
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), values

    def history(self, filters, limit, offset):
        """Return a stable page and the matching count."""
        where, args = self._where(filters, "observed_at")
        columns = "event_id, device_id, metric, observed_at, received_at, numeric_value, boolean_value, unit"
        with self._connection() as conn:
            # Repeatable read keeps the count and page consistent during inserts.
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            total = conn.execute("SELECT count(*) AS n FROM telemetry_events" + where, args).fetchone()["n"]
            rows = conn.execute("SELECT " + columns + " FROM telemetry_events" + where + " ORDER BY observed_at ASC, event_id ASC LIMIT %s OFFSET %s", [*args, limit, offset]).fetchall()
        return rows, total

    def latest(self, filters):
        """Return the newest reading for each device and metric."""
        where, args = self._where(filters, "observed_at")
        with self._connection() as conn:
            return conn.execute("SELECT DISTINCT ON (device_id, metric) device_id, metric, observed_at, numeric_value, boolean_value, unit FROM telemetry_events" + where + " ORDER BY device_id, metric, observed_at DESC, event_id DESC", args).fetchall()

    def traces(self, filters, limit, offset):
        """Return newest trace stages and the matching count."""
        where, args = self._where(filters, "occurred_at")
        with self._connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            total = conn.execute("SELECT count(*) AS n FROM ingestion_trace_events" + where, args).fetchone()["n"]
            rows = conn.execute("SELECT trace_event_id, trace_id, event_id, stage, outcome, occurred_at, device_id, worker_name, duration_ms, error_type, error_message, details FROM ingestion_trace_events" + where + " ORDER BY occurred_at DESC, trace_event_id DESC LIMIT %s OFFSET %s", [*args, limit, offset]).fetchall()
        return rows, total

    # --- S09 Oil Registration (US-01, Aung) --------------------------------
    S09_PROCESSED_COLUMNS = ("source_event_id, run_id, device_id, record_kind, sensor_field, numeric_value, "
                             "unit, transaction_id, status, alert, observed_at, processed_at")

    def s09_event(self, event_id):
        """Return the raw row and the typed row for one source event ID."""
        with self._connection() as conn:
            raw = conn.execute("SELECT event_id, run_id, device_id, source, topic, payload, received_at, "
                               "duplicate_count, last_duplicate_at "
                               "FROM s09_raw_events WHERE event_id = %s", (event_id,)).fetchone()
            processed = conn.execute("SELECT " + self.S09_PROCESSED_COLUMNS + " FROM s09_processed_events "
                                     "WHERE source_event_id = %s", (event_id,)).fetchone()
            # US-06: where the event failed, if it was rejected.
            rejections = conn.execute("SELECT stage, reason, rejected_at FROM s09_rejections WHERE event_id = %s"
                                      " ORDER BY rejected_at DESC LIMIT 10", (event_id,)).fetchall()
        return raw, processed, rejections

    def s09_latest(self, run_id):
        """Newest processed reading for each TANK-01 field in this run."""
        with self._connection() as conn:
            return conn.execute("SELECT DISTINCT ON (sensor_field) " + self.S09_PROCESSED_COLUMNS +
                                " FROM s09_processed_events WHERE run_id = %s AND record_kind = 'reading'"
                                " ORDER BY sensor_field, processed_at DESC", (run_id,)).fetchall()

    # --- S09 transactions and balance (US-03, Aung) ------------------------
    def s09_transactions(self, run_id, limit=100):
        """Receipts, dispatches, balances and discrepancy checks, newest first."""
        with self._connection() as conn:
            return conn.execute("SELECT " + self.S09_PROCESSED_COLUMNS + " FROM s09_processed_events"
                                " WHERE run_id = %s AND record_kind NOT IN ('reading', 'interlock')"
                                " ORDER BY processed_at DESC LIMIT %s", (run_id, limit)).fetchall()

    def s09_balance(self, run_id):
        with self._connection() as conn:
            return conn.execute("SELECT opening_l, receipts_l, dispatches_l, balance_l, status FROM s09_balance(%s)",
                                (run_id,)).fetchone()

    def s09_record(self, payload):
        """Operator-entered movement: raw row and SQL row in one transaction."""
        with self._connection() as conn:
            conn.execute("INSERT INTO s09_raw_events (event_id, run_id, device_id, source, topic, payload)"
                         " VALUES (%s, %s, %s, 'api', NULL, %s)",
                         (payload["event_id"], payload["run_id"], payload["device_id"], Jsonb(payload)))
            return conn.execute("SELECT s09_process(%s) AS status", (payload["event_id"],)).fetchone()["status"]

    # --- S09 discrepancy alerts (US-04, Aung) ------------------------------
    def s09_discrepancies(self, run_id, transaction_id=None):
        """Discrepancy checks for this run, alerts first, newest first."""
        query = ("SELECT " + self.S09_PROCESSED_COLUMNS + " FROM s09_processed_events"
                 " WHERE run_id = %s AND record_kind = 'discrepancy'")
        args = [run_id]
        if transaction_id is not None:
            query += " AND transaction_id = %s"
            args.append(transaction_id)
        with self._connection() as conn:
            return conn.execute(query + " ORDER BY alert DESC, processed_at DESC LIMIT 100", args).fetchall()

    # --- S09 command audit (US-05, Aung) -----------------------------------
    def s09_audit_command(self, record):
        with self._connection() as conn:
            conn.execute("INSERT INTO s09_command_audit (command_id, run_id, device_id, actuator_id, command,"
                         " requested_state, role, accepted_at) VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s)",
                         (record["command_id"], record["run_id"], record["device_id"], record["actuator_id"],
                          record["command"], record["requested_state"], record["role"], record["accepted_at"]))

    def s09_audit_outcome(self, command_id, outcome, reported_state=None, report_id=None):
        with self._connection() as conn:
            conn.execute("UPDATE s09_command_audit SET outcome = %s, reported_state = %s, report_event_id = %s::uuid,"
                         " reported_at = CASE WHEN %s::text = 'observed' THEN now() END"
                         " WHERE command_id = %s::uuid AND outcome = 'accepted'",
                         (outcome, reported_state, report_id, outcome, command_id))

    def s09_command(self, command_id):
        with self._connection() as conn:
            return conn.execute("SELECT command_id, run_id, device_id, actuator_id, command, requested_state, role,"
                                " accepted_at, outcome, reported_state, report_event_id, reported_at"
                                " FROM s09_command_audit WHERE command_id = %s::uuid", (command_id,)).fetchone()

    def s09_reading_after(self, run_id, field, after):
        """Newest processed reading of one field received after the report."""
        with self._connection() as conn:
            return conn.execute("SELECT " + self.S09_PROCESSED_COLUMNS + " FROM s09_processed_events"
                                " WHERE run_id = %s AND record_kind = 'reading' AND sensor_field = %s"
                                " AND processed_at > %s ORDER BY processed_at DESC LIMIT 1",
                                (run_id, field, after)).fetchone()
