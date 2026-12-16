#!/bin/sh
# Stop on errors (-e) and undefined shell variables (-u).
set -eu

# Start the MQTT broker in the background, then make the Python Gateway the
# container's main process. Docker can then stop the Gateway cleanly.
mosquitto -c /app/mosquitto.conf -d
exec python -m gateway.main
