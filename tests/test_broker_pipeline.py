"""Broker routing and ingestion contracts without running MQTT or PostgreSQL."""

import json
import os
from pathlib import Path
from queue import Queue
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingestion"))

from gateway.gateway import Gateway
from event_transformer import EventTransformer
from subscriber import Subscriber
from worker import Worker


def message(topic, payload):
    return SimpleNamespace(topic=topic, payload=json.dumps(payload).encode())


class MemoryStore:
    """Implement the storage boundary, including event-ID deduplication."""

    def __init__(self):
        self.events = {}
        self.stages = []

    def record_stage(self, row):
        self.stages.append(row)

    def insert(self, event):
        if event.event_id in self.events:
            return False
        self.events[event.event_id] = event
        return True

    # S09 storage boundary (raw rows, then typed rows from s09_process).
    def s09_accept_raw(self, raw, topic):
        raws = self.__dict__.setdefault("s09_raw", {})
        if raw["event_id"] in raws:
            self.__dict__.setdefault("s09_duplicates", []).append(raw["event_id"])
            return False
        raws[raw["event_id"]] = (raw, topic)
        return True

    def s09_record_rejection(self, event_id, run_id, device_id, reason):
        self.__dict__.setdefault("s09_rejections", []).append((event_id, reason))

    def s09_process(self, event_id):
        self.__dict__.setdefault("s09_sql", {})[event_id] = self.s09_raw[event_id][0]
        return "processed"


