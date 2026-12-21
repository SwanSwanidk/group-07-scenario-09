import json
import logging
from threading import current_thread
from time import monotonic


class Worker:
    """Transform queued telemetry and record its committed database outcome."""

    def __init__(self, queue, store, transformer):
        self.queue, self.store, self.transformer = queue, store, transformer

    def process(self, raw, trace):
        """Process exactly one queued message and record every terminal outcome."""
        name = current_thread().name
        with trace.lock:
            wait = max(0, int((monotonic() - trace.enqueued_at) * 1000))
            trace.record(self.store, "transform_started", "started", worker_name=name, duration_ms=wait)
        try:
            event = self.transformer.transform(raw)
        except Exception as exc:
            trace.record(self.store, "transform_failed", "failed", worker_name=name, error=exc)
            return
        trace.record(self.store, "transform_succeeded", "succeeded", worker_name=name)
        trace.record(self.store, "database_write_started", "started", worker_name=name)
        started = monotonic()
        try:
            inserted = self.store.insert(event)
        except Exception as exc:
            # Avoid persisting database exception text, which may contain credentials.
            error = RuntimeError(f"Database write failed ({type(exc).__name__})")
            trace.record(self.store, "database_write_failed", "failed", worker_name=name,
                         duration_ms=max(0, int((monotonic() - started) * 1000)), error=error)
            return
        trace.record(self.store, "database_inserted" if inserted else "database_duplicate",
                     "succeeded" if inserted else "duplicate", worker_name=name,
                     duration_ms=max(0, int((monotonic() - started) * 1000)))

    def process_s09(self, raw, topic):
        """US-01 (Zay): commit the raw row first, then the typed SQL row.

        Two separate transactions: if processing fails, the accepted raw row
        stays and the event is visibly missing from SQL (see F-02).
        """
        event_id = raw["event_id"]
        try:
            inserted = self.store.s09_accept_raw(raw, topic)
        except Exception as exc:
            logging.error(json.dumps({"s09": "raw_write_failed", "event_id": event_id,
                                      "error_type": type(exc).__name__}))
            return
        if not inserted:
            # F-01: duplicate recorded (duplicate_count) without a duplicate effect.
            logging.warning(json.dumps({"s09": "duplicate", "event_id": event_id,
                                        "result": "duplicate_count incremented; no second SQL row"}))
            return
        try:
            status = self.store.s09_process(event_id)
        except Exception as exc:
            # Only the exception type is logged: database text can hold secrets.
            # F-02: no automatic retry. The event stays missed in SQL unless the
            # documented replay (python main.py replay <event_id>) is run.
            logging.error(json.dumps({"s09": "sql_write_failed", "event_id": event_id,
                                      "error_type": type(exc).__name__,
                                      "result": "raw kept; SQL row missing; missed unless explicitly replayed"}))
            return
        logging.info(json.dumps({"s09": "processed", "event_id": event_id, "status": status}))

    def run(self):
        """Consume each queue entry once, continuing after unexpected errors."""
        while True:
            item = self.queue.get()
            try:
                if item[0] == "s09":
                    self.process_s09(item[1], item[2])
                else:
                    self.process(*item)
            except Exception:
                logging.exception("Unexpected worker error")
            finally:
                self.queue.task_done()
