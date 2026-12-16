"""Bound, scoped PostgreSQL access. No protected data is logged here."""
from contextlib import contextmanager
import os
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from app.entities.personal_access import Actor, PersonalRecord, SensitiveRecord, AccessError


# Each query uses current stored scope, even when a previously resolved Actor is stale.
PERSONAL_FROM = """FROM people p
JOIN home_assignments a ON a.person_id = p.person_id
JOIN homes h ON h.home_id = a.home_id
JOIN actor_scopes s ON s.person_id = a.person_id AND s.home_id = a.home_id
WHERE s.actor_id = %s"""
PERSONAL_COLUMNS = "p.person_id, p.display_name, h.home_id, h.home_label"


class PersonalAccessRepository:
    def __init__(self, url=None):
        self.url = url or os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/postgres")

    @contextmanager
    def _connection(self):
        try:
            with psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5,
                                 options="-c statement_timeout=3000 -c lock_timeout=1000") as connection:
                yield connection
            # psycopg context exit commits; commit exceptions are covered here too.
        except psycopg.Error:
            raise AccessError() from None

    def ensure_schema(self):
        roots = (Path(__file__).resolve().parents[2], Path(__file__).resolve().parents[3])
        sql_path = next(root / "database/personal_access.sql" for root in roots
                        if (root / "database/personal_access.sql").is_file())
        with self._connection() as connection:
            connection.execute(sql_path.read_text(encoding="utf-8"))

    def resolve_actor(self, credential_digest):
        with self._connection() as connection:
            row = connection.execute("SELECT actor_id FROM demo_actors WHERE credential_digest = %s",
                                     (credential_digest,)).fetchone()
            if row is None:
                return None
            actor_id = row["actor_id"]
            scopes = connection.execute("SELECT person_id, home_id FROM actor_scopes WHERE actor_id = %s",
                                        (actor_id,)).fetchall()
            grants = connection.execute("SELECT person_id, home_id FROM sensitive_grants WHERE actor_id = %s",
                                        (actor_id,)).fetchall()
        return Actor(actor_id, frozenset((s["person_id"], s["home_id"]) for s in scopes),
                     frozenset((s["person_id"], s["home_id"]) for s in grants))

    def list_personal(self, actor_id, limit, offset):
        if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
            raise ValueError("Invalid pagination.")
        with self._connection() as connection:
            # Both statements share a stable snapshot to keep total and page consistent.
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            total = connection.execute("SELECT COUNT(*) AS total " + PERSONAL_FROM, (actor_id,)).fetchone()["total"]
            rows = connection.execute("SELECT " + PERSONAL_COLUMNS + " " + PERSONAL_FROM +
                                      " ORDER BY p.person_id LIMIT %s OFFSET %s", (actor_id, limit, offset)).fetchall()
        return [PersonalRecord(**row) for row in rows], total

    def get_personal(self, actor_id, person_id):
        with self._connection() as connection:
            row = connection.execute("SELECT " + PERSONAL_COLUMNS + " " + PERSONAL_FROM +
                                     " AND p.person_id = %s", (actor_id, person_id)).fetchone()
        return PersonalRecord(**row) if row else None

    def get_sensitive(self, actor_id, person_id):
        with self._connection() as connection:
            row = connection.execute("""SELECT r.person_id, r.accommodation_note
FROM resident_sensitive r
JOIN home_assignments a ON a.person_id = r.person_id
JOIN actor_scopes s ON s.person_id = a.person_id AND s.home_id = a.home_id
JOIN sensitive_grants g ON g.actor_id = s.actor_id AND g.person_id = s.person_id AND g.home_id = s.home_id
WHERE s.actor_id = %s AND r.person_id = %s""", (actor_id, person_id)).fetchone()
        return SensitiveRecord(**row) if row else None

    def write_audit(self, audit):
        with self._connection() as connection:
            connection.execute("""INSERT INTO access_audit
(actor_id, action, resource_id, decision, reason_code, occurred_at, correlation_id)
VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                               (audit.actor_id, audit.action, audit.resource_id, audit.decision,
                                audit.reason_code, audit.occurred_at, audit.correlation_id))
