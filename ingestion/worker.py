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

    def run(self):
        """Consume each queue entry once, continuing after unexpected errors."""
        while True:
            raw, trace = self.queue.get()
            try:
                self.process(raw, trace)
            except Exception:
                logging.exception("Unexpected worker error")
            finally:
                self.queue.task_done()
