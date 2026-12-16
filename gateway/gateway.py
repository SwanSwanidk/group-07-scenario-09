"""Gateway bridge between device topics and the application topics."""

from __future__ import annotations

import json
import logging
import os
import uuid

import paho.mqtt.client as mqtt

from configurations.constants import APPLICATION_IN, APPLICATION_OUT, S09_RUN_ID, TOPIC_ROOT, s09_client_id, s09_topic
from configurations.device_registry import ACTUATOR_IDS, SENSOR_METRICS, S09_TANK_ID, parse_application_command, parse_actuator_status, sensor_matches
from mqtt_connection import MqttConnection
from registration_client import RegistrationClient

logger = logging.getLogger(__name__)


class Gateway:
    """Check device messages and relay them between devices and Application."""

    def __init__(self, id: str, registration=None) -> None:
        self.id = id
        self.registration = registration if registration is not None else RegistrationClient()
        self.statuses: dict[str, bool] = {}
        self.private_mqtt = MqttConnection(
            f"{id}-private", self._on_private_connect, self._on_private_message,
            host=os.getenv("PRIVATE_MQTT_HOST", "localhost"),
            port=int(os.getenv("PRIVATE_MQTT_PORT", "1883")),
        )
        self.public_mqtt = MqttConnection(
            s09_client_id("gateway"), self._on_public_connect, self._on_public_message,
            host=os.getenv("PUBLIC_MQTT_HOST", "public-broker"),
            port=int(os.getenv("PUBLIC_MQTT_PORT", "1883")),
        )

    def start(self) -> None:
        self.registration.start()
        self.public_mqtt.start()
        self.private_mqtt.start()

    def stop(self) -> None:
        self.registration.stop()
        self.private_mqtt.stop()
        self.public_mqtt.stop()

    def _on_private_connect(self, client: mqtt.Client) -> None:
        # + is MQTT's wildcard for exactly one topic level (here, a device ID).
        # These subscriptions receive every configured metric route; the
        # registry check below still rejects unknown IDs or wrong metrics.
        for metric in SENSOR_METRICS:
            client.subscribe(f"{TOPIC_ROOT}/+/{metric}", qos=1)

        client.subscribe(f"{TOPIC_ROOT}/+/status", qos=1)

    def _on_public_connect(self, client: mqtt.Client) -> None:
        client.subscribe(APPLICATION_IN, qos=1)

    def _send(self, data: dict) -> None:
        # All application-facing events share the /out topic as JSON text.
        # Paho's in-flight QoS 1 retry keeps this serialised envelope and ID.
        result = self.public_mqtt.client.publish(APPLICATION_OUT, json.dumps(data), qos=1)
        if data.get("type") == "telemetry":
            if result.rc == mqtt.MQTT_ERR_SUCCESS:
                logger.info("Queued telemetry publication event_id=%s device_id=%s", data["event_id"], data["device_id"])
            else:
                logger.error("Telemetry publication failed event_id=%s rc=%s", data["event_id"], result.rc)

    def _on_public_message(self, client: mqtt.Client, message: mqtt.MQTTMessage) -> None:
        # Public clients can request commands, but cannot supply sensor readings.
        if message.topic == APPLICATION_IN and not getattr(message, "retain", False):
            self._handle_command(message.payload)

    def _on_private_message(self, client: mqtt.Client, message: mqtt.MQTTMessage) -> None:
        # A device route has four parts: my-house / gw / device ID / metric.
        parts = message.topic.split("/")
        if len(parts) != 4 or parts[:2] != ["my-house", "gw"]:
            return
        device_id, metric = parts[2:]
        if not self.registration.admits(device_id):
            return

        try:
            payload = json.loads(message.payload)

        except (UnicodeDecodeError, json.JSONDecodeError):
            logger.warning("Invalid JSON on %s", message.topic)
            return

        if metric == "tank" and device_id == S09_TANK_ID:
            self._forward_s09(device_id, payload)

        elif metric in SENSOR_METRICS:
            # Forward only readings that match a configured sensor and metric.
            if not self._valid_sensor_message(device_id, metric, payload):
                logger.warning("Invalid sensor data on %s: %r", message.topic, payload)
                return

            event = {
                "type": "telemetry",
                "event_id": str(uuid.uuid4()),
                "device_id": device_id,
                "metric": metric,
                "value": payload["value"],
                "timestamp": payload["timestamp"]}

            if metric == "temperature":
                event["unit"] = payload["unit"]

            self._send(event)

        elif metric == "status" and device_id in ACTUATOR_IDS:
            if getattr(message, "retain", False):
                return
            try:
                status = parse_actuator_status(payload)
            except ValueError:
                return
            # Status is the actuator's reported value, not proof that a prior
            # command was delivered just because the Gateway published it.
            self.statuses[device_id] = status["value"]
            self._send({"type": "status", "device_id": device_id, **status})
            # retain=True asks the broker to store the latest snapshot so a
            # newly connected Application can receive it after subscribing.
            self.public_mqtt.client.publish(
                APPLICATION_OUT,
                json.dumps({"type": "status_snapshot", "values": self.statuses}),
                qos=1,
                retain=True,
            )

    def _forward_s09(self, device_id: str, payload: object) -> None:
        """Relay one S09 envelope unchanged to the run-scoped telemetry topic.

        The Gateway checks identity and scope only. Ingestion validates the
        values, so every rejection reason is recorded in one place.
        """

        event_id = payload.get("event_id") if isinstance(payload, dict) else None
        if (not isinstance(payload, dict) or payload.get("device_id") != device_id
                or type(event_id) is not str or not 0 < len(event_id) <= 100):
            logger.warning("S09 message without device_id/event_id identity was dropped")
            return
        if payload.get("run_id") != S09_RUN_ID:
            logger.warning("S09 event_id=%s dropped: run_id is outside run %s", event_id, S09_RUN_ID)
            return
        topic = s09_topic("telemetry", device_id)
        result = self.public_mqtt.client.publish(topic, json.dumps(payload), qos=1)
        if result.rc == mqtt.MQTT_ERR_SUCCESS:
            logger.info("Queued S09 telemetry event_id=%s topic=%s", event_id, topic)
        else:
            logger.error("S09 telemetry publication failed event_id=%s rc=%s", event_id, result.rc)

    @staticmethod
    def _valid_sensor_message(device_id: str, metric: str, payload: object) -> bool:
        """Check the topic, sensor ID, required fields, and value range."""

        # @staticmethod means this check needs no Gateway instance (self).
        if not sensor_matches(device_id, metric):
            return False

        if not isinstance(payload, dict) or payload.get("sensor_id") != device_id:
            return False

        expected_keys = {"sensor_id", "value", "timestamp"}

        if metric == "temperature":
            expected_keys.add("unit")
            if payload.get("unit") != "C":
                return False

        # Exact keys and types reject extra fields and JSON booleans where an
        # integer timestamp or PM2.5 reading is expected.
        if set(payload) != expected_keys or type(payload["timestamp"]) is not int or payload["timestamp"] < 0:
            return False

        value = payload["value"]

        if metric in ("smoke", "leak"):
            return type(value) is bool

        if metric == "temperature":
            return type(value) in (int, float) and 18 <= value <= 50

        return type(value) is int and 0 <= value <= 100

    def _handle_command(self, payload: bytes) -> None:
        """Validate an app command and send it to the chosen actuator."""

        # A direct MQTT publisher can bypass the HTTP Application, so the
        # Gateway performs its own registry validation here.
        try:
            data = json.loads(payload)
            device_id, command_name, value = parse_application_command(data)

        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
            self._send({"type": "error", "message": str(exc)})
            return

        correlation = {"command_id": data["command_id"]} if "command_id" in data else {}
        if not self.registration.admits(device_id):
            self._send({"type": "error", "device_id": device_id,
                        "message": "Device registration is unavailable", **correlation})
            return

        topic = f"{TOPIC_ROOT}/{device_id}/command"

        # The actuator ID is in the topic, so only command and value are in
        # the payload sent to that actuator.
        result = self.private_mqtt.client.publish(
            topic, json.dumps({"command": command_name, "value": value, **correlation}), qos=1
        )

        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            self._send({"type": "error", "message": f"Could not publish command to {device_id}", **correlation})
            return

        # This event confirms publication by the Gateway, not actuator action.
        # A later status event reports the actuator's actual state.
        self._send({"type": "command_sent", "device_id": device_id,
                    "command": command_name, "value": value, **correlation})
        logger.info("Sent command %s %s=%s", device_id, command_name, value)
