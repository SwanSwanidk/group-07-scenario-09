"""Supported device catalogue for the smart-home demonstration.

Provisioning is separate from saved operator registration and connection state.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, Mapping
from uuid import UUID
from configurations.command_spec import CommandSpec
from configurations.device_spec import DeviceSpec

# @dataclass writes methods such as __init__ for us from the fields below.
# frozen=True prevents reassignment of fields after construction. It does not
# freeze objects stored inside a field. CommandSpec can be hashed because its
# current fields are hashable; that is not true of every frozen dataclass.


# Literal restricts the intended device kinds for readers and type checkers.
# A type hint describes the expected data; Python does not enforce it by itself.


# MappingProxyType makes a dictionary read-only, so a running service cannot
# accidentally change the operator's command rules or device list.
_POWER_COMMANDS = MappingProxyType({"set_power": CommandSpec(bool, (False, True))})

# A frozenset is a set whose members cannot be added or removed.
_SUPPORTED_SENSOR_METRICS = frozenset(("temperature", "pm25", "smoke", "leak", "tank"))


def _sensor(metric: str) -> DeviceSpec:
    return DeviceSpec("sensor", metric=metric)


def _actuator() -> DeviceSpec:
    return DeviceSpec("actuator", commands=_POWER_COMMANDS)


# Each key is a device ID. The value says what kind of device it is and what
# it may publish or receive. This explicit list simulates manual provisioning.
DEVICE_REGISTRY: Mapping[str, DeviceSpec] = MappingProxyType({
    "t1": _sensor("temperature"),
    "t2": _sensor("temperature"),
    "t3": _sensor("temperature"),
    "t4": _sensor("temperature"),
    "t5": _sensor("temperature"),
    "t6": _sensor("temperature"),
    "t7": _sensor("temperature"),
    "t8": _sensor("temperature"),
    "t9": _sensor("temperature"),
    "pm1": _sensor("pm25"),
    "pm2": _sensor("pm25"),
    "pm3": _sensor("pm25"),
    "pm4": _sensor("pm25"),
    "pm5": _sensor("pm25"),
    "pm6": _sensor("pm25"),
    "pm7": _sensor("pm25"),
    "pm8": _sensor("pm25"),
    "pm9": _sensor("pm25"),
    "sm1": _sensor("smoke"),
    "sm2": _sensor("smoke"),
    "gl1": _sensor("leak"),
    "gl2": _sensor("leak"),
    "ac1": _actuator(),
    "ac2": _actuator(),
    "ac3": _actuator(),
    "ac4": _actuator(),
    "f1": _actuator(),
    "f2": _actuator(),
    # S09 Oil Registration: one synthetic tank publishes four process values.
    "TANK-01": _sensor("tank"),
    # S09 actuators: set_power true means "engaged" (closed / on / high / closed).
    "INLET-01": _actuator(),
    "COOL-01": _actuator(),
    "PUMP-01": _actuator(),
    "SAFETY-01": _actuator(),
})

# S09 tank fields and the only unit accepted for each one.
S09_TANK_ID = "TANK-01"
S09_FIELDS = MappingProxyType({
    "tank_level": "L",
    "oil_temperature": "deg C",
    "flow_rate": "L/min",
    "pressure": "kPa",
})

# US-02: operator command -> (actuator, engaged value). Fixture names first.
S09_COMMANDS = MappingProxyType({
    "close inlet": ("INLET-01", True),
    "open inlet": ("INLET-01", False),
    "cool": ("COOL-01", True),
    "stop cooling": ("COOL-01", False),
    "increase pump speed": ("PUMP-01", True),
    "normal pump speed": ("PUMP-01", False),
    "close safety valve": ("SAFETY-01", True),
    "open safety valve": ("SAFETY-01", False),
})
S09_ACTUATOR_IDS = frozenset(actuator for actuator, _ in S09_COMMANDS.values())
# Reported state label for engaged=False / engaged=True.
S09_STATE_LABELS = MappingProxyType({
    "INLET-01": ("open", "closed"),
    "COOL-01": ("off", "on"),
    "PUMP-01": ("normal", "high"),
    "SAFETY-01": ("open", "closed"),
})
# Simulated effect that the Environment applies for each reported state.
S09_EFFECTS = MappingProxyType({
    "INLET-01": ("tank level rises while the inlet is open", "tank level cannot increase"),
    "COOL-01": ("oil temperature stays at 42 deg C", "oil temperature falls by 2 deg C"),
    "PUMP-01": ("flow stays at 15 L/min", "flow rises to 20 L/min"),
    "SAFETY-01": ("transfer flow continues", "transfer flow becomes 0 L/min"),
})
S09_COMMAND_FIELDS = frozenset(("event_id", "command_id", "run_id", "device_id", "command", "role", "issued_at"))

# Collect each sensor metric once. dict.fromkeys preserves first-seen order;
# the Gateway uses these names to build its MQTT subscription filters.
SENSOR_METRICS = tuple(dict.fromkeys(
    spec.metric for spec in DEVICE_REGISTRY.values() if spec.kind == "sensor"
))

# Collect the IDs that may receive commands and publish status messages.
ACTUATOR_IDS = frozenset(
    device_id for device_id, spec in DEVICE_REGISTRY.items() if spec.kind == "actuator"
)


def sensor_matches(device_id: str, metric: str) -> bool:
    """Return whether this ID is a configured sensor for this metric."""

    spec = DEVICE_REGISTRY.get(device_id)
    return spec is not None and spec.kind == "sensor" and spec.metric == metric


def validate_command(device_id: object, command: object, value: object) -> None:
    """Reject an unknown actuator, command name, or command value."""

    if type(device_id) is not str:
        raise ValueError("device_id must be a string")

    spec = DEVICE_REGISTRY.get(device_id)

    if spec is None or spec.kind != "actuator":
        raise ValueError("Unknown actuator device_id")

    if type(command) is not str:
        raise ValueError("command must be a string")

    command_spec = spec.commands.get(command)

    if command_spec is None:
        raise ValueError(f"Unsupported command for {device_id}: {command}")

    if not command_spec.accepts(value):
        raise ValueError(f"Invalid value for {command}: expected a JSON boolean")


def parse_application_command(payload: object) -> tuple[str, str, bool]:
    """Validate the Application-to-Gateway JSON command shape."""

    # The application message includes device_id because the Gateway needs
    # to choose which actuator's /command topic to publish to.
    if not isinstance(payload, dict) or set(payload) not in ({"device_id", "command", "value"}, {"device_id", "command", "value", "command_id"}):
        raise ValueError("Expected device_id, command, and value")

    device_id, command, value = payload["device_id"], payload["command"], payload["value"]

    validate_command(device_id, command, value)
    if "command_id" in payload:
        validate_uuid(payload["command_id"])

    return device_id, command, value


def parse_device_command(device_id: str, payload: object) -> tuple[str, bool]:
    """Validate the Gateway-to-actuator JSON command shape."""

    # The device ID comes from the MQTT topic, so it is absent from this body.
    if not isinstance(payload, dict) or set(payload) not in ({"command", "value"}, {"command", "value", "command_id"}):
        raise ValueError("Expected command and value")

    command, value = payload["command"], payload["value"]

    validate_command(device_id, command, value)
    if "command_id" in payload:
        validate_uuid(payload["command_id"])

    return command, value


def parse_s09_command(topic_device: str, payload: object, run_id: str) -> tuple[str, bool]:
    """Validate a Backend-to-Gateway S09 command; return (actuator, value).

    The command's event_id is its command_id, so the later state report can
    point back to the exact command event.
    """
    if type(payload) is not dict or set(payload) != S09_COMMAND_FIELDS:
        raise ValueError("Expected event_id, command_id, run_id, device_id, command, role and issued_at")
    if payload["device_id"] != S09_TANK_ID or topic_device != S09_TANK_ID:
        raise ValueError("S09 commands must target TANK-01 on its own topic")
    if payload["run_id"] != run_id:
        raise ValueError("Command run_id is outside this run")
    validate_uuid(payload["command_id"])
    if payload["event_id"] != payload["command_id"]:
        raise ValueError("Command event_id must equal command_id")
    if payload["role"] != "operator":
        raise ValueError("Only the operator role may issue S09 commands")
    if type(payload["command"]) is not str or payload["command"] not in S09_COMMANDS:
        raise ValueError("Unsupported S09 command")
    if type(payload["issued_at"]) is not str:
        raise ValueError("issued_at must be ISO 8601 text")
    return S09_COMMANDS[payload["command"]]


def validate_uuid(value: object) -> None:
    if type(value) is not str:
        raise ValueError("Expected UUID string")
    try:
        if str(UUID(value)) != value:
            raise ValueError("Expected canonical UUID string")
    except (ValueError, AttributeError) as exc:
        raise ValueError("Expected canonical UUID string") from exc


def parse_actuator_status(payload: object) -> dict:
    """Validate live evidence, keeping legacy boolean reports uncorrelated."""
    if type(payload) is bool:
        return {"value": payload}
    fields = {"value", "report_id", "session_id", "sequence", "command_id", "environment_sync"}
    if type(payload) is not dict or set(payload) != fields:
        raise ValueError("Invalid actuator status fields")
    if type(payload["value"]) is not bool or type(payload["sequence"]) is not int or payload["sequence"] <= 0:
        raise ValueError("Invalid actuator status value or sequence")
    if type(payload["environment_sync"]) is not str or payload["environment_sync"] not in ("pending", "synced"):
        raise ValueError("Invalid Environment sync state")
    for field in ("report_id", "session_id"):
        validate_uuid(payload[field])
    if payload["command_id"] is not None:
        validate_uuid(payload["command_id"])
    return dict(payload)


def _check_registry() -> None:
    """Fail at startup if any configured device has invalid rules."""

    # any(...) is true if at least one registry entry violates the rule.
    if any(spec.metric not in _SUPPORTED_SENSOR_METRICS or spec.commands
           for spec in DEVICE_REGISTRY.values() if spec.kind == "sensor"):
        raise RuntimeError("Sensor registry entries need a supported metric and no commands")

    if any(spec.metric is not None or set(spec.commands) != {"set_power"}
           or spec.commands["set_power"].value_type is not bool
           or spec.commands["set_power"].allowed_values != (False, True)
           or any(type(value) is not bool for value in spec.commands["set_power"].allowed_values)
           for spec in DEVICE_REGISTRY.values() if spec.kind == "actuator"):
        raise RuntimeError("Actuators must support set_power with true and false")


# Module-level code runs when Python imports this file. A bad registry therefore
# stops the service at startup instead of causing confusing message errors later.
_check_registry()


def catalogue_entry(device_id: str) -> dict:
    """Serialise capabilities from trusted provisioning, never browser input."""
    from configurations.room_layout import DEVICE_ROOMS
    spec = DEVICE_REGISTRY[device_id]
    sensor_types = {"temperature": "temperature_sensor", "pm25": "pm25_sensor",
                    "smoke": "smoke_sensor", "leak": "gas_leak_sensor", "tank": "oil_tank"}
    actuator_types = {"INLET-01": "inlet_valve", "COOL-01": "cooling_system",
                      "PUMP-01": "pump", "SAFETY-01": "safety_shutoff_valve"}
    device_type = (sensor_types[spec.metric] if spec.kind == "sensor" else
                   actuator_types.get(device_id) or ("air_conditioner" if device_id.startswith("ac") else "fan"))
    entry = dict(device_id=device_id, kind=spec.kind, device_type=device_type,
                 metric=spec.metric, commands={name: list(command.allowed_values)
                                             for name, command in spec.commands.items()},
                 room=DEVICE_ROOMS[device_id])
    if spec.kind == "sensor":
        entry["interval_seconds"] = {"temperature": 10, "pm25": 20, "smoke": 30, "leak": 30, "tank": 10}[spec.metric]
        if spec.metric == "temperature":
            entry.update(min=18.0, max=50.0, unit="C")
        elif spec.metric == "pm25":
            entry.update(min=0, max=100, unit=None)
    return entry


from configurations.room_layout import validate_layout
validate_layout(DEVICE_REGISTRY)
