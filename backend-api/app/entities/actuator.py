"""Pure validation at the HTTP and public MQTT boundaries."""
from configurations.device_registry import ACTUATOR_IDS, parse_actuator_status, validate_command
from app.entities.registration import RegistrationError, validate_device


class ActuatorError(RegistrationError):
    pass


def command_request(device_id, payload):
    validate_device(device_id)
    if device_id not in ACTUATOR_IDS:
        raise ActuatorError(400, "invalid_request", "Device is not an actuator.")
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
