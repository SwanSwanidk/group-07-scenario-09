from datetime import datetime, timezone
from threading import RLock
import time
from configurations.device_registry import DEVICE_REGISTRY, catalogue_entry
from app.entities.registration import RegistrationError, activation_request, registration_request, snapshot
from app.entities.registration_repository_port import RegistrationRepositoryPort


class RegistrationService:
    """Coordinate durable registration and a six-second volatile activation lease."""
    def __init__(self, repository: RegistrationRepositoryPort, clock=time.monotonic,
                 utcnow=lambda: datetime.now(timezone.utc)):
        self.repository, self.clock, self.utcnow = repository, clock, utcnow
        self._lock = RLock()
        self._ack = None

    def catalogue(self):
        return {"devices": [catalogue_entry(device) for device in sorted(DEVICE_REGISTRY)]}

    def _gateway(self, current):
        if self._ack is None:
            return {"state": "unknown", "acknowledged_at": None, "revision": None}
        fresh = self.clock() - self._ack["monotonic"] < 6
        return dict(state="active" if fresh and self._ack["revision"] == current["revision"] else "unavailable",
                    acknowledged_at=self._ack["at"], revision=self._ack["revision"])

    def _registration(self, row, current):
        entry = catalogue_entry(row["device_id"])
        activation = "pending"
        if self._ack and row["device_id"] in self._ack["device_ids"]:
            activation = "active" if self._gateway(current)["state"] == "active" else "unavailable"
        return dict(device_id=row["device_id"], kind=entry["kind"], device_type=entry["device_type"],
                    registered_at=row["registered_at"], activation=activation)

    def register(self, payload):
        device_id = registration_request(payload)
        with self._lock:
            row, inserted = self.repository.register(device_id)
            with self.repository.locked_rows() as rows:
                current = snapshot(item["device_id"] for item in rows)
                registration = self._registration(row, current)
        return (201 if inserted else 200), dict(result="registered" if inserted else "already_registered", registration=registration)

    def registrations(self):
        with self._lock, self.repository.locked_rows() as rows:
            current = snapshot(row["device_id"] for row in rows)
            return dict(registrations=[self._registration(row, current) for row in sorted(rows, key=lambda row: row["device_id"])],
                        gateway=self._gateway(current))

    def snapshot(self):
        with self._lock, self.repository.locked_rows() as rows:
            return snapshot(row["device_id"] for row in rows)

    def acknowledge(self, payload):
        proposed = activation_request(payload)
        with self._lock:
            previous = self._ack
            try:
                with self.repository.locked_rows() as rows:
                    if proposed != snapshot(row["device_id"] for row in rows):
                        raise RegistrationError(409, "snapshot_changed", "Registration snapshot has changed.")
                    # The DB table lock remains held through the volatile state update.
                    self._ack = dict(revision=proposed["revision"], device_ids=tuple(proposed["device_ids"]),
                                     monotonic=self.clock(), at=self.utcnow())
            except Exception:
                # A failed transaction exit must not extend activation freshness.
                self._ack = previous
                raise
        return {"result": "acknowledged"}
