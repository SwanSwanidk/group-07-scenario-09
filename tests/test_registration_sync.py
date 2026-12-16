"""Registration lease and Gateway boundaries with deterministic clock/network."""

import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from configurations.device_registry import parse_application_command, parse_device_command, parse_actuator_status
from gateway.gateway import Gateway
from registration_client import RegistrationClient


def snapshot(*ids):
    values = sorted(ids)
    return {"revision": hashlib.sha256("\n".join(values).encode()).hexdigest(), "device_ids": values}


class RegistrationSyncTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.network = Mock(side_effect=[snapshot("ac1", "t1"), {"result": "acknowledged"}])
        self.registration = RegistrationClient(clock=lambda: self.now, fetch=self.network)

    def test_start_closed_then_snapshot_before_ack_with_fixed_timeouts(self):
        self.assertFalse(self.registration.admits("t1"))
        def fetch(method, path, body, timeout):
            self.assertEqual(timeout, 2)
            if method == "POST":
                self.assertTrue(self.registration.admits("t1"))
                self.assertEqual(body, snapshot("t1"))
                return {"result": "acknowledged"}
            return snapshot("t1")
        self.registration.fetch = fetch
        self.assertTrue(self.registration.poll_once())
        self.assertTrue(self.registration.admits("t1"))
        self.assertFalse(self.registration.admits("ac1"))
        self.now = 6
        self.assertFalse(self.registration.admits("t1"))

    def test_outage_and_failed_ack_never_extend_a_snapshot_lease(self):
        self.assertTrue(self.registration.poll_once())
        self.now = 3
        self.network.side_effect = OSError("backend unavailable")
        self.assertFalse(self.registration.poll_once())
        self.assertTrue(self.registration.admits("t1"))
        self.now = 6
        self.assertFalse(self.registration.admits("t1"))
        self.network.side_effect = [snapshot("t1"), OSError("ack unavailable")]
        self.assertFalse(self.registration.poll_once())
        self.assertTrue(self.registration.admits("t1"))
        self.now = 12
        self.assertFalse(self.registration.admits("t1"))

    def test_invalid_snapshot_cannot_open_gate_and_read_only_never_acks(self):
        invalid = [snapshot("unknown"), {**snapshot("t1"), "revision": "bad"},
                   {**snapshot("t1"), "device_ids": ["t1", "t1"]},
                   {**snapshot(), "device_ids": [True]}, {**snapshot(), "extra": 1}]
        for value in invalid:
            self.network.side_effect = None
            self.network.return_value = value
            self.assertFalse(self.registration.poll_once())
            self.assertFalse(self.registration.admits("t1"))
        network = Mock(return_value=snapshot("ac1"))
        reader = RegistrationClient(acknowledge=False, clock=lambda: self.now, fetch=network)
        self.assertTrue(reader.poll_once())
        self.assertTrue(reader.admits("ac1"))
        network.assert_called_once_with("GET", "/api/v1/registrations/snapshot", None, 2)

    def test_snapshot_replacement_and_stop_clear_membership(self):
        self.registration.poll_once()
        self.network.side_effect = [snapshot(), {"result": "acknowledged"}]
        self.registration.poll_once()
        self.assertFalse(self.registration.admits("t1"))
        self.registration.stop()
        self.assertFalse(self.registration.admits("t1"))

    def test_gateway_denies_all_three_paths_before_sync_and_after_expiry(self):
        with patch("gateway.gateway.MqttConnection") as connection:
            connection.side_effect = [Mock(), Mock()]
            gateway = Gateway("gw", registration=self.registration)
        gateway.private_mqtt.client.publish.return_value = SimpleNamespace(rc=0)
        gateway.public_mqtt.client.publish.return_value = SimpleNamespace(rc=0)
        def send(topic, data, private=True, retain=False):
            message = SimpleNamespace(topic=topic, payload=json.dumps(data).encode(), retain=retain)
            callback = gateway._on_private_message if private else gateway._on_public_message
            callback(None, message)
        reading = {"sensor_id": "t1", "value": 25, "unit": "C", "timestamp": 1}
        command = {"device_id": "ac1", "command": "set_power", "value": False, "command_id": str(uuid4())}
        status = dict(value=False, report_id=str(uuid4()), session_id=str(uuid4()), sequence=1,
                      command_id=command["command_id"], environment_sync="pending")
        for when in ("before", "active", "expired"):
            if when == "active":
                self.registration.poll_once()
            if when == "expired":
                self.now = 6
            gateway.public_mqtt.client.publish.reset_mock()
            gateway.private_mqtt.client.publish.reset_mock()
            send("my-house/gw/t1/temperature", reading)
            send("my-house/gw/ac1/status", status)
            send("my-house/gw/in", command, private=False)
            calls = gateway.public_mqtt.client.publish.call_args_list
            events = [json.loads(call.args[1]) for call in calls]
            if when == "active":
                self.assertEqual([event["type"] for event in events], ["telemetry", "status", "status_snapshot", "command_sent"])
                self.assertEqual(events[1], {"type": "status", "device_id": "ac1", **status})
                forwarded = json.loads(gateway.private_mqtt.client.publish.call_args.args[1])
                self.assertEqual(forwarded, {key: value for key, value in command.items() if key != "device_id"})
                gateway.public_mqtt.client.publish.reset_mock()
                send("my-house/gw/ac1/status", status, retain=True)
                gateway.public_mqtt.client.publish.assert_not_called()
                gateway.private_mqtt.client.publish.reset_mock()
                send("my-house/gw/in", command, private=False, retain=True)
                gateway.private_mqtt.client.publish.assert_not_called()
            else:
                self.assertEqual([event["type"] for event in events], ["error"])
                gateway.private_mqtt.client.publish.assert_not_called()

    def test_command_parsers_preserve_legacy_returns_and_exact_types(self):
        command = dict(device_id="ac1", command="set_power", value=False)
        self.assertEqual(parse_application_command(command), ("ac1", "set_power", False))
        command["command_id"] = str(uuid4())
        self.assertEqual(parse_application_command(command), ("ac1", "set_power", False))
        private = {key: value for key, value in command.items() if key != "device_id"}
        self.assertEqual(parse_device_command("ac1", private), ("set_power", False))
        for change in ({"value": 0}, {"command_id": None}, {"command_id": "bad"}, {"extra": 1}):
            with self.assertRaises(ValueError):
                parse_application_command({**command, **change})

    def test_status_schema_rejects_invalid_evidence(self):
        self.assertEqual(parse_actuator_status(False), {"value": False})
        status = dict(value=True, report_id=str(uuid4()), session_id=str(uuid4()), sequence=1,
                      command_id=None, environment_sync="synced")
        self.assertEqual(parse_actuator_status(status), status)
        for change in ({"value": 1}, {"sequence": True}, {"sequence": 0}, {"sequence": 1.5},
                       {"report_id": "bad"}, {"session_id": None}, {"command_id": False},
                       {"environment_sync": "unknown"}, {"extra": 1}):
            with self.assertRaises(ValueError):
                parse_actuator_status({**status, **change})


if __name__ == "__main__":
    unittest.main()
