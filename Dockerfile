FROM python:3.14.7-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MQTT_PORT=1883
RUN apt-get update && apt-get install -y --no-install-recommends mosquitto mosquitto-clients && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY mqtt_connection.py registration_client.py gateway-entrypoint.sh mosquitto.conf ./
RUN sed -i 's/\r$//' /app/gateway-entrypoint.sh
COPY configurations ./configurations
COPY devices ./devices
COPY actuators ./actuators
COPY sensors ./sensors
COPY gateway ./gateway
COPY environment ./environment
# S09: the simulator's inject command reads the fixture matrix.
COPY fixtures ./fixtures
CMD ["python", "-m", "sensors.main"]
