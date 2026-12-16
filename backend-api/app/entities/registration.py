"""Pure registration validation and snapshot rules."""
import hashlib
import re
from configurations.device_registry import DEVICE_REGISTRY


class RegistrationError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


def validate_device(device_id):
    if type(device_id) is not str:
        raise RegistrationError(400, "invalid_request", "device_id must be a string.")
    if device_id not in DEVICE_REGISTRY:
        raise RegistrationError(404, "unknown_device", "Unknown supported device_id.")
    return device_id


def registration_request(payload):
    if type(payload) is not dict or set(payload) != {"device_id"}:
        raise RegistrationError(400, "invalid_request", "Expected exactly device_id.")
    return validate_device(payload["device_id"])


def snapshot(device_ids):
    ids = sorted(device_ids)
    return {"revision": hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest(), "device_ids": ids}


def activation_request(payload):
    if type(payload) is not dict or set(payload) != {"revision", "device_ids"}:
        raise RegistrationError(400, "invalid_request", "Expected revision and device_ids.")
    revision, ids = payload["revision"], payload["device_ids"]
    if type(revision) is not str or not re.fullmatch("[0-9a-f]{64}", revision) or type(ids) is not list:
        raise RegistrationError(400, "invalid_request", "Invalid snapshot shape.")
    for device_id in ids:
        validate_device(device_id)
    if len(set(ids)) != len(ids) or ids != sorted(ids):
        raise RegistrationError(400, "invalid_request", "device_ids must be unique and sorted.")
    return payload
