from __future__ import annotations
import json
import os
import time
from urllib.request import urlopen
import paho.mqtt.client as mqtt
from configurations.constants import TOPIC_ROOT
from mqtt_connection import MqttConnection
from devices.sensor import Sensor

class TemperatureSensor(Sensor):
    """Produce temperature readings in 0.1 °C steps."""

    metric = "temperature"
    interval_seconds = 10

    def get_data(self) -> float:
        # 180..500 tenths of a degree becomes 18.0..50.0 °C.
        return super().get_data()

    def get_message(self) -> dict:
        # ** copies the common message fields before adding the unit.
        return {**super().get_message(), "unit": "C"}
