"""HTTP, correlation and transport lifecycle checks without real brokers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace
import unittest
import psycopg
from unittest.mock import Mock
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))

from fastapi.testclient import TestClient
from app.application import Application
from app.data.actuator_mqtt import ActuatorMqtt
from app.entities.actuator import ActuatorError
from app.services.actuator_service import ActuatorService


class Transport:
    def __init__(self):
        self.connected = True
        self.published = []
        self.result = True
        self.on_publish = lambda payload: None
        self.starts = self.stops = 0

    def start(self, status, reconnect):
        self.starts += 1
        self.status, self.reconnect = status, reconnect

    def stop(self):
        self.stops += 1

    def publish(self, payload, timeout):
        self.published.append((payload, timeout))
        self.on_publish(payload)
        return self.result and self.connected


class ActuatorApiTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.registration = Mock()
        self.rows = [{"device_id": "ac1", "kind": "actuator", "activation": "active"},
                     {"device_id": "t1", "kind": "sensor", "activation": "active"}]
        self.registration.registrations.side_effect = lambda: {"registrations": self.rows}
        self.transport = Transport()
        self.service = ActuatorService(self.registration, self.transport, clock=lambda: self.now,
                                       utcnow=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.client = TestClient(Application(repository=Mock(), registration_service=self.registration,
                                            actuator_service=self.service).app)
        self.session = str(uuid4())

    def report(self, value=False, sequence=1, command_id=None, **changes):
        report = dict(type="status", device_id="ac1", value=value, sequence=sequence,
                      report_id=str(uuid4()), session_id=self.session, command_id=command_id,
                      environment_sync="synced")
        report.update(changes)
        return report

    def state(self):
        return self.service.actuators()["actuators"][0]

    def test_http_exact_bool_validation_unknown_sensor_and_unregistered(self):
        for body in ({}, {"command": "set_power", "value": 0},
                     {"command": "set_power", "value": "true"},
                     {"command": "other", "value": False},
                     {"command": "set_power", "value": False, "command_id": str(uuid4())}):
            self.assertEqual(self.client.post("/api/v1/actuators/ac1/commands", json=body).status_code, 400)
        for device, status in (("missing", 404), ("t1", 400), ("ac2", 409)):
            self.assertEqual(self.client.post(f"/api/v1/actuators/{device}/commands",
                json={"command": "set_power", "value": False}).status_code, status)
        self.assertEqual(self.transport.published, [])

    def test_activation_required_and_db_failure_is_not_success(self):
        for activation in ("pending", "unavailable"):
            self.rows[0]["activation"] = activation
            self.assertEqual(self.client.post("/api/v1/actuators/ac1/commands",
                json={"command": "set_power", "value": True}).status_code, 503)
        self.assertEqual(self.transport.published, [])
        self.registration.registrations.side_effect = psycopg.OperationalError("outage")
        self.assertEqual(self.client.post("/api/v1/actuators/ac1/commands",
            json={"command": "set_power", "value": True}).status_code, 503)
        self.assertEqual(self.transport.published, [])

    def test_http_publication_pending_then_correlated_false_observed(self):
        response = self.client.post("/api/v1/actuators/ac1/commands", json={"command": "set_power", "value": False})
        self.assertEqual(response.status_code, 202)
        command_id = response.json()["command_id"]
        payload, timeout = self.transport.published[0]
        self.assertEqual(payload, dict(device_id="ac1", command="set_power", value=False, command_id=command_id))
        self.assertEqual(timeout, 2)
        self.assertEqual(self.state()["observed"]["state"], "unknown")
        self.service.receive(self.report(False, command_id=command_id))
        state = self.client.get("/api/v1/actuators").json()["actuators"][0]
        self.assertEqual(state["command"]["state"], "observed")
        self.assertIs(state["observed"]["value"], False)
        self.assertEqual(state["observed"]["environment_sync"], "synced")
        self.assertEqual(datetime.fromisoformat(state["command"]["requested_at"]).utcoffset().total_seconds(), 0)

    def test_same_value_heartbeat_wrong_id_wrong_value_never_confirm(self):
        command_id = self.service.command("ac1", {"command": "set_power", "value": True})["command_id"]
        reports = [self.report(True), self.report(True, 2, str(uuid4())),
                   self.report(False, 3, command_id), {"type": "status", "device_id": "ac1", "value": True}]
        for report in reports:
            self.service.receive(report)
            self.assertEqual(self.state()["command"]["state"], "pending")

    def test_status_can_win_race_with_publication_ack(self):
        self.transport.on_publish = lambda payload: self.service.receive(self.report(True, command_id=payload["command_id"]))
        response = self.service.command("ac1", {"command": "set_power", "value": True})
        self.assertEqual(response["state"], "pending")
        self.assertEqual(self.state()["command"]["state"], "observed")

    def test_live_confirmation_survives_later_publication_ack_failure(self):
        self.transport.on_publish = lambda payload: self.service.receive(self.report(True, command_id=payload["command_id"]))
        self.transport.result = False
        response = self.client.post("/api/v1/actuators/ac1/commands", json={"command": "set_power", "value": True})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.state()["command"]["state"], "observed")
        self.assertIs(self.state()["observed"]["value"], True)

    def test_retired_session_cannot_restore_freshness_or_confirm_command(self):
        self.service.receive(self.report(True, sequence=10))
        new_session = str(uuid4())
        self.service.receive(self.report(False, session_id=new_session))
        command_id = self.service.command("ac1", {"command": "set_power", "value": True})["command_id"]
        self.now += 5
        self.service.receive(self.report(True, sequence=11, command_id=command_id))
        self.assertEqual(self.state()["command"]["state"], "pending")
        self.assertIs(self.state()["observed"]["value"], False)
        self.now += 10
        self.service.receive(self.report(True, sequence=12, command_id=command_id))
        self.assertEqual(self.state()["observed"]["state"], "stale")
        self.assertIs(self.state()["observed"]["value"], False)
        self.assertEqual(self.state()["command"]["state"], "timed_out")
        self.service.receive(self.report(False, sequence=2, session_id=new_session))
        self.assertEqual(self.state()["observed"]["state"], "fresh")

    def test_report_history_is_bounded_and_recent_duplicates_stay_rejected(self):
        for sequence in range(1, self.service.REPORT_HISTORY_LIMIT + 25):
            latest = self.report(False, sequence=sequence)
            self.service.receive(latest)
        history, reports = self.service._reports["ac1"]
        self.assertEqual(len(history), self.service.REPORT_HISTORY_LIMIT)
        self.assertEqual(len(reports), self.service.REPORT_HISTORY_LIMIT)
        self.now += 15
        self.service.receive(latest)
        self.assertEqual(self.state()["observed"]["state"], "stale")

    def test_one_inflight_request_even_while_publish_waits(self):
        entered, release = Event(), Event()

        def publish(payload):
            entered.set()
            self.assertTrue(release.wait(3))

        self.transport.on_publish = publish
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.service.command, "ac1", {"command": "set_power", "value": True})
            self.assertTrue(entered.wait(3))
            with self.assertRaises(ActuatorError) as error:
                self.service.command("ac1", {"command": "set_power", "value": False})
            self.assertEqual(error.exception.code, "command_pending")
            release.set()
            pending.result()

    def test_publication_failure_is_503_and_visible_and_retryable(self):
        self.transport.result = False
        response = self.client.post("/api/v1/actuators/ac1/commands", json={"command": "set_power", "value": True})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "publication_failed")
        self.assertEqual(self.state()["command"]["state"], "publication_failed")
        self.transport.result = True
        self.service.command("ac1", {"command": "set_power", "value": True})
        self.assertEqual(self.state()["command"]["state"], "pending")

    def test_pending_ten_seconds_then_timeout_late_status_cannot_confirm(self):
        command = self.service.command("ac1", {"command": "set_power", "value": True})
        self.now += 10
        self.service.receive(self.report(True, command_id=command["command_id"]))
        self.assertEqual(self.state()["command"]["state"], "timed_out")
        self.service.command("ac1", {"command": "set_power", "value": True})
        self.assertEqual(self.state()["command"]["state"], "pending")

    def test_duplicates_and_old_sequence_do_not_refresh_observed_or_confirm(self):
        report = self.report(False)
        self.service.receive(report)
        self.now += 14
        self.service.receive(report)
        self.service.receive(self.report(True, sequence=1))
        self.now += 1
        self.assertEqual(self.state()["observed"]["state"], "stale")
        self.assertIs(self.state()["observed"]["value"], False)
        self.service.receive(self.report(True, sequence=2, environment_sync="pending"))
        self.assertEqual(self.state()["observed"]["state"], "fresh")
        self.assertEqual(self.state()["observed"]["environment_sync"], "pending")

    def test_disconnect_reconnect_needs_new_live_report_and_restart_is_unknown(self):
        report = self.report(True)
        self.service.receive(report)
        self.transport.connected = False
        self.assertEqual(self.state()["observed"]["state"], "stale")
        self.transport.connected = True
        self.service.reconnected()
        self.assertEqual(self.state()["observed"]["state"], "stale")
        self.service.receive(report)
        self.assertEqual(self.state()["observed"]["state"], "stale")
        self.service.receive(self.report(True, sequence=2))
        self.assertEqual(self.state()["observed"]["state"], "fresh")
        restarted = ActuatorService(self.registration, self.transport)
        self.assertEqual(restarted.actuators()["actuators"][0]["observed"]["state"], "unknown")

    def test_invalid_status_and_unregistered_status_have_no_effect(self):
        for report in (self.report(value=1), self.report(sequence=True), self.report(extra=True),
                       self.report(command_id="bad"), self.report(device_id="t1")):
            with self.assertRaises(ValueError):
                self.service.receive(report)
        self.service.receive(self.report(device_id="ac2"))
        self.assertEqual(self.state()["observed"]["state"], "unknown")

    def test_lifespan_starts_and_stops_transport(self):
        with self.client:
            self.assertEqual(self.transport.starts, 1)
            self.assertEqual(self.transport.stops, 0)
        self.assertEqual(self.transport.stops, 1)


class ActuatorMqttTests(unittest.TestCase):
    def setUp(self):
        self.connection = Mock()
        self.connection.connected = Event()
        self.connection.connected.set()
        self.factory = Mock(return_value=self.connection)
        self.adapter = ActuatorMqtt(self.factory)
        self.status, self.reconnect = Mock(), Mock()
        self.adapter.start(self.status, self.reconnect)

    def message(self, payload, retain=False, topic="my-house/gw/out"):
        return SimpleNamespace(payload=json.dumps(payload).encode(), retain=retain, topic=topic)

    def test_public_only_lifecycle_and_resubscription(self):
        self.assertEqual(self.factory.call_args.kwargs["host"], "public-broker")
        self.connection.start.assert_called_once()
        for _ in range(2):
            self.adapter._on_connect(self.connection.client)
        self.assertEqual(self.reconnect.call_count, 2)
        self.connection.client.subscribe.assert_any_call("my-house/gw/out", qos=1)
        self.adapter.stop()
        self.connection.stop.assert_called_once()

    def test_retained_snapshot_control_telemetry_wrong_topic_are_ignored(self):
        self.adapter._on_message(None, self.message({"type": "status"}, retain=True))
        for kind in ("status_snapshot", "command_sent", "error", "telemetry"):
            self.adapter._on_message(None, self.message({"type": kind}))
        self.adapter._on_message(None, self.message({"type": "status"}, topic="my-house/gw/ac1/status"))
        self.status.assert_not_called()
        self.adapter._on_message(None, self.message({"type": "status", "value": False}))
        self.status.assert_called_once_with({"type": "status", "value": False})

    def test_publish_wait_is_bounded_and_rc_timeout_disconnect_visible(self):
        result = self.connection.client.publish.return_value
        result.rc = 0
        result.is_published.return_value = True
        self.assertTrue(self.adapter.publish({"value": False}, timeout=2))
        result.wait_for_publish.assert_called_once_with(timeout=2)
        self.connection.client.publish.assert_called_once_with("my-house/gw/in", '{"value": false}', qos=1, retain=False)
        result.is_published.return_value = False
        self.assertFalse(self.adapter.publish({}, timeout=2))
        result.rc = 4
        result.wait_for_publish.reset_mock()
        self.assertFalse(self.adapter.publish({}, timeout=2))
        result.wait_for_publish.assert_not_called()
        self.connection.connected.clear()
        self.assertFalse(self.adapter.publish({}, timeout=2))


class S09CommandServiceTests(unittest.TestCase):
    """US-02 (Aung): operator-only TANK-01 commands and correlated reports."""

    TOKEN = "synthetic-operator-token-for-tests"

    def setUp(self):
        self.now = 100.0
        self.registration = Mock()
        self.rows = [{"device_id": device, "kind": "actuator", "activation": "active"}
                     for device in ("COOL-01", "INLET-01", "PUMP-01", "SAFETY-01")]
        self.registration.registrations.side_effect = lambda: {"registrations": self.rows}
        self.transport = Transport()
        self.transport.s09_published = []
        self.transport.on_s09_rejected = None
        self.transport.publish_s09 = lambda payload, timeout: self.transport.s09_published.append(payload) or True
        from app.demo_identity import S09OperatorIdentity
        self.service = ActuatorService(self.registration, self.transport, clock=lambda: self.now,
                                       utcnow=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
                                       operators=S09OperatorIdentity(self.TOKEN))
        self.auth = [f"Bearer {self.TOKEN}"]

    def command(self, name="close inlet", auth=None):
        return self.service.s09_command(self.auth if auth is None else auth, {"device_id": "TANK-01", "command": name})

    def test_operator_command_is_published_on_the_scoped_topic_shape(self):
        result = self.command()
        self.assertEqual((result["state"], result["actuator_id"], result["requested_state"]), ("pending", "INLET-01", "closed"))
        sent = self.transport.s09_published[0]
        self.assertEqual(sent, {"event_id": result["command_id"], "command_id": result["command_id"], "run_id": "local",
                                "device_id": "TANK-01", "command": "close inlet", "role": "operator",
                                "issued_at": "2026-01-01T00:00:00Z"})
        self.assertEqual(self.transport.published, [])

    def test_missing_wrong_or_unconfigured_token_is_refused(self):
        for auth in ([], ["Bearer wrong"], [f"Basic {self.TOKEN}"], [f"Bearer {self.TOKEN}"] * 2):
            with self.subTest(auth=auth), self.assertRaises(ActuatorError) as raised:
                self.command(auth=auth)
            self.assertEqual(raised.exception.status, 401)
        from app.demo_identity import S09OperatorIdentity
        self.service.operators = S09OperatorIdentity("")
        with self.assertRaises(ActuatorError) as raised:
            self.command()
        self.assertEqual(raised.exception.status, 503)
        self.assertEqual(self.transport.s09_published, [])

    def test_unknown_command_and_home_route_for_safety_actuator_are_refused(self):
        with self.assertRaises(ActuatorError) as raised:
            self.command("open everything")
        self.assertEqual(raised.exception.status, 400)
        with self.assertRaises(ActuatorError) as raised:
            self.service.command("INLET-01", {"command": "set_power", "value": True})
        self.assertEqual(raised.exception.status, 403)

    def test_us05_audit_before_publish_report_and_result(self):
        audit = Mock()
        self.service.audit = audit
        result = self.command()
        record = audit.s09_audit_command.call_args.args[0]
        self.assertEqual((record["command_id"], record["actuator_id"], record["requested_state"], record["role"]),
                         (result["command_id"], "INLET-01", "closed", "operator"))
        report_id = str(uuid4())
        self.service.receive(dict(type="status", device_id="INLET-01", value=True, sequence=1, report_id=report_id,
                                  session_id=str(uuid4()), command_id=result["command_id"], environment_sync="synced"))
        audit.s09_audit_outcome.assert_called_once_with(result["command_id"], "observed", "closed", report_id)
        audit.s09_command.return_value = dict(run_id="local", actuator_id="INLET-01", requested_state="closed",
                                              reported_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        audit.s09_reading_after.return_value = {"numeric_value": 900}
        view = self.service.s09_command_result(result["command_id"])
        self.assertEqual((view["live_state"], view["expected_effect"], view["process_field"]),
                         ("observed", "tank level cannot increase", "tank_level"))
        with self.assertRaises(ActuatorError):
            self.service.s09_command_result("not-a-uuid")

    def test_us05_no_audit_means_no_command(self):
        audit = Mock()
        audit.s09_audit_command.side_effect = RuntimeError("database down")
        self.service.audit = audit
        with self.assertRaises(ActuatorError) as raised:
            self.command()
        self.assertEqual(raised.exception.status, 503)
        self.assertEqual(self.transport.s09_published, [])

    def test_matching_report_marks_command_observed_and_rejection_stops_waiting(self):
        result = self.command()
        self.service.receive(dict(type="status", device_id="INLET-01", value=True, sequence=1,
                                  report_id=str(uuid4()), session_id=str(uuid4()),
                                  command_id=result["command_id"], environment_sync="synced"))
        inlet = next(a for a in self.service.actuators()["actuators"] if a["device_id"] == "INLET-01")
        self.assertEqual((inlet["command"]["state"], inlet["observed"]["value"]), ("observed", True))
        cool = self.command("cool")
        self.transport.on_s09_rejected({"type": "command_rejected", "command_id": cool["command_id"], "reason": "test"})
        state = next(a for a in self.service.actuators()["actuators"] if a["device_id"] == "COOL-01")
        self.assertEqual(state["command"]["state"], "rejected")


class S09ActuatorMqttTests(ActuatorMqttTests):
    """US-02 (Aung): backend publishes commands and reads state on S09 topics."""

    def test_s09_topics_and_client_id(self):
        self.assertEqual(self.factory.call_args.args[0], "s09-local-backend")
        self.adapter._on_connect(self.connection.client)
        self.connection.client.subscribe.assert_any_call("128-354/s09/local/state/+", qos=1)
        result = self.connection.client.publish.return_value
        result.rc, result.is_published.return_value = 0, True
        self.assertTrue(self.adapter.publish_s09({"command": "cool"}, timeout=2))
        self.assertEqual(self.connection.client.publish.call_args.args[0], "128-354/s09/local/command/TANK-01")

    def test_s09_state_becomes_status_and_rejection_is_forwarded(self):
        state = {"type": "state", "actuator_id": "INLET-01", "value": True, "report_id": "r", "session_id": "s",
                 "sequence": 1, "command_id": "c", "environment_sync": "synced", "state": "closed"}
        self.adapter._on_message(None, self.message(state, topic="128-354/s09/local/state/TANK-01"))
        self.status.assert_called_once_with({"type": "status", "device_id": "INLET-01", "value": True, "report_id": "r",
                                             "session_id": "s", "sequence": 1, "command_id": "c",
                                             "environment_sync": "synced"})
        rejected = Mock()
        self.adapter.on_s09_rejected = rejected
        self.adapter._on_message(None, self.message({"type": "command_rejected", "command_id": "c"},
                                                    topic="128-354/s09/local/state/TANK-01"))
        rejected.assert_called_once()



class S09ReadOutageTests(unittest.TestCase):
    """F-04 (Aung): a SQL read outage is a safe 503; after recovery the same event reads."""

    def test_f04_safe_503_without_internal_details_then_same_event(self):
        repository = Mock()
        repository.s09_event.side_effect = psycopg.OperationalError(
            "connection to server at \"postgres\" (172.18.0.3) failed: password authentication failed")
        client = TestClient(Application(repository=repository, registration_service=Mock(),
                                        actuator_service=Mock()).app)
        response = client.get("/api/v1/s09/events/s09-failure-04")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": {"code": "service_unavailable",
                                                     "message": "Telemetry data is temporarily unavailable."}})
        for secret in ("172.18.0.3", "password", "postgres"):
            self.assertNotIn(secret, response.text)
        repository.s09_event.side_effect = None
        repository.s09_event.return_value = ({"event_id": "s09-failure-04"}, {"status": "inlet_closed"}, [])
        response = client.get("/api/v1/s09/events/s09-failure-04")
        self.assertEqual((response.status_code, response.json()["processed"]["status"]), (200, "inlet_closed"))


class S09TelemetryServiceTests(unittest.TestCase):
    """US-01/US-03 (Aung): S09 read and operator write use cases."""

    def setUp(self):
        from app.services.telemetry_service import TelemetryService
        self.repository = Mock()
        self.repository.s09_record.return_value = "TX-RECEIPT-02 records receipt 100 L"
        self.service = TelemetryService(self.repository)

    def test_event_lookup_validates_the_id(self):
        self.repository.s09_event.return_value = (None, None, [{"stage": "ingestion_validation",
                                                                "reason": "value must be a finite number"}])
        result = self.service.s09_event("s09-bad-01")
        self.assertEqual((result["raw"], result["processed"]), (None, None))
        self.assertEqual(result["rejections"][0]["reason"], "value must be a finite number")
        for bad in ("", "a b", "x" * 101, "../etc"):
            with self.assertRaises(ValueError):
                self.service.s09_event(bad)

    def test_alerts_count_and_transaction_filter(self):
        self.repository.s09_discrepancies.return_value = [{"alert": True, "status": "TX-01 discrepancy alert: 10 L > 5 L"}]
        result = self.service.s09_alerts("TX-01")
        self.assertEqual((result["alerts"], result["transaction_id"]), (1, "TX-01"))
        self.repository.s09_discrepancies.assert_called_with("local", "TX-01")
        with self.assertRaises(ValueError):
            self.service.s09_alerts("DROP TABLE")

    def test_operator_movement_gets_a_new_event_id_and_role(self):
        result = self.service.s09_record("operator", {"kind": "receipt", "transaction_id": "TX-RECEIPT-02", "volume_l": 100})
        record = self.repository.s09_record.call_args.args[0]
        self.assertEqual((record["event_id"], record["role"], record["device_id"], record["run_id"]),
                         (result["event_id"], "operator", "TANK-01", "local"))
        for bad in ({"kind": "receipt", "transaction_id": "TX-1", "volume_l": 0},
                    {"kind": "receipt", "transaction_id": "ACME-1", "volume_l": 1},
                    {"kind": "receipt", "transaction_id": "TX-1", "volume_l": True},
                    {"kind": "receipt", "transaction_id": "TX-1", "volume_l": 1, "role": "admin"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.service.s09_record("operator", bad)


if __name__ == "__main__":
    unittest.main()
