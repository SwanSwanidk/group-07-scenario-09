"""Coordinate scoped reads and mandatory committed metadata audit writes."""
from datetime import datetime, timezone
from app.demo_identity import DemoIdentity
from app.entities.personal_access import AccessAudit


class PersonalAccessService:
    def __init__(self, repository):
        self.repository = repository
        self.identity = DemoIdentity(repository)

    def resolve_actor(self, headers):
        return self.identity.resolve(headers)

    def list_personal(self, actor, limit, offset):
        return self.repository.list_personal(actor.actor_id, limit, offset)

    def get_personal(self, actor, person_id):
        return self.repository.get_personal(actor.actor_id, person_id)

    def get_sensitive(self, actor, person_id):
        return self.repository.get_sensitive(actor.actor_id, person_id)

    def audit(self, actor, action, resource_id, status, correlation_id):
        decision, reason = {
            200: ("allow", "allowed"),
            400: ("deny", "invalid_request"),
            401: ("deny", "unauthenticated"),
            404: ("deny", "not_found_or_denied"),
            503: ("error", "dependency_unavailable"),
        }[status]
        self.repository.write_audit(AccessAudit(
            actor.actor_id if actor else None, action, resource_id, decision, reason,
            datetime.now(timezone.utc), correlation_id))
