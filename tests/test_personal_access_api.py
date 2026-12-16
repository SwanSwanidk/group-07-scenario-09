"""HTTP access matrix and fail-closed response release without external services."""
from hashlib import sha256
import asyncio
from pathlib import Path
import logging
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import UUID, uuid4
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from fastapi.exceptions import RequestValidationError
from app.application import Application
from app.entities.personal_access import Actor, PersonalRecord, SensitiveRecord
from app.routes.personal_access_routes import ProtectedAccessBoundary

P1 = UUID("11000000-0000-4000-8000-000000000001")
P2 = UUID("11000000-0000-4000-8000-000000000002")
H1 = UUID("12000000-0000-4000-8000-000000000001")
H2 = UUID("12000000-0000-4000-8000-000000000002")
BASE = "/api/v1/personal-records"


class ScopedRepository:
    """Mimic authoritative stored scope/grant predicates, including revocation."""
    def __init__(self):
        self.actors = {sha256(f"test-actor-{i}".encode()).hexdigest(): Actor(uuid4()) for i in range(1, 4)}
        actors = list(self.actors.values())
        self.scopes = {actors[0].actor_id: P1, actors[1].actor_id: P1, actors[2].actor_id: P2}
        self.grants = {actors[0].actor_id, actors[2].actor_id}
        self.audits, self.reads = [], []
        self.rows = {P1: PersonalRecord(P1, "Fictional resident one", H1, "Fictional home one"),
                     P2: PersonalRecord(P2, "Fictional resident two", H2, "Fictional home two")}
        self.audit_error = self.query_error = self.identity_error = None
        self.ensure_schema = Mock()

    def resolve_actor(self, digest):
        if self.identity_error:
            raise self.identity_error
        return self.actors.get(digest)

    def list_personal(self, actor_id, limit, offset):
        self.reads.append("list")
        if self.query_error:
            raise self.query_error
        person = self.scopes.get(actor_id)
        rows = [self.rows[person]] if person else []
        return rows[offset:offset + limit], len(rows)

    def get_personal(self, actor_id, person_id):
        self.reads.append("personal")
        if self.query_error:
            raise self.query_error
        return self.rows.get(person_id) if self.scopes.get(actor_id) == person_id else None

    def get_sensitive(self, actor_id, person_id):
        self.reads.append("sensitive")
        if self.query_error:
            raise self.query_error
        if self.scopes.get(actor_id) == person_id and actor_id in self.grants:
            return SensitiveRecord(person_id, "Invented restricted example")

    def write_audit(self, audit):
        self.audits.append(audit)
        if self.audit_error:
            raise self.audit_error


