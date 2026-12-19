"""Room physics and revision-safe applied-state delivery with fake time."""

import json
import threading
from http.server import ThreadingHTTPServer
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from actuators.environment_delivery import EnvironmentDelivery
from configurations.room_layout import ROOM_LAYOUT
from devices.air_conditioner import AirConditioner
from environment.environment import Environment
from environment.main import make_handler
from registration_client import RegistrationClient
from test_registration_sync import snapshot


class S09TankEnvironmentTests(unittest.TestCase):
    """US-01 (Sai): TANK-01 readings come from the Environment over HTTP."""

    def setUp(self):
        self.now = 0
        self.environment = Environment(clock=lambda: self.now)

    def test_tank_starts_with_all_four_fields(self):
        self.assertEqual(self.environment.get_telemetry_value("TANK-01"),
                         {"tank_level": 880.0, "oil_temperature": 42.0, "flow_rate": 15.0, "pressure": 310.0})

    def test_open_inlet_fills_five_litres_per_ten_seconds_up_to_capacity(self):
        self.now = 39
        self.assertEqual(self.environment.get_telemetry_value("TANK-01")["tank_level"], 895.0)
        self.now = 40
        self.assertEqual(self.environment.get_telemetry_value("TANK-01")["tank_level"], 900.0)
        self.now = 10_000
        self.assertEqual(self.environment.get_telemetry_value("TANK-01")["tank_level"], 1000.0)

    def tank(self):
        return self.environment.get_telemetry_value("TANK-01")

    def test_b01_closed_inlet_stops_the_level_rising(self):
        self.now = 40
        self.environment.set_actuator_state("INLET-01", True)
        self.now = 400
        self.assertEqual(self.tank()["tank_level"], 900.0)
        self.environment.set_actuator_state("INLET-01", False)
        self.now = 410
        self.assertEqual(self.tank()["tank_level"], 905.0)

    def test_b02_to_b04_effects_follow_reported_actuator_state(self):
        self.environment.set_actuator_state("COOL-01", True)
        self.assertEqual(self.tank()["oil_temperature"], 40.0)
        self.environment.set_actuator_state("PUMP-01", True)
        self.assertEqual(self.tank()["flow_rate"], 20.0)
        self.environment.set_actuator_state("SAFETY-01", True)
        self.assertEqual(self.tank()["flow_rate"], 0.0)
        self.environment.set_actuator_state("SAFETY-01", False)
        self.assertEqual(self.tank()["flow_rate"], 20.0)
        self.environment.set_actuator_state("COOL-01", False)
        self.assertEqual(self.tank()["oil_temperature"], 42.0)

    def test_injector_preserves_fixture_event_and_device_ids(self):
        from sensors.main import fixture_payload, load_fixtures
        cases = load_fixtures()
        fixture_id, payload = fixture_payload(cases, "S09-C20")
        self.assertEqual((fixture_id, payload["event_id"], payload["device_id"], payload["value"]),
                         ("S09-X20", "s09-trace-01", "TANK-01", 900))
        self.assertEqual(payload["run_id"], "local")
        with self.assertRaises(ValueError):
            fixture_payload(cases, "S09-X22")  # a command fixture is not telemetry

    def test_raw_injection_is_not_json(self):
        from sensors.main import malformed
        text = malformed({"event_id": "s09-bad-01", "value": "bad"})
        self.assertIn('"value": bad', text)
        with self.assertRaises(json.JSONDecodeError):
            json.loads(text)

    def test_boundary_override_keeps_identity(self):
        from sensors.main import apply_override
        payload = {"event_id": "e", "value": 900}
        apply_override(payload, "value=899")
        apply_override(payload, "unit=L")
        self.assertEqual(payload, {"event_id": "e", "value": 899, "unit": "L"})
        with self.assertRaises(ValueError):
            apply_override(payload, "event_id=other")


class EnvironmentProfilesTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.environment = Environment(clock=lambda: self.now)

    def test_fixed_startup_layout_and_idempotent_compatible_post(self):
        self.assertEqual(self.environment.get_telemetry_value("t1"), 30.0)
        self.environment.set_disposition({room: list(ids) for room, ids in ROOM_LAYOUT.items()})
        with self.assertRaises(ValueError):
            self.environment.set_disposition({"house": [device for ids in ROOM_LAYOUT.values() for device in ids]})
        with self.assertRaises(ValueError):
            self.environment.set_actuator_state("t1", True)
        with self.assertRaises(ValueError):
            self.environment.set_actuator_state("ac1", 1)

    def test_ac_room_isolation_elapsed_old_state_and_off_recovery(self):
        self.now = 60
        self.environment.set_actuator_state("ac1", True)
        self.assertEqual(self.environment.get_telemetry_value("t1"), 30.0)
        self.now = 120
        self.assertEqual(self.environment.get_telemetry_value("t1"), 29.4)
        self.assertEqual(self.environment.get_telemetry_value("t2"), 30.0)
        self.assertEqual(self.environment.get_telemetry_value("pm1"), 28)
        self.assertEqual(self.environment.get_telemetry_value("t3"), 30.0)
        self.assertEqual(self.environment.get_telemetry_value("t8"), 30.0)
        self.now = 150
        self.environment.set_actuator_state("ac1", False)
        self.assertEqual(self.environment.get_telemetry_value("t1"), 29.1)
        self.now = 240
        self.assertEqual(self.environment.get_telemetry_value("t1"), 30.0)
        self.assertEqual(self.environment.get_telemetry_value("pm1"), 30)

    def test_each_actuator_changes_only_its_assigned_room(self):
        for actuator, sensor in (("ac1", "t1"), ("ac2", "t2"),
                                 ("ac3", "t3"), ("ac4", "t7"),
                                 ("f1", "t9"), ("f2", "t9")):
            with self.subTest(actuator=actuator):
                self.now = 0
                environment = Environment(clock=lambda: self.now)
                environment.set_actuator_state(actuator, True)
                self.now = 120
                expected = 28.8 if actuator.startswith("ac") else 29.7
                for index in range(1, 10):
                    device = f"t{index}"
                    self.assertEqual(environment.get_telemetry_value(device),
                                     expected if device == sensor else 30.0)

    def test_duplicates_preserve_partial_ticks_and_ac_limits(self):
        self.environment.set_actuator_state("ac1", True)
        self.now = 29
        self.environment.set_actuator_state("ac1", True)
        self.now = 30
        self.assertEqual(self.environment.get_telemetry_value("t1"), 29.7)
        self.now = 10000
        self.assertEqual(self.environment.get_telemetry_value("t1"), 20.0)
        self.assertEqual(self.environment.get_telemetry_value("pm1"), 0)
        self.environment.set_actuator_state("ac1", False)
        self.now += 10000
        self.assertEqual(self.environment.get_telemetry_value("t1"), 30.0)
        self.assertEqual(self.environment.get_telemetry_value("pm1"), 30)

    def test_two_fans_profiles_limits_fixed_booleans_and_recovery(self):
        self.environment.set_actuator_state("f1", True)
        self.now = 119
        self.environment.set_actuator_state("f2", False)
        self.now = 120
        self.assertEqual(self.environment.get_telemetry_value("t9"), 29.7)
        self.assertEqual(self.environment.get_telemetry_value("pm9"), 32)
        self.environment.set_actuator_state("f2", True)
        self.environment.set_actuator_state("f1", False)
        self.now = 10000
        self.assertEqual(self.environment.get_telemetry_value("t9"), 25.0)
        self.assertEqual(self.environment.get_telemetry_value("pm9"), 40)
        self.assertEqual(self.environment.get_telemetry_value("t1"), 30.0)
        for device in ("sm1", "sm2", "gl1", "gl2"):
            self.assertIs(self.environment.get_telemetry_value(device), False)
        self.environment.set_actuator_state("f2", False)
        self.now += 60
        self.assertEqual(self.environment.get_telemetry_value("t9"), 25.3)
        self.assertEqual(self.environment.get_telemetry_value("pm9"), 38)
        self.now += 10000
        self.assertEqual(self.environment.get_telemetry_value("t9"), 30.0)
        self.assertEqual(self.environment.get_telemetry_value("pm9"), 30)


class EnvironmentDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.registration = RegistrationClient(acknowledge=False, clock=lambda: self.now,
                                               fetch=Mock(return_value=snapshot("ac1")))
        self.registration.poll_once()
        with patch("devices.actuator.MqttConnection"):
            self.actuator = AirConditioner("ac1", registration=self.registration)
        self.environment = Environment(clock=lambda: self.now)
        self.sent = []
        def send(device_id, value, timeout):
            self.sent.append((device_id, value, timeout))
            self.environment.set_actuator_state(device_id, value)
            return {"result": "actuator_state_set"}
        self.delivery = EnvironmentDelivery(self.actuator, send=send)

    def test_failure_retry_latest_state_and_success_failure_transitions(self):
        self.delivery.deliver_once()
        self.assertEqual(self.actuator.environment_sync, "synced")
        original_send = self.delivery.send
        self.delivery.send = Mock(side_effect=OSError("offline"))
        self.assertFalse(self.delivery.deliver_once())
        self.assertEqual(self.actuator.environment_sync, "pending")
        self.actuator.set_status(True)
        self.actuator.set_status(False)
        self.actuator.set_status(True)
        self.delivery.send = original_send
        self.assertTrue(self.delivery.deliver_once())
        self.assertEqual(self.sent, [("ac1", False, 2), ("ac1", True, 2)])
        self.assertEqual(self.actuator.environment_sync, "synced")
        self.now = 30
        self.assertEqual(self.environment.get_telemetry_value("t1"), 29.7)

    def test_late_response_cannot_ack_aba_or_newer_value(self):
        self.actuator.set_status(True)
        def racing_send(*args):
            self.actuator.set_status(False)
            self.actuator.set_status(True)
            return {"result": "actuator_state_set"}
        self.delivery.send = racing_send
        self.delivery.deliver_once()
        self.assertEqual(self.actuator.environment_sync, "pending")
        self.delivery.send = Mock(return_value={"result": "actuator_state_set"})
        self.delivery.deliver_once()
        self.assertEqual(self.actuator.environment_sync, "synced")

    def test_expired_registration_stops_delivery_and_late_success_is_pending(self):
        self.delivery.deliver_once()
        self.now = 6
        self.delivery.deliver_once()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.actuator.environment_sync, "pending")
        self.registration.poll_once()
        def expires_during_send(*args):
            self.now += 6
            return {"result": "actuator_state_set"}
        self.delivery.send = expires_during_send
        self.delivery.deliver_once()
        self.assertEqual(self.actuator.environment_sync, "pending")

    def test_environment_and_actuator_restart_reconciliation(self):
        self.actuator.set_status(True)
        self.delivery.deliver_once()
        self.now = 60
        self.assertEqual(self.environment.get_telemetry_value("t1"), 29.4)
        self.environment = Environment(clock=lambda: self.now)
        self.assertEqual(self.environment.get_telemetry_value("t1"), 30.0)
        self.registration.poll_once()
        self.delivery.deliver_once()
        self.now += 30
        self.assertEqual(self.environment.get_telemetry_value("t1"), 29.7)
        with patch("devices.actuator.MqttConnection"):
            restarted = AirConditioner("ac1", registration=self.registration)
        self.registration.poll_once()
        self.delivery.actuator = restarted
        self.delivery.deliver_once()
        self.now += 30
        self.assertEqual(self.environment.get_telemetry_value("t1"), 30.0)

    def test_worker_period_and_bounded_stop(self):
        event = Mock()
        event.is_set.side_effect = [False, False, True]
        self.delivery._stop = event
        self.delivery.clock = Mock(side_effect=[0, 0.5, 2, 4])
        self.delivery._run()
        self.assertEqual([call.args[0] for call in event.wait.call_args_list], [1.5, 0])
        self.assertEqual(len(self.sent), 2)
        self.delivery._thread = Mock()
        self.delivery.stop()
        self.delivery._thread.join.assert_called_once_with(timeout=3)

    def test_real_http_adapter_exact_body_and_boundary_validation(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.environment))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            delivery = EnvironmentDelivery(self.actuator, base_url=base)
            self.actuator.set_status(True)
            self.assertTrue(delivery.deliver_once())
            self.assertEqual(self.actuator.environment_sync, "synced")
            for body in ({"value": 1}, {"value": False, "extra": 1}):
                request = Request(base + "/actuators/ac1", data=json.dumps(body).encode(), method="PUT")
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=2)
                self.assertEqual(error.exception.code, 400)
            self.now = 30
            self.assertEqual(self.environment.get_telemetry_value("t1"), 29.7)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