class BrokerPipelineTests(unittest.TestCase):
    def setUp(self):
        self.connections = []

        def connection(*args, **kwargs):
            mqtt = Mock()
            mqtt.client.publish.return_value = SimpleNamespace(rc=0)
            self.connections.append((args, kwargs, mqtt))
            return mqtt

        self.factory = patch("gateway.gateway.MqttConnection", side_effect=connection)
        self.factory.start()
        self.addCleanup(self.factory.stop)
        with patch.dict(os.environ, {}, clear=True):
            registration = Mock()
            registration.admits.side_effect = lambda device_id: device_id in {"t1", "sm1", "ac1"}
            self.gateway = Gateway("gw", registration=registration)
        self.private = self.gateway.private_mqtt.client
        self.public = self.gateway.public_mqtt.client
        self.reading = {"sensor_id": "t1", "value": 25, "unit": "C", "timestamp": 1793635200}

    def send_reading(self, payload=None, topic="my-house/gw/t1/temperature"):
        self.gateway._on_private_message(self.private, message(topic, self.reading if payload is None else payload))

    def envelope(self):
        return json.loads(self.public.publish.call_args.args[1])

    def test_distinct_connections_and_subscriptions(self):
        self.assertEqual([row[0][0] for row in self.connections], ["gw-private", "s09-local-gateway"])
        self.assertEqual([row[1]["host"] for row in self.connections], ["localhost", "public-broker"])
        self.gateway._on_private_connect(self.private)
        self.gateway._on_public_connect(self.public)
        private_topics = {call.args[0] for call in self.private.subscribe.call_args_list}
        self.assertEqual(private_topics, {f"my-house/gw/+/{metric}" for metric in ("temperature", "pm25", "smoke", "leak", "tank", "status")})
        self.assertEqual([call.args[0] for call in self.public.subscribe.call_args_list],
                         ["my-house/gw/in", "128-354/s09/local/command/+"])
        self.gateway.start()
        self.gateway.stop()
        for _, _, mqtt in self.connections:
            mqtt.start.assert_called_once()
            mqtt.stop.assert_called_once()

    def test_valid_reading_publishes_once_on_public_broker(self):
        self.send_reading()
        self.private.publish.assert_not_called()
        self.public.publish.assert_called_once()
        self.assertEqual(self.public.publish.call_args.args[0], "my-house/gw/out")
        self.assertEqual(self.public.publish.call_args.kwargs, {"qos": 1})
        envelope = self.envelope()
        UUID(envelope["event_id"])
        self.assertEqual({key: value for key, value in envelope.items() if key != "event_id"},
                         {"type": "telemetry", "device_id": "t1", "metric": "temperature",
                          "value": 25, "unit": "C", "timestamp": self.reading["timestamp"]})

    def test_new_message_has_new_id_but_republishing_envelope_keeps_id(self):
        self.send_reading()
        first = self.envelope()
        self.send_reading()
        self.assertNotEqual(first["event_id"], self.envelope()["event_id"])
        self.gateway._send(first)
        self.assertEqual(first, self.envelope())

    def test_invalid_sensor_messages_do_not_cross_broker_boundary(self):
        for payload in (None, [], {**self.reading, "value": True},
                        {**self.reading, "sensor_id": "t2"}, {**self.reading, "extra": 1}):
            with self.subTest(payload=payload):
                self.gateway._on_private_message(self.private, message("my-house/gw/t1/temperature", payload))
        self.send_reading(topic="my-house/gw/unknown/temperature")
        self.gateway._on_private_message(self.private, SimpleNamespace(topic="my-house/gw/t1/temperature", payload=b"invalid-json"))
        self.public.publish.assert_not_called()

    def test_commands_only_enter_via_public_client_and_publish_privately(self):
        command = message("my-house/gw/in", {"device_id": "ac1", "command": "set_power", "value": True})
        self.gateway._on_private_message(self.private, command)
        self.private.publish.assert_not_called()
        self.gateway._on_public_message(self.public, command)
        self.private.publish.assert_called_once_with("my-house/gw/ac1/command", json.dumps({"command": "set_power", "value": True}), qos=1)
        self.assertEqual(self.envelope()["type"], "command_sent")
        self.public.publish.reset_mock()
        self.gateway._on_public_message(self.public, message("my-house/gw/t1/temperature", self.reading))
        self.public.publish.assert_not_called()

    def test_invalid_command_is_reported_publicly_without_private_publication(self):
        self.gateway._on_public_message(self.public, message("my-house/gw/in", {"device_id": "unknown", "command": "set_power", "value": True}))
        self.private.publish.assert_not_called()
        self.assertEqual(self.envelope()["type"], "error")

    def test_status_and_retained_snapshot_publish_publicly(self):
        self.gateway._on_private_message(self.private, message("my-house/gw/ac1/status", False))
        self.private.publish.assert_not_called()
        calls = self.public.publish.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(json.loads(calls[0].args[1]), {"type": "status", "device_id": "ac1", "value": False})
        self.assertEqual(json.loads(calls[1].args[1]), {"type": "status_snapshot", "values": {"ac1": False}})
        self.assertEqual(calls[1].kwargs, {"qos": 1, "retain": True})

    def test_public_envelope_flows_through_ingestion_and_duplicate_storage_boundary(self):
        self.send_reading()
        envelope = self.envelope()
        queue, store, transformer = Queue(), MemoryStore(), EventTransformer()
        subscriber = Subscriber("public-broker", 1883, queue, store, transformer, 1, 1)
        worker = Worker(queue, store, transformer)
        for _ in range(2):
            subscriber.on_message(None, None, message("my-house/gw/out", envelope))
            raw, trace = queue.get_nowait()
            worker.process(raw, trace)
            queue.task_done()
        self.assertEqual(len(store.events), 1)
        event = store.events[UUID(envelope["event_id"])]
        self.assertEqual(event.raw_event, envelope)
        self.assertEqual(str(event.numeric_value), "25")
        self.assertEqual([row["stage"] for row in store.stages if row["stage"].startswith("database_")],
                         ["database_write_started", "database_inserted", "database_write_started", "database_duplicate"])
        stages_before_control = len(store.stages)
        for kind in ("status", "status_snapshot", "command_sent", "error"):
            subscriber.on_message(None, None, message("my-house/gw/out", {"type": kind}))
        self.assertTrue(queue.empty())
        self.assertEqual(len(store.stages), stages_before_control)

    def test_false_telemetry_is_stored_and_malformed_envelope_is_rejected(self):
        self.send_reading({"sensor_id": "sm1", "value": False, "timestamp": self.reading["timestamp"]},
                          topic="my-house/gw/sm1/smoke")
        envelope = self.envelope()
        queue, store, transformer = Queue(), MemoryStore(), EventTransformer()
        subscriber = Subscriber("public-broker", 1883, queue, store, transformer, 1, 1)
        subscriber.on_message(None, None, message("my-house/gw/out", envelope))
        raw, trace = queue.get_nowait()
        Worker(queue, store, transformer).process(raw, trace)
        event = store.events[UUID(envelope["event_id"])]
        self.assertIs(event.boolean_value, False)
        self.assertIsNone(event.numeric_value)
        subscriber.on_message(None, None, message("my-house/gw/out", {**envelope, "event_id": "invalid"}))
        self.assertTrue(queue.empty())
        self.assertEqual(store.stages[-1]["stage"], "message_rejected")
        self.assertEqual(len(store.events), 1)


