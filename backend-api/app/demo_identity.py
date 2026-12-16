"""Public demo credentials identify a fixture actor; this is not authentication for production."""
from hashlib import sha256


class DemoIdentity:
    def __init__(self, repository):
        self.repository = repository

    def resolve(self, authorization_headers):
        # Duplicate headers and ambiguous credentials never select an actor.
        if len(authorization_headers) != 1:
            return None
        parts = authorization_headers[0].split()
        if len(parts) != 2 or parts[0].lower() != "bearer" or len(parts[1]) > 256:
            return None
        return self.repository.resolve_actor(sha256(parts[1].encode("utf-8")).hexdigest())
