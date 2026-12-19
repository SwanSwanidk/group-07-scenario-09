"""Public demo credentials identify a fixture actor; this is not authentication for production."""
from hashlib import sha256
import hmac
import os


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


class S09OperatorIdentity:
    """US-02 (Aung): who may issue S09 safety commands.

    The operator token is read from the S09_OPERATOR_TOKEN environment variable
    (set in a git-ignored .env file), never from the repository. Only a SHA-256
    digest is kept in memory and compared in constant time.
    """

    def __init__(self, token=None):
        token = os.getenv("S09_OPERATOR_TOKEN", "") if token is None else token
        self._digest = sha256(token.encode("utf-8")).digest() if token else None

    @property
    def configured(self):
        return self._digest is not None

    def role(self, authorization_headers):
        """Return "operator" for the configured bearer token, otherwise None."""
        if self._digest is None or len(authorization_headers) != 1:
            return None
        parts = authorization_headers[0].split()
        if len(parts) != 2 or parts[0].lower() != "bearer" or len(parts[1]) > 256:
            return None
        offered = sha256(parts[1].encode("utf-8")).digest()
        return "operator" if hmac.compare_digest(offered, self._digest) else None
