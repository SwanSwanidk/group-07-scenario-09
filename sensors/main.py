"""Publish readings from the 22 sensor instances at their own intervals."""

from __future__ import annotations

import logging
import signal
import time
from urllib.error import URLError

from configurations import logging_configuration  # noqa: F401
from devices.gas_leak_sensor import GasLeakSensor
from devices.pm25_sensor import Pm25Sensor
from devices.smoke_sensor import SmokeSensor
from devices.temperature_sensor import TemperatureSensor

logger = logging.getLogger(__name__)


def create_sensors():
    """Create the 22 simulated sensors with their configured IDs."""

    # range stops before its second number: range(1, 10) gives 1..9.
    return (
        [TemperatureSensor(f"t{i}") for i in range(1, 10)]
        + [Pm25Sensor(f"pm{i}") for i in range(1, 10)]
        + [SmokeSensor(f"sm{i}") for i in range(1, 3)]
        + [GasLeakSensor(f"gl{i}") for i in range(1, 3)]
    )


def main() -> None:
    """Connect the sensors and publish each one on its own schedule."""

    signal.signal(signal.SIGTERM, signal.default_int_handler)

    sensors = create_sensors()
    for sensor in sensors:
        sensor.start()
    # monotonic() is a steady timer for intervals, unlike wall-clock time,
    # which can jump if the computer's clock is adjusted.
    due = {sensor.id: time.monotonic() for sensor in sensors}
    logger.info("Sensors started: %s", ", ".join(sensor.id for sensor in sensors))
    try:
        while True:
            now = time.monotonic()
            for sensor in sensors:
                if now >= due[sensor.id]:
                    # publish_reading returns None while MQTT is disconnected.
                    try:
                        message = sensor.publish_reading()
                    except (OSError, URLError, ValueError, KeyError) as exc:
                        logger.warning("Reading %s from Environment failed: %s", sensor.id, exc)
                        message = None
                    if message is not None:
                        logger.info("%s -> %s", sensor.topic, message)
                        due[sensor.id] = now + sensor.interval_seconds
            # A short pause avoids a busy loop while keeping timing responsive.
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        for sensor in sensors:
            sensor.stop()


if __name__ == "__main__":
    main()
