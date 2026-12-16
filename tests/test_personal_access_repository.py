"""Scoped SQL contracts and opt-in isolated PostgreSQL migration checks.

PERSONAL_ACCESS_TEST_DATABASE_URL must point to a disposable test database.
Each PostgreSQL test uses and removes its own random schema only.
"""
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import UUID, uuid4
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from app.data.personal_access_repository import PersonalAccessRepository
from app.entities.personal_access import AccessAudit, AccessError

P1 = UUID("11000000-0000-4000-8000-000000000001")
P2 = UUID("11000000-0000-4000-8000-000000000002")
A1 = UUID("13000000-0000-4000-8000-000000000001")
A2 = UUID("13000000-0000-4000-8000-000000000002")
H1 = UUID("12000000-0000-4000-8000-000000000001")


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.repository = PersonalAccessRepository("postgresql://test")
        self.connection = Mock()
        self.connection.__enter__ = Mock(return_value=self.connection)
        self.connection.__exit__ = Mock(return_value=False)
        self.connect_patch = patch("app.data.personal_access_repository.psycopg.connect", return_value=self.connection)
        self.connect = self.connect_patch.start()
        self.addCleanup(self.connect_patch.stop)
        self.connection.execute.return_value.fetchone.return_value = None

    def test_count_and_page_are_scoped_bound_and_minimal(self):
        self.connection.execute.return_value.fetchone.return_value = {"total": 1}
        self.connection.execute.return_value.fetchall.return_value = [dict(person_id=P1, display_name="fixture", home_id=H1, home_label="fixture")]
        records, total = self.repository.list_personal(A1, 7, 2)
        self.assertEqual((len(records), total), (1, 1))
        calls = self.connection.execute.call_args_list
        for call in calls[1:]:
            query, params = call.args
            self.assertIn("s.actor_id = %s", query)
            self.assertIn("s.person_id = a.person_id AND s.home_id = a.home_id", query)
            self.assertNotIn("resident_sensitive", query)
            self.assertNotIn("SELECT *", query)
            self.assertNotIn(str(A1), query)
            self.assertEqual(params[0], A1)
        self.assertEqual(calls[1].args[1], (A1,))
        self.assertEqual(calls[2].args[1], (A1, 7, 2))
        self.assertIn("ORDER BY p.person_id", calls[2].args[0])

    def test_detail_and_sensitive_scope_both_identifiers_and_grant(self):
        self.assertIsNone(self.repository.get_personal(A1, P2))
        query, params = self.connection.execute.call_args.args
        self.assertEqual(params, (A1, P2))
        self.assertIn("s.actor_id = %s", query)
        self.assertIn("p.person_id = %s", query)
        self.assertNotIn("accommodation_note", query)
        self.assertIsNone(self.repository.get_sensitive(A2, P1))
        query, params = self.connection.execute.call_args.args
        self.assertEqual(params, (A2, P1))
        self.assertIn("s.home_id = a.home_id", query)
        self.assertIn("g.actor_id = s.actor_id AND g.person_id = s.person_id AND g.home_id = s.home_id", query)
        self.assertIn("s.actor_id = %s AND r.person_id = %s", query)
        self.assertNotIn("display_name", query)
        self.assertNotIn("home_label", query)

    def test_invalid_pagination_never_queries(self):
        for limit, offset in [(0, 0), (101, 0), (1, -1), (1, 10001)]:
            with self.assertRaises(ValueError):
                self.repository.list_personal(A1, limit, offset)
        self.connect.assert_not_called()

    def test_identity_digest_is_bound_and_does_not_fallback(self):
        self.assertIsNone(self.repository.resolve_actor("untrusted-digest"))
        self.assertEqual(self.connection.execute.call_count, 1)
        self.assertEqual(self.connection.execute.call_args.args[1], ("untrusted-digest",))

    def test_audit_metadata_and_commit_failure_are_safe(self):
        audit = AccessAudit(A1, "personal_read", P1, "allow", "allowed", datetime.now(timezone.utc), uuid4())
        self.repository.write_audit(audit)
        query, params = self.connection.execute.call_args.args
        self.assertEqual(len(params), 7)
        self.assertNotIn("display_name", query)
        self.connection.__exit__.assert_called_once()
        self.connection.__exit__.side_effect = psycopg.OperationalError("private diagnostic")
        with self.assertRaises(AccessError) as caught:
            self.repository.write_audit(audit)
        self.assertNotIn("private diagnostic", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)

    def test_database_failures_are_safe_and_operations_bounded(self):
        self.connection.execute.side_effect = psycopg.OperationalError("private diagnostic")
        with self.assertRaises(AccessError):
            self.repository.get_personal(A1, P1)
        self.assertEqual(self.connect.call_args.kwargs["connect_timeout"], 5)
        self.assertIn("statement_timeout=3000", self.connect.call_args.kwargs["options"])
        self.assertIn("lock_timeout=1000", self.connect.call_args.kwargs["options"])


