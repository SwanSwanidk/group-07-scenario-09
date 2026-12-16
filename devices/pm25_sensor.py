from __future__ import annotations
import json
import os
import time
from urllib.request import urlopen
import paho.mqtt.client as mqtt
from configurations.constants import TOPIC_ROOT
from mqtt_connection import MqttConnection
from devices.sensor import Sensor

class Pm25Sensor(Sensor):
    """Produce simulated PM2.5 readings."""

    metric = "pm25"
    interval_seconds = 20

    def get_data(self) -> int:
        return super().get_data()
