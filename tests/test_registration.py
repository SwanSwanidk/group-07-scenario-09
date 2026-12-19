"""Registration contracts; optional real PostgreSQL checks use a disposable schema.

Set REGISTRATION_TEST_DATABASE_URL only to an isolated test database for SQL checks.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
from threading import Event, RLock
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))

import psycopg
from psycopg import sql
from fastapi.testclient import TestClient
from app.application import Application
from app.data.registration_repository import RegistrationRepository
from app.entities.registration import RegistrationError, snapshot
from app.services.registration_service import RegistrationService
from configurations.device_registry import DEVICE_REGISTRY
from configurations.room_layout import ROOM_LAYOUT, validate_layout


class MemoryRegistrations:
    def __init__(self):
        self.rows = {}
        self.lock = RLock()
        self.upgrades = 0
        self.failed = False

    def ensure_schema(self):
        self.upgrades += 1

    def register(self, device_id):
        with self.lock:
            inserted = device_id not in self.rows
            self.rows.setdefault(device_id, dict(device_id=device_id, registered_at=datetime.now(timezone.utc)))
            return self.rows[device_id], inserted

    @contextmanager
    def locked_rows(self):
        with self.lock:
            if self.failed:
                raise psycopg.OperationalError("test outage")
            yield list(self.rows.values())


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.repository = MemoryRegistrations()
        self.now = 100.0
        self.service = RegistrationService(self.repository, clock=lambda: self.now)
        self.application = Application(repository=Mock(), registration_service=self.service)
        self.client = TestClient(self.application.app)

    def test_fresh_catalogue_and_layout_are_independent_of_registration(self):
        devices = self.client.get("/api/v1/devices/catalogue").json()["devices"]
        self.assertEqual(len(devices), 33)  # 28 home devices + TANK-01 + 4 S09 actuators
        self.assertEqual([d["device_id"] for d in devices], sorted(DEVICE_REGISTRY))
        validate_layout(DEVICE_REGISTRY)
        self.assertEqual(sum(map(len, ROOM_LAYOUT.values())), 33)
        self.assertEqual(next(d for d in devices if d["device_id"] == "ac1")["commands"], {"set_power": [False, True]})
        self.assertEqual(self.client.get("/api/v1/registrations").json(), {
            "registrations": [], "gateway": {"state": "unknown", "acknowledged_at": None, "revision": None}})
        self.assertEqual(self.client.get("/api/v1/registrations/snapshot").json(), snapshot([]))

    def test_invalid_writes_do_not_change_store(self):
        for payload in ({}, [], {"device_id": True}, {"device_id": 1},
                        {"device_id": "t1", "kind": "actuator"}):
            response = self.client.post("/api/v1/registrations", json=payload)
            self.assertEqual(response.status_code, 400, payload)
            self.assertEqual(response.json()["error"]["code"], "invalid_request")
        for device_id in ("T1", " t1", "missing"):
            response = self.client.post("/api/v1/registrations", json={"device_id": device_id})
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"]["code"], "unknown_device")
        self.assertEqual(self.repository.rows, {})

    def test_duplicate_preserves_timestamp_and_registration_survives_service_restart(self):
        first = self.client.post("/api/v1/registrations", json={"device_id": "t1"})
        duplicate = self.client.post("/api/v1/registrations", json={"device_id": "t1"})
        self.assertEqual((first.status_code, duplicate.status_code), (201, 200))
        self.assertEqual(duplicate.json()["result"], "already_registered")
        self.assertEqual(first.json()["registration"], duplicate.json()["registration"])
        self.assertEqual(RegistrationService(self.repository).registrations()["registrations"][0]["device_id"], "t1")

    def test_concurrent_duplicates_create_one_registration(self):
        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(lambda _: self.service.register({"device_id": "t1"}), range(40)))
        self.assertEqual(sum(status == 201 for status, _ in results), 1)
        self.assertEqual(len({result["registration"]["registered_at"] for _, result in results}), 1)

    def test_activation_matching_expiry_new_registration_and_restart(self):
        self.service.register({"device_id": "t1"})
        acknowledged = self.service.snapshot()
        self.assertEqual(self.service.acknowledge(acknowledged), {"result": "acknowledged"})
        self.assertEqual(self.service.registrations()["registrations"][0]["activation"], "active")
        self.now += 6
        expired = self.service.registrations()
        self.assertEqual(expired["gateway"]["state"], "unavailable")
        self.assertEqual(expired["registrations"][0]["activation"], "unavailable")
        self.service.acknowledge(acknowledged)
        self.service.register({"device_id": "ac1"})
        changed = self.service.registrations()
        self.assertEqual(changed["gateway"]["state"], "unavailable")
        self.assertEqual(changed["registrations"][0]["activation"], "pending")
        with self.assertRaises(RegistrationError) as error:
            self.service.acknowledge(acknowledged)
        self.assertEqual(error.exception.code, "snapshot_changed")
        self.service.acknowledge(self.service.snapshot())
        self.assertTrue(all(row["activation"] == "active" for row in self.service.registrations()["registrations"]))
        restarted = RegistrationService(self.repository).registrations()
        self.assertEqual(restarted["gateway"]["state"], "unknown")
        self.assertTrue(all(row["activation"] == "pending" for row in restarted["registrations"]))

    def test_activation_validates_ids_revision_order_and_exact_fields(self):
        for body in ({}, {"revision": "x", "device_ids": []},
                     {**snapshot(["t1"]), "extra": True},
                     {"revision": "0" * 64, "device_ids": ["t1", "t1"]},
                     {"revision": "0" * 64, "device_ids": ["t2", "t1"]},
                     {"revision": "0" * 64, "device_ids": [True]}):
            self.assertEqual(self.client.post("/api/v1/gateway/activation", json=body).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/gateway/activation", json=snapshot(["unknown"])).status_code, 404)
        response = self.client.post("/api/v1/gateway/activation", json=snapshot(["t1"]))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "snapshot_changed")

    def test_db_failure_never_returns_fabricated_empty_snapshot(self):
        self.repository.failed = True
        response = self.client.get("/api/v1/registrations/snapshot")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "service_unavailable")

    def test_acknowledgement_holds_repository_snapshot_until_state_recorded(self):
        entered, release = Event(), Event()
        original = self.service.utcnow

        def blocked_clock():
            entered.set()
            self.assertTrue(release.wait(3))
            return original()

        self.service.utcnow = blocked_clock
        with ThreadPoolExecutor(max_workers=2) as pool:
            ack = pool.submit(self.service.acknowledge, snapshot([]))
            self.assertTrue(entered.wait(3))
            write = pool.submit(self.repository.register, "t1")
            self.assertFalse(write.done())
            release.set()
            ack.result()
            write.result()
        self.assertEqual(self.service.registrations()["gateway"]["state"], "unavailable")

    def test_startup_upgrade_and_injected_telemetry_remain_usable(self):
        with self.client:
            self.assertEqual(self.repository.upgrades, 1)
        telemetry = Mock()
        telemetry.latest.return_value = []
        with TestClient(Application(repository=telemetry).app) as client:
            self.assertEqual(client.get("/api/v1/health").status_code, 200)
            self.assertEqual(client.get("/api/v1/telemetry/latest").json()["items"], [])
        telemetry.health.assert_called_once()

    def test_failed_snapshot_transaction_does_not_extend_activation(self):
        self.service.acknowledge(snapshot([]))
        self.now += 6

        @contextmanager
        def failed_commit():
            yield []
            raise psycopg.OperationalError("commit failed")

        with patch.object(self.repository, "locked_rows", failed_commit):
            with self.assertRaises(psycopg.OperationalError):
                self.service.acknowledge(snapshot([]))
        self.assertEqual(self.service.registrations()["gateway"]["state"], "unavailable")

    def test_upgrade_retries_are_bounded_and_startup_fails_closed(self):
        self.repository.ensure_schema = Mock(side_effect=psycopg.OperationalError("outage"))
        with patch("app.application.time.sleep") as sleep:
            with self.assertRaises(psycopg.OperationalError):
                with self.client:
                    self.fail("Must not serve before schema upgrade")
        self.assertEqual(self.repository.ensure_schema.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_schema_adapter_uses_transaction_and_additive_sql(self):
        repository = RegistrationRepository()
        connection = Mock()
        context = Mock()
        context.__enter__ = Mock(return_value=connection)
        context.__exit__ = Mock(return_value=False)
        with patch.object(repository, "_connection", return_value=context):
            repository.ensure_schema()
            statement = connection.execute.call_args.args[0]
            self.assertIn("CREATE TABLE IF NOT EXISTS device_registrations", statement)
            self.assertNotIn("DROP", statement)
            self.assertNotIn("telemetry_events", statement)
            connection.execute.side_effect = psycopg.OperationalError("failed upgrade")
            with self.assertRaises(psycopg.OperationalError):
                repository.ensure_schema()
            self.assertIs(context.__exit__.call_args.args[0], psycopg.OperationalError)


@unittest.skipUnless(os.getenv("REGISTRATION_TEST_DATABASE_URL"), "requires isolated PostgreSQL test URL")
class PostgreSQLRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ["REGISTRATION_TEST_DATABASE_URL"]
        self.schema = "registration_test_" + uuid4().hex
        with psycopg.connect(self.url) as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.repository = RegistrationRepository(self.url)
        original = self.repository._connection

        def connect():
            connection = original()
            connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
            return connection

        self.repository._connection = connect

    def tearDown(self):
        with psycopg.connect(self.url) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def test_fresh_existing_schema_repeated_upgrade_rollback_and_concurrent_insert(self):
        init = Path(__file__).resolve().parents[1] / "database/init.sql"
        # First upgrade a pre-registration schema containing sentinel telemetry.
        old_schema = init.read_text().split("CREATE TABLE IF NOT EXISTS device_registrations")[0]
        with self.repository._connection() as connection:
            connection.execute(old_schema)
            connection.execute("INSERT INTO telemetry_events (event_id, device_id, metric, observed_at, numeric_value, raw_event) VALUES (%s, 't1', 'temperature', now(), 30, '{}')", (uuid4(),))
        self.repository.ensure_schema()
        self.repository.ensure_schema()
        with self.repository._connection() as connection:
            self.assertEqual(connection.execute("SELECT count(*) AS n FROM telemetry_events").fetchone()["n"], 1)
            self.assertEqual(connection.execute("SELECT count(*) AS n FROM device_registrations").fetchone()["n"], 0)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.repository.register("t1"), range(20)))
        self.assertEqual(sum(inserted for _, inserted in results), 1)
        self.assertEqual(len({row["registered_at"] for row, _ in results}), 1)
        with self.assertRaises(RuntimeError):
            with self.repository._connection() as connection:
                connection.execute("INSERT INTO device_registrations (device_id) VALUES ('ac1')")
                raise RuntimeError("rollback")
        with self.repository.locked_rows() as rows:
            self.assertEqual([row["device_id"] for row in rows], ["t1"])

    def test_fresh_init_and_upgrade(self):
        with self.repository._connection() as connection:
            connection.execute((Path(__file__).resolve().parents[1] / "database/init.sql").read_text())
        self.repository.ensure_schema()
        with self.repository.locked_rows() as rows:
            self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