class S09GatewayTests(BrokerPipelineTests):
    """US-01 (Sai): the Gateway relays TANK-01 envelopes to the scoped topic."""

    def setUp(self):
        super().setUp()
        self.gateway.registration.admits.side_effect = lambda device_id: True
        self.tank = {"event_id": "s09-trace-01", "run_id": "local", "device_id": "TANK-01",
                     "timestamp": "2026-11-25T12:01:00Z", "value": 900, "unit": "L",
                     "sensor_field": "tank_level"}

    def test_s09_envelope_is_forwarded_unchanged_with_event_id(self):
        self.send_reading(self.tank, topic="my-house/gw/TANK-01/tank")
        topic, body = self.public.publish.call_args.args[:2]
        self.assertEqual(topic, "128-354/s09/local/telemetry/TANK-01")
        self.assertEqual(json.loads(body), self.tank)
        self.assertEqual(self.public.publish.call_args.kwargs["qos"], 1)

    def test_s09_wrong_run_or_identity_is_dropped(self):
        for payload in ({**self.tank, "run_id": "other-run"}, {**self.tank, "device_id": "t1"},
                        {k: v for k, v in self.tank.items() if k != "event_id"}):
            with self.subTest(payload=payload):
                self.public.publish.reset_mock()
                self.send_reading(payload, topic="my-house/gw/TANK-01/tank")
                self.public.publish.assert_not_called()

    def s09_command(self, **changes):
        command = {"event_id": "11111111-1111-4111-8111-111111111111",
                   "command_id": "11111111-1111-4111-8111-111111111111", "run_id": "local",
                   "device_id": "TANK-01", "command": "close inlet", "role": "operator",
                   "issued_at": "2026-12-16T10:00:00Z", **changes}
        self.gateway._on_public_message(self.public, message("128-354/s09/local/command/TANK-01", command))

    def test_s09_command_reaches_the_mapped_actuator(self):
        for name, actuator, value in (("close inlet", "INLET-01", True), ("cool", "COOL-01", True),
                                      ("increase pump speed", "PUMP-01", True),
                                      ("close safety valve", "SAFETY-01", True)):
            with self.subTest(command=name):
                self.s09_command(command=name)
                topic, body = self.private.publish.call_args.args[:2]
                self.assertEqual(topic, f"my-house/gw/{actuator}/command")
                self.assertEqual(json.loads(body), {"command": "set_power", "value": value,
                                                    "command_id": "11111111-1111-4111-8111-111111111111"})

    def test_s09_bad_command_is_rejected_on_the_state_topic(self):
        for changes in ({"role": "viewer"}, {"command": "open everything"}, {"run_id": "other"},
                        {"event_id": "22222222-2222-4222-8222-222222222222"}):
            with self.subTest(changes=changes):
                self.private.publish.reset_mock()
                self.s09_command(**changes)
                self.private.publish.assert_not_called()
                topic, body = self.public.publish.call_args.args[:2]
                self.assertEqual(topic, "128-354/s09/local/state/TANK-01")
                self.assertEqual(json.loads(body)["type"], "command_rejected")

    def test_s09_actuator_report_becomes_tank_state_with_command_id(self):
        report = {"value": True, "report_id": "33333333-3333-4333-8333-333333333333",
                  "session_id": "44444444-4444-4444-8444-444444444444", "sequence": 2,
                  "command_id": "11111111-1111-4111-8111-111111111111", "environment_sync": "synced"}
        self.send_reading(report, topic="my-house/gw/INLET-01/status")
        topic, body = self.public.publish.call_args.args[:2]
        state = json.loads(body)
        self.assertEqual(topic, "128-354/s09/local/state/TANK-01")
        self.assertEqual((state["type"], state["actuator_id"], state["state"], state["command_id"], state["event_id"]),
                         ("state", "INLET-01", "closed", report["command_id"], report["report_id"]))
        self.assertEqual(state["effect"], "tank level cannot increase")

    def test_s09_malformed_json_is_logged_where_it_failed(self):
        with self.assertLogs("gateway.gateway", level="WARNING") as logs:
            self.gateway._on_private_message(self.private, SimpleNamespace(
                topic="my-house/gw/TANK-01/tank", payload=b'{"event_id": "s09-bad-02", "value": bad}'))
        self.assertIn("rejected_at_gateway", logs.output[0])
        self.public.publish.assert_not_called()

    def test_s09_unregistered_tank_is_dropped(self):
        self.gateway.registration.admits.side_effect = lambda device_id: False
        self.send_reading(self.tank, topic="my-house/gw/TANK-01/tank")
        self.public.publish.assert_not_called()


