import json
import logging

from psycopg.types.json import Jsonb


class Database:
    """Persist telemetry and append-only trace records using a shared pool."""

    def __init__(self, pool):
        self.pool = pool
        self.logger = logging.getLogger("ingestion")

    def record_stage(self, row):
        """Log every stage and attempt to persist it without hiding outages."""
        level = logging.WARNING if row["outcome"] in ("rejected", "duplicate") else logging.ERROR if row["outcome"] == "failed" else logging.INFO
        self.logger.log(level, json.dumps({k: str(v) if v is not None else None for k, v in row.items() if k not in ("details",)}))
        try:
            with self.pool.connection() as conn:
                conn.execute("""INSERT INTO ingestion_trace_events
                    (trace_id,event_id,stage,outcome,occurred_at,device_id,worker_name,duration_ms,error_type,error_message,details)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (row["trace_id"], row["event_id"], row["stage"], row["outcome"], row["occurred_at"], row["device_id"], row["worker_name"], row["duration_ms"], row["error_type"], row["error_message"], Jsonb(row["details"])))
        except Exception as exc:
            self.logger.error("Trace persistence unavailable at stage %s (%s)", row["stage"], type(exc).__name__)

    def insert(self, event):
        """Commit one reading and return false for an existing event ID."""
        columns = "event_id,device_id,metric,observed_at,numeric_value,boolean_value,unit,raw_event"
        values = [event.event_id, event.device_id, event.metric, event.observed_at, event.numeric_value, event.boolean_value, event.unit, Jsonb(event.raw_event)]
        if event.received_at is not None:
            columns += ",received_at"
            values.append(event.received_at)
        placeholders = ",".join(["%s"] * len(values))
        # The connection context commits before this method reports success.
        with self.pool.connection() as conn:
            result = conn.execute(f"INSERT INTO telemetry_events ({columns}) VALUES ({placeholders}) ON CONFLICT (event_id) DO NOTHING", values)
            inserted = result.rowcount == 1
        return inserted

    # --- S09 Oil Registration (US-01, Zay) ---------------------------------
    def s09_accept_raw(self, raw, topic):
        """Commit one accepted raw envelope; return False if the ID exists.

        F-01: a repeated event_id only increments duplicate_count. The first
        payload is kept, and no second SQL row is processed.
        """
        with self.pool.connection() as conn:
            row = conn.execute("""INSERT INTO s09_raw_events (event_id, run_id, device_id, source, topic, payload)
                VALUES (%s, %s, %s, 'mqtt', %s, %s)
                ON CONFLICT (event_id) DO UPDATE
                    SET duplicate_count = s09_raw_events.duplicate_count + 1,
                        last_duplicate_at = clock_timestamp()
                RETURNING (xmax = 0) AS inserted""",
                (raw["event_id"], raw["run_id"], raw["device_id"], topic, Jsonb(raw))).fetchone()
        return bool(row[0])

    def s09_process(self, event_id):
        """Ask PostgreSQL (Thein's s09_process) to write the typed row."""
        with self.pool.connection() as conn:
            return conn.execute("SELECT s09_process(%s)", (event_id,)).fetchone()[0]

    def s09_record_rejection(self, event_id, run_id, device_id, reason):
        """US-06: keep the rejection reason, never the rejected payload."""
        with self.pool.connection() as conn:
            conn.execute("INSERT INTO s09_rejections (event_id, run_id, device_id, stage, reason)"
                         " VALUES (%s, %s, %s, 'ingestion_validation', %s)", (event_id, run_id, device_id, reason))
