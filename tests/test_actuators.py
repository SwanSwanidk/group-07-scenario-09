"""Manual command application, reports and lifecycle without a broker."""

import json
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from actuators.main import create_actuators, main
from devices.actuator import Actuator
from devices.air_conditioner import AirConditioner
from devices.fan import Fan
from registration_client import RegistrationClient
from test_registration_sync import snapshot


class ActuatorTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.registration = RegistrationClient(acknowledge=False, clock=lambda: self.now,
                                               fetch=Mock(return_value=snapshot("ac1")))
        self.connection = Mock()
        self.connection.connected = threading.Event()
        self.connection.connected.set()
        self.factory = patch("devices.actuator.MqttConnection", return_value=self.connection)
        self.factory.start()
        self.addCleanup(self.factory.stop)
        self.actuator = AirConditioner("ac1", registration=self.registration, clock=lambda: self.now)

    def send(self, payload, topic=None, retained=False):
        self.actuator._on_message(None, SimpleNamespace(topic=topic or self.actuator.command_topic,
                                 payload=json.dumps(payload).encode(), retain=retained))

    def report(self):
        return json.loads(self.connection.client.publish.call_args.args[1])

    def test_six_clients_and_supported_own_types(self):
        devices = create_actuators(self.registration)
        self.assertEqual([a.id for a in devices], ["ac1", "ac2", "ac3", "ac4", "f1", "f2",
                                                   "COOL-01", "INLET-01", "PUMP-01", "SAFETY-01"])
        for cls, device_id in ((Actuator, "t1"), (AirConditioner, "f1"), (Fan, "ac1"), (Actuator, [])):
            with self.assertRaises(ValueError):
                cls(device_id)

    def test_connect_and_reconnect_report_off_with_same_session(self):
        for _ in range(2):
            self.actuator._on_connect(self.connection.client)
        self.connection.client.subscribe.assert_called_with("my-house/gw/ac1/command", qos=1)
        calls = self.connection.client.publish.call_args_list
        first, second = [json.loads(c.args[1]) for c in calls]
        self.assertFalse(first["value"])
        self.assertIsNone(first["command_id"])
        self.assertEqual(first["environment_sync"], "pending")
        self.assertEqual(first["session_id"], second["session_id"])
        self.assertEqual((first["sequence"], second["sequence"]), (1, 2))
        self.assertNotEqual(first["report_id"], second["report_id"])
        UUID(first["session_id"])
        UUID(first["report_id"])
        self.assertEqual(calls[0].kwargs, {"qos": 1, "retain": False})
        replacement = AirConditioner("ac1", registration=self.registration)
        self.assertFalse(replacement.status)
        self.assertNotEqual(replacement.session_id, first["session_id"])

    def test_registration_order_and_expiry_gate_commands(self):
        command = dict(command="set_power", value=True, command_id=str(uuid4()))
        self.send(command)
        self.assertFalse(self.actuator.status)
        self.connection.client.publish.assert_not_called()
        self.registration.poll_once()
        self.send(command)
        self.assertTrue(self.actuator.status)
        self.assertEqual(self.report()["command_id"], command["command_id"])
        self.now = 6
        self.send({**command, "value": False})
        self.assertTrue(self.actuator.status)

    def test_invalid_wrong_topic_and_retained_commands_do_not_apply_or_report(self):
        self.registration.poll_once()
        valid = dict(command="set_power", value=True)
        for payload in (None, True, [], {**valid, "value": 1}, {**valid, "extra": 1},
                        {**valid, "command_id": None}, {**valid, "command_id": "bad"},
                        {**valid, "device_id": "ac1"}, {**valid, "command": "toggle"}):
            self.send(payload)
        self.send(valid, topic="my-house/gw/ac2/command")
        self.send(valid, retained=True)
        self.actuator._on_message(None, SimpleNamespace(topic=self.actuator.command_topic, payload=b"invalid"))
        self.assertFalse(self.actuator.status)
        self.connection.client.publish.assert_not_called()

    def test_repeat_commands_false_and_environment_hook(self):
        self.registration.poll_once()
        command = dict(command="set_power", value=True, command_id=str(uuid4()))
        self.send(command)
        self.actuator.mark_environment_synced(True)
        self.assertEqual(self.report()["environment_sync"], "synced")
        self.send(command)
        self.assertEqual(self.report()["environment_sync"], "synced")
        self.assertTrue(self.actuator.applied_state())
        self.send({**command, "value": False, "command_id": str(uuid4())})
        self.assertFalse(self.actuator.status)
        self.assertEqual(self.report()["environment_sync"], "pending")
        self.actuator.mark_environment_synced(True)
        self.assertEqual(self.actuator.environment_sync, "pending")
        self.send(dict(command="set_power", value=False))
        self.assertIsNone(self.report()["command_id"])
        with self.assertRaises(ValueError):
            self.actuator.set_status(0)

    def test_periodic_recovery_and_disconnect(self):
        self.actuator._on_connect(self.connection.client)
        self.connection.client.publish.reset_mock()
        self.now = 4.99
        self.assertIsNone(self.actuator.tick())
        self.connection.client.publish.assert_not_called()
        self.now = 5
        report = self.actuator.tick()
        self.assertEqual(report["sequence"], 2)
        self.connection.connected.clear()
        self.now = 10
        self.assertIsNone(self.actuator.tick())
        self.assertEqual(self.actuator.sequence, 2)
        self.connection.connected.set()
        self.actuator._on_connect(self.connection.client)
        self.assertEqual(self.report()["sequence"], 3)

    def test_own_and_shared_registration_lifecycle(self):
        self.actuator.start()
        self.actuator.stop()
        self.connection.start.assert_called_once()
        self.connection.stop.assert_called_once()
        with patch("devices.actuator.RegistrationClient") as factory:
            own = AirConditioner("ac1")
            own.start()
            own.stop()
        factory.assert_called_once_with(acknowledge=False)
        factory.return_value.start.assert_called_once()
        factory.return_value.stop.assert_called_once()

    def test_runner_stops_all_clients_and_read_only_lease(self):
        devices = [Mock(id="ac1"), Mock(id="f1")]
        with patch("actuators.main.RegistrationClient") as registration, \
             patch("actuators.main.create_actuators", return_value=devices), \
             patch("actuators.main.EnvironmentDelivery") as delivery, \
             patch("actuators.main.Event") as event:
            event.return_value.wait.side_effect = [False, KeyboardInterrupt]
            main()
        registration.assert_called_once_with(acknowledge=False)
        registration.return_value.start.assert_called_once()
        registration.return_value.stop.assert_called_once()
        self.assertEqual(delivery.return_value.start.call_count, 2)
        self.assertEqual(delivery.return_value.request_stop.call_count, 2)
        self.assertEqual(delivery.return_value.stop.call_count, 2)
        for device in devices:
            device.start.assert_called_once()
            device.tick.assert_called_once()
            device.stop.assert_called_once()



