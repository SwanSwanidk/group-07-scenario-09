from __future__ import annotations
import json
import os
import time
from urllib.request import urlopen
import paho.mqtt.client as mqtt
from configurations.constants import TOPIC_ROOT
from mqtt_connection import MqttConnection
from devices.device import Device

class Sensor(Device):
    """Common MQTT connection and message format for simulated sensors."""

    # Each subclass supplies its metric name and publishing interval.
    metric: str
    interval_seconds: int

    def __init__(self, id: str) -> None:
        super().__init__(id)
        host = os.environ.get("MQTT_HOST", "localhost")
        port = int(os.environ.get("MQTT_PORT", "1883"))
        self.connection = MqttConnection(id, host=host, port=port)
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