class PersonalAccessApiTests(unittest.TestCase):
    def setUp(self):
        # Client-library request logging is not part of backend logging.
        client_logger = logging.getLogger("httpx")
        old_level = client_logger.level
        client_logger.setLevel(logging.WARNING)
        self.addCleanup(client_logger.setLevel, old_level)
        self.repository = ScopedRepository()
        self.telemetry = Mock()
        self.telemetry.health.return_value = True
        self.application = Application(repository=self.telemetry, personal_repository=self.repository)
        self.client = TestClient(self.application.app)

    def get(self, path=BASE, actor=1, **kwargs):
        headers = kwargs.pop("headers", {})
        if actor:
            headers["Authorization"] = f"Bearer test-actor-{actor}"
        return self.client.get(path, headers=headers, **kwargs)

    def assert_safe(self, response, status):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        UUID(response.headers["x-correlation-id"])
        if status != 200:
            self.assertEqual(set(response.json()), {"error"})
            self.assertEqual(set(response.json()["error"]), {"code", "message"})
        audit = self.repository.audits[-1]
        self.assertEqual(str(audit.correlation_id), response.headers["x-correlation-id"])
        self.assertEqual(audit.occurred_at.utcoffset().total_seconds(), 0)

    def test_identity_is_required_before_query_or_request_validation(self):
        for headers in ({}, {"Authorization": "Bearer invalid"}, {"Authorization": "Basic test-actor-1"},
                        {"Authorization": "Bearer test-actor-1 extra"}):
            response = self.get(BASE + "/not-a-uuid?role=admin", actor=None, headers=headers)
            self.assert_safe(response, 401)
            self.assertEqual(response.headers["www-authenticate"], "Bearer")
            self.assertIsNone(self.repository.audits[-1].actor_id)
        self.assertEqual(self.repository.reads, [])

    def test_duplicate_authorization_header_fails_closed(self):
        response = self.client.get(BASE, headers=[("Authorization", "Bearer test-actor-1"),
                                                 ("Authorization", "Bearer test-actor-3")])
        self.assert_safe(response, 401)

    def test_full_access_matrix_and_non_enumerating_denials(self):
        for actor, own, other in ((1, P1, P2), (2, P1, P2), (3, P2, P1)):
            page = self.get(actor=actor)
            self.assert_safe(page, 200)
            self.assertEqual(page.json()["total"], 1)
            self.assertEqual(page.json()["items"][0]["person_id"], str(own))
            own_response = self.get(f"{BASE}/{own}", actor=actor)
            self.assert_safe(own_response, 200)
            self.assertEqual(set(own_response.json()), {"person_id", "display_name", "home_id", "home_label"})
            denied = self.get(f"{BASE}/{other}", actor=actor)
            self.assert_safe(denied, 404)
            unknown = self.get(f"{BASE}/{uuid4()}", actor=actor)
            self.assert_safe(unknown, 404)
            self.assertEqual(denied.json(), unknown.json())
            sensitive = self.get(f"{BASE}/{own}/sensitive", actor=actor)
            self.assert_safe(sensitive, 404 if actor == 2 else 200)
            if actor != 2:
                self.assertEqual(set(sensitive.json()), {"person_id", "accommodation_note"})
            self.assert_safe(self.get(f"{BASE}/{other}/sensitive", actor=actor), 404)

    def test_revoked_grant_and_scope_effective_on_next_request(self):
        self.assert_safe(self.get(f"{BASE}/{P1}/sensitive"), 200)
        actor = self.repository.actors[sha256(b"test-actor-1").hexdigest()]
        self.repository.grants.remove(actor.actor_id)
        self.assert_safe(self.get(f"{BASE}/{P1}/sensitive"), 404)
        del self.repository.scopes[actor.actor_id]
        self.assert_safe(self.get(f"{BASE}/{P1}"), 404)
        self.assertEqual(self.get().json()["items"], [])

    def test_unknown_query_spoofing_and_invalid_shapes_are_audited(self):
        for suffix in ("?role=admin", "?person_id=" + str(P2), "?limit=0", "?limit=101", "?offset=-1",
                       "?offset=10001", "?limit=1&limit=2", "?limit=1.0", "?limit=", "?limit=%2B1",
                       "/malformed-private-value", f"/{P1}?home_id={H2}", f"/{P1}/sensitive?grant=true"):
            with self.subTest(suffix=suffix):
                self.assert_safe(self.get(BASE + suffix), 400)
        self.assertEqual(self.repository.reads, [])
        self.assertIsNone(self.repository.audits[10].resource_id)
        self.assert_safe(self.get(f"{BASE}/{P2}", headers={"X-Role": "admin", "X-Actor-ID": "anything"}), 404)

    def test_request_bodies_methods_and_unknown_protected_paths_safe(self):
        for method in ("POST", "PUT", "DELETE", "HEAD"):
            response = self.client.request(method, BASE, headers={"Authorization": "Bearer test-actor-1"})
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.headers["cache-control"], "no-store")
        response = self.client.request("GET", BASE, content=b"private-body", headers={"Authorization": "Bearer test-actor-1"})
        self.assert_safe(response, 400)
        self.assert_safe(self.get(f"{BASE}/{P1}/unexpected"), 404)

    def test_pagination_and_server_generated_unique_correlation(self):
        first = self.get(BASE + "?limit=1&offset=0", headers={"X-Correlation-ID": "private-inbound"})
        second = self.get(BASE + "?limit=100&offset=10000")
        self.assert_safe(second, 200)
        self.assertEqual(second.json(), {"items": [], "total": 1, "limit": 100, "offset": 10000})
        self.assertNotEqual(first.headers["x-correlation-id"], "private-inbound")
        self.assertNotEqual(first.headers["x-correlation-id"], second.headers["x-correlation-id"])

    def test_audit_commit_failure_discards_success_and_all_errors(self):
        self.repository.audit_error = RuntimeError("private-commit-diagnostics")
        with self.assertLogs(level="ERROR") as logs:
            for path, actor in ((f"{BASE}/{P1}", 1), (f"{BASE}/{P1}/sensitive", 1),
                                (BASE, 1), (f"{BASE}/{P2}", 1), (BASE + "?bad=private", 1), (BASE, None)):
                before = len(self.repository.audits)
                response = self.get(path, actor=actor)
                self.assert_safe(response, 503)
                self.assertEqual(len(self.repository.audits), before + 1)
                self.assertNotIn("Fictional", response.text)
                self.assertNotIn("restricted example", response.text)
        self.assertNotIn("private-commit-diagnostics", str(logs.output))

    def test_every_exception_path_is_safe_and_audited_once(self):
        for error in (ValueError("private-input"), psycopg.OperationalError("private-sql"), RuntimeError("private-note")):
            for phase in ("query_error", "identity_error"):
                with self.subTest(error=type(error).__name__, phase=phase):
                    setattr(self.repository, phase, error)
                    with patch("logging.warning") as warning, patch("logging.error") as log_error:
                        response = self.get(f"{BASE}/{P1}")
                    self.assert_safe(response, 503)
                    self.assertEqual(self.repository.audits[-1].reason_code, "dependency_unavailable")
                    self.assertNotIn("private", response.text)
                    warning.assert_not_called()
                    log_error.assert_not_called()
                    setattr(self.repository, phase, None)

    def test_serialization_failure_is_safe_before_any_data_release(self):
        with patch.object(self.application.personal_service, "get_personal", return_value=object()):
            self.assert_safe(self.get(f"{BASE}/{P1}"), 503)

    def test_framework_validation_errors_and_audits_never_echo_values(self):
        error = RequestValidationError([{"input": "private-request-fragment", "msg": "private-details"}])
        with patch.object(self.application.personal_service, "get_personal", side_effect=error):
            with patch("logging.warning") as warning, patch("logging.error") as log_error:
                response = self.get(f"{BASE}/{P1}")
        self.assert_safe(response, 400)
        self.assertNotIn("private", response.text)
        warning.assert_not_called()
        log_error.assert_not_called()
        self.assertNotIn("private", repr(self.repository.audits))
        self.assertNotIn("Fictional", repr(self.repository.audits))

    def test_public_routes_and_injected_lifecycle_remain_compatible(self):
        with self.client:
            self.repository.ensure_schema.assert_called_once()
            self.assertEqual(self.client.get("/api/v1/health").status_code, 200)
        self.assertEqual(self.repository.audits, [])
        telemetry_only = Application(repository=Mock())
        with patch.object(telemetry_only.personal_service.repository, "ensure_schema") as schema:
            with TestClient(telemetry_only.app):
                schema.assert_not_called()

    def test_personal_migration_failure_prevents_readiness(self):
        self.repository.ensure_schema.side_effect = RuntimeError("migration failed")
        with self.assertRaises(RuntimeError):
            with self.client:
                pass

    def test_asgi_response_bytes_are_held_until_audit_commit(self):
        sent = []
        async def send(message):
            sent.append(message)
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}
        async def private_app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"private-fetched-data"})
        def failed_commit(audit):
            self.assertEqual(sent, [])
            raise RuntimeError("private-commit-failure")
        self.repository.write_audit = failed_commit
        boundary = ProtectedAccessBoundary(private_app, self.application.personal_service)
        scope = {"type": "http", "path": BASE, "method": "GET",
                 "headers": [(b"authorization", b"Bearer test-actor-1")]}
        with self.assertLogs(level="ERROR"):
            asyncio.run(boundary(scope, receive, send))
        self.assertEqual(sent[0]["status"], 503)
        self.assertNotIn(b"private", b"".join(m.get("body", b"") for m in sent))


if __name__ == "__main__":
    unittest.main()
