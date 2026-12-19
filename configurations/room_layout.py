"""Physical layout is fixed independently of operator registration."""
from types import MappingProxyType

ROOM_LAYOUT = MappingProxyType({
    "bedroom_1": ("t1", "pm1", "ac1"),
    "bedroom_2": ("t2", "pm2", "ac2"),
    "bedroom_3": ("t3", "pm3", "ac3"),
    "restroom_1": ("t4", "pm4"),
    "restroom_2": ("t5", "pm5"),
    "restroom_3": ("t6", "pm6"),
    "livingroom": ("t7", "pm7", "ac4"),
    "restroom_4": ("t8", "pm8"),
    "kitchen": ("t9", "pm9", "sm1", "sm2", "gl1", "gl2", "f1", "f2"),
    # S09: the synthetic depot tank and its four actuators.
    "tank_farm": ("TANK-01", "INLET-01", "COOL-01", "PUMP-01", "SAFETY-01"),
})

DEVICE_ROOMS = MappingProxyType({device: room for room, devices in ROOM_LAYOUT.items() for device in devices})


def validate_layout(catalogue):
    devices = [device for members in ROOM_LAYOUT.values() for device in members]
    if len(devices) != len(set(devices)) or set(devices) != set(catalogue):
        raise RuntimeError("Room layout must include every supported device exactly once")
