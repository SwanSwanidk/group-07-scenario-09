"""Domain access checks independent of frameworks and database drivers."""
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from uuid import uuid4
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))
from app.entities.personal_access import (Actor, AccessAudit, PersonalRecord,
                                        can_read_personal, can_read_sensitive)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.person, self.home, self.other = uuid4(), uuid4(), uuid4()
        self.scope = (self.person, self.home)
        self.granted = Actor(uuid4(), {self.scope}, {self.scope})
        self.basic = Actor(uuid4(), {self.scope})

    def test_shared_scope_separate_sensitive_grant(self):
        for actor in (self.basic, self.granted):
            self.assertTrue(can_read_personal(actor, *self.scope))
            self.assertFalse(can_read_personal(actor, self.other, self.home))
            self.assertFalse(can_read_personal(actor, self.person, self.other))
        self.assertTrue(can_read_sensitive(self.granted, *self.scope))
        self.assertFalse(can_read_sensitive(self.basic, *self.scope))

    def test_grant_alone_does_not_grant_scope(self):
        actor = Actor(uuid4(), sensitive_grants={self.scope})
        self.assertFalse(can_read_sensitive(actor, *self.scope))

    def test_collections_are_immutable_and_personal_dto_has_no_note(self):
        scopes = {self.scope}
        actor = Actor(uuid4(), scopes)
        scopes.clear()
        self.assertTrue(can_read_personal(actor, *self.scope))
        self.assertIsInstance(actor.scopes, frozenset)
        self.assertEqual({f.name for f in fields(PersonalRecord)},
                         {"person_id", "display_name", "home_id", "home_label"})

    def test_audit_rejects_values_outside_metadata_allowlists(self):
        args = dict(actor_id=None, action="personal_read", resource_id=self.person,
                    decision="deny", reason_code="not_found_or_denied",
                    occurred_at=datetime.now(timezone.utc), correlation_id=uuid4())
        AccessAudit(**args)
        for key, value in [("action", "arbitrary-value"), ("decision", "unknown"),
                           ("reason_code", "free text"), ("occurred_at", datetime.now())]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                AccessAudit(**{**args, key: value})


if __name__ == "__main__":
    unittest.main()
