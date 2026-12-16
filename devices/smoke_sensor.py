from __future__ import annotations
import json
import os
import time
from urllib.request import urlopen
import paho.mqtt.client as mqtt
from configurations.constants import TOPIC_ROOT
from mqtt_connection import MqttConnection
from devices.sensor import Sensor

class SmokeSensor(Sensor):
    """Produce simulated true/false smoke readings."""

    metric = "smoke"
    interval_seconds = 30

    def get_data(self) -> bool:
        return super().get_data()
