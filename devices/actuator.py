"""Manual actuator application and correlated MQTT observation."""

import json
import logging
import os
import threading
import time
from uuid import uuid4

from configurations.constants import TOPIC_ROOT
from configurations.device_registry import ACTUATOR_IDS, parse_device_command
from devices.device import Device
from mqtt_connection import MqttConnection
from registration_client import RegistrationClient

logger = logging.getLogger(__name__)


class Actuator(Device):
    REPORT_SECONDS = 5

    def __init__(self, id, *, registration=None, clock=time.monotonic):
        if type(id) is not str or id not in ACTUATOR_IDS:
            raise ValueError("Unknown actuator device_id")
        super().__init__(id)
        self.status = False
        self.session_id = str(uuid4())
        self.command_id = None
        self.environment_sync = "pending"
        self.sequence = 0
        self._clock = clock
        self._due = 0
        self._applied_revision = 0
        self._lock = threading.RLock()
        self._owns_registration = registration is None
        self.registration = registration if registration is not None else RegistrationClient(acknowledge=False)
        self.mqtt = MqttConnection(id, self._on_connect, self._on_message,
                                   host=os.getenv("PRIVATE_MQTT_HOST", os.getenv("MQTT_HOST", "localhost")),
                                   port=int(os.getenv("PRIVATE_MQTT_PORT", os.getenv("MQTT_PORT", "1883"))))

    @property
    def command_topic(self):
        return f"{TOPIC_ROOT}/{self.id}/command"

    @property
    def status_topic(self):
        return f"{TOPIC_ROOT}/{self.id}/status"

    def start(self):
        if self._owns_registration:
            self.registration.start()
        self.mqtt.start()

    def stop(self):
        self.mqtt.stop()
        if self._owns_registration:
            self.registration.stop()

    def _on_connect(self, client):
        client.subscribe(self.command_topic, qos=1)
        self.publish_status()

    def _on_message(self, client, message):
        if (message.topic != self.command_topic or getattr(message, "retain", False)
                or not self.registration.admits(self.id)):
            return
        try:
            payload = json.loads(message.payload)
            _, value = parse_device_command(self.id, payload)
        except (ValueError, TypeError, UnicodeDecodeError):
            logger.warning("Invalid command for %s", self.id)
            return
        with self._lock:
            self.set_status(value)
            self.command_id = payload.get("command_id")
            self.publish_status()

    def set_status(self, value):
        if type(value) is not bool:
            raise ValueError("Actuator status must be a JSON boolean")
        with self._lock:
            if value != self.status:
                self.status = value
                self._applied_revision += 1
                self.environment_sync = "pending"

    def applied_state(self):
        """A delivery worker reads applied state; MQTT callbacks perform no HTTP."""
        with self._lock:
            return self.status

    def mark_environment_synced(self, value):
        """Compatibility helper for synchronous callers; workers use revisions."""
        with self._lock:
            if type(value) is bool and value == self.status:
                self.mark_environment_result(self._applied_revision, True)

    def delivery_snapshot(self):
        with self._lock:
            return self.status, self._applied_revision

    def mark_environment_result(self, revision, success):
        """Revision comparison rejects late responses, including ON/OFF/ON races."""
        with self._lock:
            if revision != self._applied_revision:
                return
            state = "synced" if success and self.registration.admits(self.id) else "pending"
            if state != self.environment_sync:
                self.environment_sync = state
                self.publish_status()

    def publish_status(self):
        with self._lock:
            if not self.mqtt.connected.is_set():
                return None
            self.sequence += 1
            report = dict(value=self.status, report_id=str(uuid4()), session_id=self.session_id,
                          sequence=self.sequence, command_id=self.command_id,
                          environment_sync=self.environment_sync)
            self.mqtt.client.publish(self.status_topic, json.dumps(report), qos=1, retain=False)
            self._due = self._clock() + self.REPORT_SECONDS
            return report

    def tick(self):
        if self._clock() >= self._due:
            return self.publish_status()