class S09IngestionTests(unittest.TestCase):
    """US-01 (Zay): scoped subscription, validation, raw row then SQL row."""

    TOPIC = "128-354/s09/local/telemetry/TANK-01"

    def setUp(self):
        with patch.dict(os.environ, {}, clear=True):
            self.queue, self.store, self.transformer = Queue(), MemoryStore(), EventTransformer()
            self.subscriber = Subscriber("public-broker", 1883, self.queue, self.store, self.transformer, 1, 1)
        self.event = {"event_id": "s09-trace-01", "run_id": "local", "device_id": "TANK-01",
                      "timestamp": "2026-11-25T12:01:00Z", "value": 900, "unit": "L",
                      "sensor_field": "tank_level"}

    def deliver(self, payload, topic=TOPIC):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.subscriber.on_message(None, None, SimpleNamespace(topic=topic, payload=body))
        worker = Worker(self.queue, self.store, self.transformer)
        while not self.queue.empty():
            item = self.queue.get_nowait()
            worker.process_s09(item[1], item[2])

    def test_subscribes_to_scoped_telemetry_with_s09_client_id(self):
        client = Mock()
        self.subscriber.on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
        topics = [call.args[0] for call in client.subscribe.call_args_list]
        self.assertIn("128-354/s09/local/telemetry/+", topics)

    def test_valid_reading_gets_one_raw_and_one_sql_row(self):
        self.deliver(self.event)
        self.assertEqual(self.store.s09_raw["s09-trace-01"], (self.event, self.TOPIC))
        self.assertIn("s09-trace-01", self.store.s09_sql)

    def test_invalid_envelopes_get_no_rows(self):
        cases = [
            {**self.event, "value": "bad"},
            {**self.event, "value": True},
            {**self.event, "unit": "kPa"},
            {**self.event, "sensor_field": "colour"},
            {**self.event, "run_id": "other"},
            {**self.event, "timestamp": 1793635200},
            {k: v for k, v in self.event.items() if k != "value"},
            b'{"event_id": "s09-nan", "value": NaN}',
            b"not json",
        ]
        for payload in cases:
            with self.subTest(payload=payload), self.assertLogs(level="WARNING") as logs:
                self.deliver(payload)
                self.assertIn('"rejected"', logs.output[0])
        self.assertEqual(getattr(self.store, "s09_raw", {}), {})
        self.assertEqual(len(self.store.s09_rejections), len(cases))

    def test_f01_same_event_twice_gives_one_raw_and_one_sql_row(self):
        from sensors.main import fixture_payload, load_fixtures
        _, payload = fixture_payload(load_fixtures(), "S09-C23")
        processed = []
        original = self.store.s09_process
        self.store.s09_process = lambda event_id: processed.append(event_id) or original(event_id)
        self.deliver(payload)
        with self.assertLogs(level="WARNING") as logs:
            self.deliver(payload)
        self.assertIn('"duplicate"', logs.output[0])
        self.assertEqual((list(self.store.s09_raw), processed, self.store.s09_duplicates),
                         (["s09-failure-01"], ["s09-failure-01"], ["s09-failure-01"]))

    def test_f02_write_failure_keeps_raw_and_does_not_retry(self):
        from sensors.main import fixture_payload, load_fixtures
        _, payload = fixture_payload(load_fixtures(), "S09-C24")
        calls = []

        def failing(event_id):
            calls.append(event_id)
            raise RuntimeError("injected SQL write failure")
        self.store.s09_process = failing
        with self.assertLogs(level="ERROR") as logs:
            self.deliver(payload)
        self.assertIn("missed unless explicitly replayed", logs.output[0])
        self.assertIn("s09-failure-02", self.store.s09_raw)
        self.assertEqual(calls, ["s09-failure-02"])  # exactly one attempt, no retry

    def test_f03_out_of_range_numbers_are_rejected_with_reason(self):
        from sensors.main import fixture_payload, load_fixtures
        _, payload = fixture_payload(load_fixtures(), "S09-C25")
        for value, reason in ((-1, "tank_level must be between 0 and 1000 L"),
                              (1000.1, "tank_level must be between 0 and 1000 L"),
                              ("900", "value must be a finite number")):
            with self.subTest(value=value), self.assertLogs(level="WARNING"):
                self.deliver({**payload, "value": value})
            self.assertEqual(self.store.s09_rejections[-1], ("s09-failure-03", reason))
        self.assertEqual(getattr(self.store, "s09_raw", {}), {})
        self.deliver({**payload, "value": 1000})  # upper boundary itself is valid
        self.assertIn("s09-failure-03", self.store.s09_raw)

    def test_us06_x21_rejection_reason_is_recorded_without_rows(self):
        from sensors.main import fixture_payload, load_fixtures
        _, payload = fixture_payload(load_fixtures(), "S09-C21")
        with self.assertLogs(level="WARNING"):
            self.deliver(payload)
        self.assertEqual(self.store.s09_rejections, [("s09-bad-01", "value must be a finite number")])
        self.assertEqual(getattr(self.store, "s09_raw", {}), {})

    def test_us02_fixture_readings_and_interlock_are_accepted(self):
        from sensors.main import fixture_payload, load_fixtures
        cases = load_fixtures()
        for fixture in ("S09-X01", "S09-X02", "S09-X03", "S09-X04", "S09-X09"):
            with self.subTest(fixture=fixture):
                _, payload = fixture_payload(cases, fixture)
                self.deliver(payload)
                self.assertIn(payload["event_id"], self.store.s09_sql)
        with self.assertLogs(level="WARNING"):
            self.deliver({**payload, "event_id": "s09-x09-bad", "pressure_kpa": "310"})
        self.assertNotIn("s09-x09-bad", self.store.s09_raw)

    def test_us03_receipt_dispatch_and_balance_are_accepted(self):
        from sensors.main import fixture_payload, load_fixtures
        cases = load_fixtures()
        for fixture, kind in (("S09-X05", "receipt"), ("S09-X06", "balance"), ("S09-X07", "dispatch")):
            _, payload = fixture_payload(cases, fixture)
            self.assertEqual(self.transformer.validate_s09(payload, "TANK-01", "local"), kind)
        _, receipt = fixture_payload(cases, "S09-X05")
        for change in ({"volume_l": 0}, {"volume_l": "100"}, {"kind": "theft"}, {"transaction_id": "ACME-1"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.transformer.validate_s09({**receipt, **change}, "TANK-01", "local")
        _, dispatch = fixture_payload(cases, "S09-X07")
        with self.assertRaises(ValueError):
            self.transformer.validate_s09({k: v for k, v in dispatch.items() if k != "role"}, "TANK-01", "local")

    def test_us04_discrepancy_check_is_accepted(self):
        from sensors.main import fixture_payload, load_fixtures
        _, payload = fixture_payload(load_fixtures(), "S09-C08")
        self.assertEqual(self.transformer.validate_s09(payload, "TANK-01", "local"), "discrepancy")
        for change in ({"threshold_l": -1}, {"metered_volume_l": None}, {"transaction_id": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.transformer.validate_s09({**payload, **change}, "TANK-01", "local")

    def test_reading_on_another_device_topic_is_rejected(self):
        with self.assertLogs(level="WARNING"):
            self.deliver(self.event, topic="128-354/s09/local/telemetry/TANK-02")
        self.assertEqual(getattr(self.store, "s09_raw", {}), {})


if __name__ == "__main__":
    unittest.main()
