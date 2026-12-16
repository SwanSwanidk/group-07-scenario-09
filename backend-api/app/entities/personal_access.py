"""Framework-independent protected records and access policy."""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

ACTIONS = frozenset({"personal_list", "personal_read", "sensitive_read"})
DECISIONS = frozenset({"allow", "deny", "error"})
REASONS = frozenset({"allowed", "unauthenticated", "not_found_or_denied",
                     "invalid_request", "dependency_unavailable"})
Scope = tuple[UUID, UUID]


@dataclass(frozen=True)
class Actor:
    actor_id: UUID
    scopes: frozenset[Scope] = frozenset()
    sensitive_grants: frozenset[Scope] = frozenset()

    def __post_init__(self):
        object.__setattr__(self, "scopes", frozenset(self.scopes))
        object.__setattr__(self, "sensitive_grants", frozenset(self.sensitive_grants))


@dataclass(frozen=True)
class PersonalRecord:
    person_id: UUID
    display_name: str
    home_id: UUID
    home_label: str


@dataclass(frozen=True)
class SensitiveRecord:
    person_id: UUID
    accommodation_note: str


@dataclass(frozen=True)
class AccessAudit:
    actor_id: UUID | None
    action: str
    resource_id: UUID | None
    decision: str
    reason_code: str
    occurred_at: datetime
    correlation_id: UUID

    def __post_init__(self):
        if self.action not in ACTIONS or self.decision not in DECISIONS or self.reason_code not in REASONS:
            raise ValueError("Invalid audit metadata.")
        if self.occurred_at.utcoffset() is None or self.occurred_at.utcoffset().total_seconds() != 0:
            raise ValueError("Audit time must be UTC.")


class AccessError(Exception):
    """Safe dependency error; never includes database diagnostics."""

    def __init__(self):
        super().__init__("Protected data is temporarily unavailable.")


def can_read_personal(actor: Actor, person_id: UUID, home_id: UUID) -> bool:
    return (person_id, home_id) in actor.scopes


def can_read_sensitive(actor: Actor, person_id: UUID, home_id: UUID) -> bool:
    return can_read_personal(actor, person_id, home_id) and (person_id, home_id) in actor.sensitive_grants
