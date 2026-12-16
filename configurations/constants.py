"""MQTT topics for the smart-home demonstration."""

import os

# An MQTT topic is a route for published messages. Devices use routes under
# this common prefix; /in and /out connect the application to the Gateway.
TOPIC_ROOT = "my-house/gw"
PUBLIC_RUN_ID = os.getenv("PUBLIC_MQTT_RUN_ID")
PUBLIC_TOPIC_ROOT = f"iot-class/{PUBLIC_RUN_ID}/gw" if PUBLIC_RUN_ID else TOPIC_ROOT
APPLICATION_IN = f"{PUBLIC_TOPIC_ROOT}/in"
APPLICATION_OUT = f"{PUBLIC_TOPIC_ROOT}/out"
