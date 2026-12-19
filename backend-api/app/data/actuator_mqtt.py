"""Public-broker adapter; network callbacks never wait for publication ACKs."""
import json
import logging
import os
import paho.mqtt.client as mqtt
from configurations.constants import APPLICATION_IN, APPLICATION_OUT, S09_NAMESPACE, S09_STATE_FILTER, s09_client_id, s09_topic
from configurations.device_registry import S09_TANK_ID
from mqtt_connection import MqttConnection


class ActuatorMqtt:
    def __init__(self, connection_factory=MqttConnection):
        self._status = lambda payload: None
        self._reconnect = lambda: None
        # ActuatorService replaces this to learn about Gateway-rejected commands.
        self.on_s09_rejected = lambda payload: None
        self.connection = connection_factory(s09_client_id("backend"), self._on_connect, self._on_message,
            host=os.getenv("PUBLIC_MQTT_HOST", "public-broker"),
            port=int(os.getenv("PUBLIC_MQTT_PORT", "1883")))

    @property
    def connected(self):
        return self.connection.connected.is_set()

    def start(self, on_status, on_reconnect):
        self._status, self._reconnect = on_status, on_reconnect
        self.connection.start()

    def stop(self):
        self.connection.stop()

    def _on_connect(self, client):
        self._reconnect()
        client.subscribe(APPLICATION_OUT, qos=1)
        client.subscribe(S09_STATE_FILTER, qos=1)

    def _on_s09_state(self, message):
        """Turn a TANK-01 state report back into the actuator status shape."""
        try:
            payload = json.loads(message.payload)
            if type(payload) is not dict:
                raise ValueError("Expected an object")
            if payload.get("type") == "command_rejected":
                self.on_s09_rejected(payload)
            elif payload.get("type") == "state":
                self._status(dict(type="status", device_id=payload["actuator_id"],
                                  **{key: payload[key] for key in ("value", "report_id", "session_id", "sequence",
                                                                   "command_id", "environment_sync")}))
        except (ValueError, TypeError, KeyError, UnicodeDecodeError):
            logging.warning("Discarded invalid S09 state report")
        except Exception:
            logging.exception("S09 state report could not be admitted")

    def _on_message(self, client, message):
        if getattr(message, "retain", False):
            return
        if message.topic.startswith(f"{S09_NAMESPACE}/state/"):
            self._on_s09_state(message)
            return
        if message.topic != APPLICATION_OUT:
            return
        try:
            payload = json.loads(message.payload)
            if type(payload) is dict and payload.get("type") == "status":
                self._status(payload)
        except (ValueError, TypeError, UnicodeDecodeError):
            logging.warning("Discarded invalid public actuator status")
        except Exception:
            # A registration-store outage must not kill Paho's network loop.
            logging.exception("Actuator status could not be admitted")

    def publish(self, payload, timeout=2, topic=APPLICATION_IN):
        if not self.connected:
            return False
        try:
            result = self.connection.client.publish(topic, json.dumps(payload), qos=1, retain=False)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                return False
            result.wait_for_publish(timeout=timeout)
            return result.is_published()
        except (RuntimeError, ValueError, OSError):
            return False

    def publish_s09(self, payload, timeout=2):
        """US-02: send one authorised command on .../command/TANK-01."""
        return self.publish(payload, timeout, topic=s09_topic("command", S09_TANK_ID))
