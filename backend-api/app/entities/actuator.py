"""Pure validation at the HTTP and public MQTT boundaries."""
from configurations.device_registry import ACTUATOR_IDS, S09_ACTUATOR_IDS, S09_COMMANDS, parse_actuator_status, validate_command
from app.entities.registration import RegistrationError, validate_device


class ActuatorError(RegistrationError):
    pass


def command_request(device_id, payload):
    validate_device(device_id)
    if device_id not in ACTUATOR_IDS:
        raise ActuatorError(400, "invalid_request", "Device is not an actuator.")
    if device_id in S09_ACTUATOR_IDS:
        # Safety actuators accept only the authorised S09 command route.
        raise ActuatorError(403, "forbidden", "Use POST /api/v1/s09/commands with operator authorisation.")
    if type(payload) is not dict or set(payload) != {"command", "value"}:
        raise ActuatorError(400, "invalid_request", "Expected command and value.")
    validate_command(device_id, payload["command"], payload["value"])
    return payload["value"]


def public_status(payload):
    if type(payload) is not dict or payload.get("type") != "status":
        raise ValueError("Expected live actuator status")
    device_id = payload.get("device_id")
    if type(device_id) is not str or device_id not in ACTUATOR_IDS:
        raise ValueError("Unknown actuator")
    fields = {key: value for key, value in payload.items() if key not in {"type", "device_id"}}
    report = parse_actuator_status(fields["value"] if set(fields) == {"value"} else fields)
    return device_id, report


def s09_command_request(payload):
    """US-02: body {"device_id": "TANK-01", "command": "close inlet"}."""
    if type(payload) is not dict or set(payload) != {"device_id", "command"}:
        raise ActuatorError(400, "invalid_request", "Expected device_id and command.")
    if payload["device_id"] != "TANK-01":
        raise ActuatorError(400, "invalid_request", "S09 commands target TANK-01.")
    if type(payload["command"]) is not str or payload["command"] not in S09_COMMANDS:
        raise ActuatorError(400, "invalid_request", "Unsupported S09 command.")
    return payload["command"]
