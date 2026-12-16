"""Public-broker adapter; network callbacks never wait for publication ACKs."""
import json
import logging
import os
import paho.mqtt.client as mqtt
from configurations.constants import APPLICATION_IN, APPLICATION_OUT, PUBLIC_RUN_ID
from mqtt_connection import MqttConnection


class ActuatorMqtt:
    def __init__(self, connection_factory=MqttConnection):
        self._status = lambda payload: None
        self._reconnect = lambda: None
        self.connection = connection_factory(f"{PUBLIC_RUN_ID}-backend" if PUBLIC_RUN_ID else "lesson-10-backend", self._on_connect, self._on_message,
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

    def _on_message(self, client, message):
        if message.topic != APPLICATION_OUT or getattr(message, "retain", False):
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

    def publish(self, payload, timeout=2):
        if not self.connected:
            return False
        try:
            result = self.connection.client.publish(APPLICATION_IN, json.dumps(payload), qos=1, retain=False)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                return False
            result.wait_for_publish(timeout=timeout)
            return result.is_published()
        except (RuntimeError, ValueError, OSError):
            return False
