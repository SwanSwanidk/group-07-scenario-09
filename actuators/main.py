"""Run six actuator clients with one read-only registration lease."""

import logging
import signal
from threading import Event

from configurations import logging_configuration  # noqa: F401
from devices.air_conditioner import AirConditioner
from devices.fan import Fan
from devices.actuator import Actuator
from configurations.device_registry import S09_ACTUATOR_IDS
from registration_client import RegistrationClient
from actuators.environment_delivery import EnvironmentDelivery


def create_actuators(registration):
    return ([AirConditioner(f"ac{i}", registration=registration) for i in range(1, 5)]
            + [Fan(f"f{i}", registration=registration) for i in range(1, 3)]
            # S09 (US-02): INLET-01, COOL-01, PUMP-01, SAFETY-01.
            + [Actuator(device_id, registration=registration) for device_id in sorted(S09_ACTUATOR_IDS)])


def main():
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    registration = RegistrationClient(acknowledge=False)
    actuators = create_actuators(registration)
    started = []
    deliveries = []
    registration.start()
    try:
        for actuator in actuators:
            actuator.start()
            started.append(actuator)
            delivery = EnvironmentDelivery(actuator)
            deliveries.append(delivery)
            delivery.start()
        logging.getLogger(__name__).info("Actuators started: %s", ", ".join(a.id for a in actuators))
        stop = Event()
        while not stop.wait(0.25):
            for actuator in actuators:
                actuator.tick()
    except KeyboardInterrupt:
        pass
    finally:
        for delivery in deliveries:
            delivery.request_stop()
        for delivery in deliveries:
            delivery.stop()
        for actuator in reversed(started):
            actuator.stop()
        registration.stop()


if __name__ == "__main__":
    main()
