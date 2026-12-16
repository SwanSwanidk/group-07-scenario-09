"""Bounded, fail-closed registration lease shared by Gateway and actuators."""

import hashlib
import json
import logging
import os
import threading
import time
from urllib.request import Request, urlopen

from configurations.device_registry import DEVICE_REGISTRY

logger = logging.getLogger(__name__)


class RegistrationClient:
    POLL_SECONDS = 2
    TIMEOUT_SECONDS = 2
    LEASE_SECONDS = 6

    def __init__(self, base_url=None, *, acknowledge=True, clock=time.monotonic, fetch=None):
        self.base_url = (base_url or os.getenv("BACKEND_API_URL", "http://backend:8000")).rstrip("/")
        self.acknowledge = acknowledge
        self.clock = clock
        self.fetch = fetch or self._request
        self._lock = threading.Lock()
        self._ids = frozenset()
        self._expires = 0.0
        self._stop = threading.Event()
        self._thread = None

    def _request(self, method, path, body, timeout):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(self.base_url + path, data=data, method=method,
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)

    def admits(self, device_id):
        with self._lock:
            return self.clock() < self._expires and device_id in self._ids

    def poll_once(self):
        try:
            snapshot = self.fetch("GET", "/api/v1/registrations/snapshot", None, self.TIMEOUT_SECONDS)
            if type(snapshot) is not dict or set(snapshot) != {"revision", "device_ids"}:
                raise ValueError("Invalid registration snapshot")
            ids = snapshot["device_ids"]
            if (type(ids) is not list or any(type(value) is not str or value not in DEVICE_REGISTRY for value in ids)
                    or ids != sorted(set(ids))):
                raise ValueError("Invalid registration IDs")
            revision = hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()
            if type(snapshot["revision"]) is not str or snapshot["revision"] != revision:
                raise ValueError("Invalid registration revision")
            with self._lock:
                self._ids = frozenset(ids)
                self._expires = self.clock() + self.LEASE_SECONDS
            if self.acknowledge:
                result = self.fetch("POST", "/api/v1/gateway/activation", snapshot, self.TIMEOUT_SECONDS)
                if result != {"result": "acknowledged"}:
                    raise ValueError("Activation was not acknowledged")
            return True
        except Exception as exc:
            # Keep a previously fetched snapshot only until its monotonic lease expires.
            logger.warning("Registration synchronisation failed: %s", exc)
            return False

    def _run(self):
        while not self._stop.is_set():
            started = self.clock()
            self.poll_once()
            self._stop.wait(max(0, self.POLL_SECONDS - (self.clock() - started)))

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        # Reusing an instance after stop is also a closed restart.
        with self._lock:
            self._ids, self._expires = frozenset(), 0.0
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="registration-sync", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2 * self.TIMEOUT_SECONDS + 1)
        with self._lock:
            self._ids, self._expires = frozenset(), 0.0