class S09CommandToEffectTests(unittest.TestCase):
    """US-05 (Sai): Gateway command -> actuator report -> Environment effect.

    One command_id is followed through every device-side step.
    """

    COMMAND_ID = "55555555-5555-4555-8555-555555555555"

    def setUp(self):
        from environment.environment import Environment
        from gateway.gateway import Gateway
        self.now = 0
        self.registration = RegistrationClient(acknowledge=False, clock=lambda: self.now,
                                               fetch=Mock(return_value=snapshot("INLET-01", "TANK-01")))
        self.registration.poll_once()
        self.environment = Environment(clock=lambda: self.now)
        connections = {}

        def connection(client_id, *args, **kwargs):
            mqtt = Mock()
            mqtt.connected = threading.Event()
            mqtt.connected.set()
            mqtt.client.publish.return_value = SimpleNamespace(rc=0)
            connections[client_id] = mqtt
            return mqtt

        for target in ("devices.actuator.MqttConnection", "gateway.gateway.MqttConnection"):
            factory = patch(target, side_effect=connection)
            factory.start()
            self.addCleanup(factory.stop)
        self.gateway = Gateway("gw", registration=self.registration)
        self.actuator = Actuator("INLET-01", registration=self.registration, clock=lambda: self.now)
        self.inlet_mqtt = connections["INLET-01"]

    def test_close_inlet_is_reported_with_its_command_id_and_stops_the_level(self):
        command = {"event_id": self.COMMAND_ID, "command_id": self.COMMAND_ID, "run_id": "local",
                   "device_id": "TANK-01", "command": "close inlet", "role": "operator",
                   "issued_at": "2026-12-16T10:00:00Z"}
        # 1. Gateway turns the public command into a private actuator command.
        self.gateway._on_public_message(None, SimpleNamespace(
            topic="128-354/s09/local/command/TANK-01", payload=json.dumps(command).encode(), retain=False))
        topic, body = self.gateway.private_mqtt.client.publish.call_args.args[:2]
        # 2. The actuator applies it and reports with the same command_id.
        self.actuator._on_message(None, SimpleNamespace(topic=topic, payload=body.encode(), retain=False))
        report = json.loads(self.inlet_mqtt.client.publish.call_args.args[1])
        self.assertEqual((report["value"], report["command_id"]), (True, self.COMMAND_ID))
        # 3. Applied state goes to the Environment over HTTP (delivery worker).
        value, revision = self.actuator.delivery_snapshot()
        self.environment.set_actuator_state("INLET-01", value)
        self.actuator.mark_environment_result(revision, True)
        # 4. The Gateway relays the synced report as TANK-01 state.
        synced = json.loads(self.inlet_mqtt.client.publish.call_args.args[1])
        self.gateway._on_private_message(None, SimpleNamespace(
            topic="my-house/gw/INLET-01/status", payload=json.dumps(synced).encode(), retain=False))
        state_topic, state_body = self.gateway.public_mqtt.client.publish.call_args.args[:2]
        state = json.loads(state_body)
        self.assertEqual(state_topic, "128-354/s09/local/state/TANK-01")
        self.assertEqual((state["state"], state["command_id"], state["environment_sync"]),
                         ("closed", self.COMMAND_ID, "synced"))
        # 5. Simulated effect: the level no longer rises.
        level = self.environment.get_telemetry_value("TANK-01")["tank_level"]
        self.now = 600
        self.assertEqual(self.environment.get_telemetry_value("TANK-01")["tank_level"], level)


if __name__ == "__main__":
    unittest.main()
