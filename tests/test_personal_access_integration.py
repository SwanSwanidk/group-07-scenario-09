"""Opt-in real PostgreSQL + ASGI integration; uses only disposable random schemas.

Set PERSONAL_ACCESS_TEST_DATABASE_URL to an isolated Lesson 11 database.
No Docker or external service is started by these tests.
"""
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend-api"))
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient
from app.application import Application
from app.data.personal_access_repository import PersonalAccessRepository

P1 = "11000000-0000-4000-8000-000000000001"
P2 = "11000000-0000-4000-8000-000000000002"
A1 = "13000000-0000-4000-8000-000000000001"
BASE = "/api/v1/personal-records"


@unittest.skipUnless(os.getenv("PERSONAL_ACCESS_TEST_DATABASE_URL"), "isolated PostgreSQL opt-in")
class PersonalAccessIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ["PERSONAL_ACCESS_TEST_DATABASE_URL"]
        self.schema = "personal_integration_" + uuid4().hex
        self.real_connect = psycopg.connect
        with self.real_connect(self.url) as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)

        def scoped_connect(*args, **kwargs):
            kwargs["options"] = kwargs.get("options", "") + " -c search_path=" + self.schema
            return self.real_connect(*args, **kwargs)

        patcher = patch("app.data.personal_access_repository.psycopg.connect", side_effect=scoped_connect)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repository = PersonalAccessRepository(self.url)
        fixture_sql = (ROOT / "database/personal_access.sql").read_text()
        # Use source fixture mapping without printing credentials in test output.
        self.credentials = re.findall(r"-- A[123] demo credential: (\S+)", fixture_sql)
        self.assertEqual(len(self.credentials), 3)

    def drop_schema(self):
        with self.real_connect(self.url) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def client(self):
        return TestClient(Application(repository=Mock(), personal_repository=self.repository).app)

    def headers(self, actor):
        return {"Authorization": "Bearer " + self.credentials[actor - 1]}

    def test_real_scoped_http_matrix_and_committed_metadata_audit(self):
        with self.client() as client:
            for actor, own, other, sensitive in ((1, P1, P2, 200), (2, P1, P2, 404), (3, P2, P1, 200)):
                headers = self.headers(actor)
                page = client.get(BASE, headers=headers)
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.json()["total"], 1)
                self.assertEqual([row["person_id"] for row in page.json()["items"]], [own])
                detail = client.get(BASE + "/" + own, headers=headers)
                self.assertEqual(set(detail.json()), {"person_id", "display_name", "home_id", "home_label"})
                self.assertEqual(client.get(BASE + "/" + other, headers=headers).status_code, 404)
                restricted = client.get(BASE + "/" + own + "/sensitive", headers=headers)
                self.assertEqual(restricted.status_code, sensitive)
                self.assertEqual(restricted.headers["Cache-Control"], "no-store")
                self.assertEqual(client.get(BASE + "/" + other + "/sensitive", headers=headers).status_code, 404)
            self.assertEqual(client.get(BASE).status_code, 401)
        with self.repository._connection() as connection:
            rows = connection.execute("SELECT action, decision, reason_code, occurred_at, correlation_id FROM access_audit").fetchall()
            self.assertEqual(len(rows), 16)
            self.assertEqual({r["decision"] for r in rows}, {"allow", "deny"})
            self.assertTrue(all(r["occurred_at"].tzinfo and r["correlation_id"] for r in rows))

    def test_existing_schema_upgrade_preserves_data_and_revocation(self):
        with self.repository._connection() as connection:
            connection.execute((ROOT / "database/init.sql").read_text(encoding="utf-8-sig"))
            connection.execute("INSERT INTO device_registrations(device_id) VALUES ('integration-sentinel')")
            connection.execute("INSERT INTO telemetry_events(event_id,device_id,metric,observed_at,numeric_value,raw_event) VALUES (%s,'integration-sentinel','temperature',now(),21,'{}')", (uuid4(),))
        with self.client() as client:
            self.assertEqual(client.get(BASE + "/" + P1 + "/sensitive", headers=self.headers(1)).status_code, 200)
        with self.repository._connection() as connection:
            connection.execute("DELETE FROM sensitive_grants WHERE actor_id = %s", (A1,))
        with self.client() as client:
            self.assertEqual(client.get(BASE + "/" + P1 + "/sensitive", headers=self.headers(1)).status_code, 404)
        with self.repository._connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) AS n FROM telemetry_events").fetchone()["n"], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) AS n FROM device_registrations").fetchone()["n"], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) AS n FROM lesson11_schema_versions").fetchone()["n"], 1)

    def test_real_audit_write_failure_discards_fetched_data(self):
        with self.client() as client:
            with self.repository._connection() as connection:
                connection.execute("ALTER TABLE access_audit ADD CONSTRAINT reject_test_audit CHECK (false) NOT VALID")
            response = client.get(BASE + "/" + P1, headers=self.headers(1))
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json(), {"error": {"code": "service_unavailable", "message": "Protected data is temporarily unavailable."}})
        with self.repository._connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) AS n FROM access_audit").fetchone()["n"], 0)


if __name__ == "__main__":
    unittest.main()
