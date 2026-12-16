"""Connection lifecycle for each MQTT client in the demo."""

from __future__ import annotations

import logging
import os
from threading import Event
from typing import Callable

import paho.mqtt.client as mqtt

logger = logging.getLogger(__name__)


class MqttConnection:
    """Wrap one MQTT client and notify its owner about connection/messages.

    Callable[...] | None means a callback is optional. The * in __init__ makes
    host and port keyword-only arguments, for example host="localhost".
    """

    def __init__(
        self,
        client_id: str,
        on_connect: Callable[[mqtt.Client], None] | None = None,
        on_message: Callable[[mqtt.Client, mqtt.MQTTMessage], None] | None = None,
        *,
        host: str | None = None,
        port: int | None = None,
    ) -> None:
        self.host = host if host is not None else os.environ.get("MQTT_HOST", "localhost")
        self.port = port if port is not None else int(os.environ.get("MQTT_PORT", "1883"))
        # Event is a thread-safe flag. Other code checks it before publishing.
        self.connected = Event()
        # Each client_id identifies this MQTT client to the broker.
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._on_connect_handler = on_connect
        self._on_message_handler = on_message
        # Paho calls these methods when network events happen. They are
        # callbacks: we pass the functions now; Paho calls them later.
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def start(self) -> None:
        # connect_async requests a connection; loop_start runs MQTT network
        # traffic in a background thread so the rest of the program can work.
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()
        logger.info("Connecting MQTT client to %s:%s", self.host, self.port)

    def stop(self) -> None:
        self.client.disconnect()
        self.client.loop_stop()

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        # On every successful connection or reconnection, owners subscribe to
        # their topics again through the handler supplied to __init__.
        if reason_code.is_failure:
            logger.error("MQTT connection rejected: %s", reason_code)
            return
        self.connected.set()
        logger.info("MQTT connected")
        if self._on_connect_handler is not None:
            self._on_connect_handler(client)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        # Clear the flag so callers know they should not send new readings.
        self.connected.clear()
        logger.warning("MQTT disconnected: %s", reason_code)

    def _on_message(self, client, userdata, message) -> None:
        if self._on_message_handler is not None:
            self._on_message_handler(client, message)
