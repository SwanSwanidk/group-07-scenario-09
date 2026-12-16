from __future__ import annotations
import json
import os
import time
from urllib.request import urlopen
import paho.mqtt.client as mqtt
from datetime import datetime, timezone
from uuid import uuid4
from configurations.constants import TOPIC_ROOT, S09_RUN_ID
from configurations.device_registry import S09_FIELDS
from mqtt_connection import MqttConnection
from devices.device import Device

class Sensor(Device):
    """Common MQTT connection and message format for simulated sensors."""

    # Each subclass supplies its metric name and publishing interval.
    metric: str
    interval_seconds: int

    def __init__(self, id: str, client_id: str | None = None) -> None:
        super().__init__(id)
        host = os.environ.get("MQTT_HOST", "localhost")
        port = int(os.environ.get("MQTT_PORT", "1883"))
        # A separate client_id lets the S09 injector publish as TANK-01 without
        # disconnecting the running TANK-01 sensor (same ID = broker kicks one).
        self.connection = MqttConnection(client_id or id, host=host, port=port)
        self.mqtt_client = self.connection.client

    @property
    def topic(self) -> str:
        # @property lets callers write sensor.topic as if it were an attribute.
        return f"{TOPIC_ROOT}/{self.id}/{self.metric}"

    def start(self) -> None:
        self.connection.start()

    def stop(self) -> None:
        self.connection.stop()

    def get_data(self) -> float | int | bool:
        base = os.environ.get("ENVIRONMENT_URL", "http://localhost:8081").rstrip("/")
        with urlopen(f"{base}/devices/{self.id}/telemetry", timeout=3) as response:
            return json.load(response)["value"]

    def get_message(self) -> dict:
        # Unix timestamps count seconds since 1 January 1970 (UTC).
        return {"sensor_id": self.id, "value": self.get_data(), "timestamp": int(time.time())}

    def publish_reading(self) -> dict | None:
        # A disconnected sensor has no reading to publish this time.
        if not self.connection.connected.is_set():
            return None
        message = self.get_message()
        # qos=1 asks MQTT for at-least-once delivery; duplicates are possible.
        # rc only tells us whether the client accepted the publish request.
        result = self.mqtt_client.publish(self.topic, json.dumps(message), qos=1)
        return message if result.rc == mqtt.MQTT_ERR_SUCCESS else None


class TankSensor(Sensor):
    """S09 TANK-01: one Environment reading becomes four telemetry events.

    Each event has its own event_id, so raw rows, SQL rows and the phone view
    can all be matched on that one ID.
    """

    metric = "tank"
    interval_seconds = 10

    def build_events(self) -> list[dict]:
        values = self.get_data()  # {"tank_level": ..., "oil_temperature": ..., ...}
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return [{"event_id": str(uuid4()), "run_id": S09_RUN_ID, "device_id": self.id,
                 "timestamp": timestamp, "sensor_field": field, "value": values[field], "unit": unit}
                for field, unit in S09_FIELDS.items()]

    def publish_payload(self, payload: dict | str) -> bool:
        """Publish one S09 envelope (or raw text, for injection tests) at QoS 1."""
        body = payload if isinstance(payload, str) else json.dumps(payload)
        result = self.mqtt_client.publish(self.topic, body, qos=1)
        return result.rc == mqtt.MQTT_ERR_SUCCESS

    def publish_reading(self) -> list[dict] | None:
        if not self.connection.connected.is_set():
            return None
        events = self.build_events()
        for event in events:
            if not self.publish_payload(event):
                return None
        return events
