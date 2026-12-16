from __future__ import annotations
import json
import os
import time
from urllib.request import urlopen
import paho.mqtt.client as mqtt
from configurations.constants import TOPIC_ROOT
from mqtt_connection import MqttConnection

class Device:
    """Base class holding the ID shared by sensors and actuators."""

    def __init__(self, id: str) -> None:
        self.id = id