@unittest.skipUnless(os.getenv("PERSONAL_ACCESS_TEST_DATABASE_URL"), "isolated PostgreSQL opt-in")
class PostgreSQLTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ["PERSONAL_ACCESS_TEST_DATABASE_URL"]
        self.schema = "personal_test_" + uuid4().hex
        self.real_connect = psycopg.connect
        with self.real_connect(self.url) as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        self.repository = PersonalAccessRepository(self.url)
        def scoped_connect(*args, **kwargs):
            kwargs["options"] = kwargs.get("options", "") + " -c search_path=" + self.schema
            return self.real_connect(*args, **kwargs)
        self.patcher = patch("app.data.personal_access_repository.psycopg.connect", side_effect=scoped_connect)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def drop_schema(self):
        with self.real_connect(self.url) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def test_rerun_preserves_revocation_existing_data_and_scopes(self):
        with self.repository._connection() as connection:
            connection.execute("CREATE TABLE telemetry_events (sentinel TEXT)")
            connection.execute("INSERT INTO telemetry_events VALUES ('retained')")
            connection.execute("CREATE TABLE device_registrations (device_id TEXT)")
            connection.execute("INSERT INTO device_registrations VALUES ('retained')")
        self.repository.ensure_schema()
        self.assertEqual(self.repository.list_personal(A1, 20, 0)[1], 1)
        self.assertIsNone(self.repository.get_personal(A1, P2))
        self.assertIsNone(self.repository.get_sensitive(A2, P1))
        self.assertIsNotNone(self.repository.get_sensitive(A1, P1))
        self.assertFalse(hasattr(self.repository.get_personal(A1, P1), "accommodation_note"))
        with self.repository._connection() as connection:
            connection.execute("DELETE FROM sensitive_grants WHERE actor_id = %s", (A1,))
            connection.execute("DELETE FROM actor_scopes WHERE actor_id = %s", (A2,))
            connection.execute("UPDATE people SET display_name = 'edited fixture' WHERE person_id = %s", (P1,))
        self.repository.ensure_schema()
        self.assertIsNone(self.repository.get_sensitive(A1, P1))
        self.assertEqual(self.repository.list_personal(A2, 20, 0), ([], 0))
        self.assertEqual(self.repository.get_personal(A1, P1).display_name, "edited fixture")
        with self.repository._connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) AS n FROM telemetry_events").fetchone()["n"], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) AS n FROM device_registrations").fetchone()["n"], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) AS n FROM lesson11_schema_versions").fetchone()["n"], 1)

    def test_failed_seed_rolls_back_ddl_and_version(self):
        script = (Path(__file__).resolve().parents[1] / "database/personal_access.sql").read_text(encoding="utf-8")
        with self.assertRaises(AccessError):
            with self.repository._connection() as connection:
                connection.execute(script + "SELECT 1/0;")
        with self.repository._connection() as connection:
            self.assertIsNone(connection.execute("SELECT to_regclass('lesson11_schema_versions') AS name").fetchone()["name"])
        self.repository.ensure_schema()
        self.assertIsNotNone(self.repository.get_sensitive(A1, P1))


if __name__ == "__main__":
    unittest.main()
