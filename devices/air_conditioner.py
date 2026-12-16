from devices.actuator import Actuator


class AirConditioner(Actuator):
    """One of the four provisioned air conditioners."""

    def __init__(self, id, **kwargs):
        if id not in ("ac1", "ac2", "ac3", "ac4"):
            raise ValueError("Unknown air conditioner device_id")
        super().__init__(id, **kwargs)
