"""Retry the latest applied state outside the MQTT network thread."""

import json
import logging
import os
import threading
import time
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)


class EnvironmentDelivery:
    POLL_SECONDS = 2
    TIMEOUT_SECONDS = 2

    def __init__(self, actuator, *, base_url=None, send=None, clock=time.monotonic):
        self.actuator = actuator
        self.base_url = (base_url or os.getenv("ENVIRONMENT_URL", "http://environment:8081")).rstrip("/")
        self.send = send or self._put
        self.clock = clock
        self._stop = threading.Event()
        self._serial = threading.Lock()
        self._thread = None

    def _put(self, device_id, value, timeout):
        request = Request(f"{self.base_url}/actuators/{device_id}", method="PUT",
                          data=json.dumps({"value": value}).encode("utf-8"),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)

    def deliver_once(self):
        # There is never more than one request in flight for this actuator.
        with self._serial:
            actuator = self.actuator
            value, revision = actuator.delivery_snapshot()
            if not actuator.registration.admits(actuator.id):
                actuator.mark_environment_result(revision, False)
                return False
            try:
                result = self.send(actuator.id, value, self.TIMEOUT_SECONDS)
                if result != {"result": "actuator_state_set"}:
                    raise ValueError("Environment did not acknowledge applied state")
            except Exception as exc:
                logger.warning("Environment delivery failed for %s: %s", actuator.id, exc)
                actuator.mark_environment_result(revision, False)
                return False
            actuator.mark_environment_result(revision, True)
            return True

    def _run(self):
        while not self._stop.is_set():
            started = self.clock()
            self.deliver_once()
            self._stop.wait(max(0, self.POLL_SECONDS - (self.clock() - started)))

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"environment-{self.actuator.id}", daemon=True)
        self._thread.start()

    def request_stop(self):
        self._stop.set()

    def stop(self):
        self.request_stop()
        if self._thread is not None:
            self._thread.join(timeout=self.TIMEOUT_SECONDS + 1)
