import json
import logging
import os
from queue import Full
from uuid import UUID

import paho.mqtt.client as mqtt

from message_trace import MessageTrace


class Subscriber:
    """Receive Gateway messages and enqueue valid telemetry with its trace."""

    def __init__(self, host, port, queue, store, transformer, index, subscribers):
        self.host, self.port, self.queue = host, port, queue
        self.store, self.transformer = store, transformer
        run_id = os.getenv("PUBLIC_MQTT_RUN_ID")
        namespace = f"iot-class/{run_id}/gw" if run_id else "my-house/gw"
        # S09: one run-scoped namespace, client ID s09-{run_id}-ingestion-{n}.
        self.s09_run_id = os.getenv("S09_RUN_ID") or run_id or "local"
        self.s09_prefix = f"128-354/s09/{self.s09_run_id}/telemetry/"
        client_id = f"s09-{self.s09_run_id}-ingestion-{index}"
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.topic = f"$share/ingestion/{namespace}/out" if subscribers > 1 else f"{namespace}/out"
        share = "$share/ingestion/" if subscribers > 1 else ""
        self.s09_topic = f"{share}{self.s09_prefix}+"

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            logging.error("MQTT connection failed: %s", reason_code)
            return
        client.subscribe(self.topic, qos=1)
        client.subscribe(self.s09_topic, qos=1)
        logging.info("Subscribed to %s and %s", self.topic, self.s09_topic)

    def on_s09_message(self, message):
        """Validate one S09 envelope; only accepted ones reach the raw store."""
        device = message.topic[len(self.s09_prefix):]
        try:
            # parse_constant rejects NaN/Infinity, which strict JSON forbids.
            raw = json.loads(message.payload, parse_constant=_reject_constant)
        except (UnicodeDecodeError, ValueError):
            raw = None
        try:
            if raw is None:
                raise ValueError("payload is not valid UTF-8 JSON")
            kind = self.transformer.validate_s09(raw, device, self.s09_run_id)
        except ValueError as exc:
            self.reject_s09(raw, device, exc)
            return
        logging.info(json.dumps({"s09": "validated", "event_id": raw["event_id"], "kind": kind}))
        try:
            self.queue.put_nowait(("s09", raw, message.topic))
        except Full:
            logging.error(json.dumps({"s09": "queue_full", "event_id": raw["event_id"]}))

    def reject_s09(self, raw, device, exc):
        """Log and record the reason; a rejected event gets no raw row and no SQL row."""
        event_id = raw.get("event_id") if isinstance(raw, dict) and isinstance(raw.get("event_id"), str) else None
        logging.warning(json.dumps({"s09": "rejected", "event_id": event_id, "device_id": device, "reason": str(exc)}))
        # US-06: the rejection log table says where and why; it is not a raw row.
        try:
            self.store.s09_record_rejection(event_id[:100] if event_id else None, self.s09_run_id,
                                            device[:40], str(exc)[:200])
        except Exception as error:
            logging.error(json.dumps({"s09": "rejection_log_failed", "error_type": type(error).__name__}))

    def on_message(self, client, userdata, message):
        if message.topic.startswith(self.s09_prefix):
            self.on_s09_message(message)
            return
        # Recognised Gateway control events are deliberately outside telemetry.
        try:
            raw = json.loads(message.payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raw = None
        if isinstance(raw, dict) and raw.get("type") in ("status", "status_snapshot", "command_sent", "error"):
            return
        event_id, trace_id = None, None
        if isinstance(raw, dict):
            try:
                event_id = UUID(str(raw.get("event_id")))
            except (ValueError, TypeError):
                pass
            try:
                trace_id = UUID(str(raw.get("trace_id")))
            except (ValueError, TypeError):
                pass
        device_id = raw.get("device_id") if isinstance(raw, dict) and isinstance(raw.get("device_id"), str) else None
        trace = MessageTrace(event_id, trace_id, device_id, raw)
        trace.record(self.store, "mqtt_received", "succeeded")
        try:
            self.transformer.validate(raw)
        except (ValueError, TypeError) as exc:
            trace.record(self.store, "message_rejected", "rejected", error=exc)
            return
        trace.record(self.store, "message_validated", "succeeded")
        try:
            # The lock prevents a worker from recording a stage before enqueue.
            with trace.lock:
                trace.mark_enqueued()
                self.queue.put_nowait((raw, trace))
                trace.record(self.store, "queue_enqueued", "succeeded")
        except Full as exc:
            trace.record(self.store, "queue_enqueue_failed", "failed", error=exc)

    def run(self):
        """Run the subscriber network loop, reconnecting after broker outages."""
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_forever(retry_first_connection=True)


def _reject_constant(name):
    raise ValueError(f"{name} is not valid JSON")
