from devices.actuator import Actuator


class Fan(Actuator):
    """One of the two provisioned fans."""

    def __init__(self, id, **kwargs):
        if id not in ("f1", "f2"):
            raise ValueError("Unknown fan device_id")
        super().__init__(id, **kwargs)
