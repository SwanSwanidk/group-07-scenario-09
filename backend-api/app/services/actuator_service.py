"""Correlate requested commands with independently received live reports."""
from datetime import datetime, timezone
from collections import deque
from threading import RLock
import time
from uuid import uuid4
from app.entities.actuator import ActuatorError, command_request, public_status
from app.entities.actuator_transport_port import ActuatorTransportPort


class ActuatorService:
    REPORT_HISTORY_LIMIT = 256

    def __init__(self, registrations, transport: ActuatorTransportPort, clock=time.monotonic,
                 utcnow=lambda: datetime.now(timezone.utc)):
        self.registrations, self.transport = registrations, transport
        self.clock, self.utcnow = clock, utcnow
        self._lock = RLock()
        self._observed, self._commands = {}, {}
        self._sessions, self._reports = {}, {}
        self._retired_sessions = {}
        self._generation = 0

    def start(self):
        self.transport.start(self.receive, self.reconnected)

    def stop(self):
        self.transport.stop()

    def reconnected(self):
        with self._lock:
            self._generation += 1

    def _registered(self):
        return {row["device_id"]: row for row in self.registrations.registrations()["registrations"]
                if row["kind"] == "actuator"}

    def _expire(self, device_id):
        command = self._commands.get(device_id)
        if command and command["state"] == "pending" and self.clock() - command["monotonic"] >= 10:
            command["state"] = "timed_out"

    def command(self, device_id, payload):
        value = command_request(device_id, payload)
        registered = self._registered().get(device_id)
        if registered is None:
            raise ActuatorError(409, "not_registered", "Register this actuator before issuing commands.")
        if registered["activation"] != "active":
            raise ActuatorError(503, "service_unavailable", "Gateway activation is unavailable or pending.")
        with self._lock:
            self._expire(device_id)
            if self._commands.get(device_id, {}).get("state") == "pending":
                raise ActuatorError(409, "command_pending", "A command is already pending for this actuator.")
            command_id = str(uuid4())
            command = dict(command_id=command_id, value=value, state="pending",
                           requested_at=self.utcnow(), monotonic=self.clock())
            # Record before publish; callbacks can confirm before PUBACK arrives.
            self._commands[device_id] = command
        try:
            published = self.transport.publish(dict(device_id=device_id, command="set_power",
                                                    value=value, command_id=command_id), timeout=2)
        except Exception:
            published = False
        if not published:
            with self._lock:
                # Independent live evidence proves application even if PUBACK
                # was lost after the broker delivered the command.
                if command["state"] != "observed":
                    command["state"] = "publication_failed"
                    raise ActuatorError(503, "publication_failed", "MQTT publication was not acknowledged.")
        return {"command_id": command_id, "state": "pending"}

    def receive(self, payload):
        device_id, report = public_status(payload)
        if not self.transport.connected or device_id not in self._registered():
            return
        with self._lock:
            if "report_id" in report:
                history, reports = self._reports.setdefault(device_id, (deque(), set()))
                retired = self._retired_sessions.setdefault(device_id, set())
                current = self._sessions.get(device_id)
                session = report["session_id"]
                if (report["report_id"] in reports or session in retired
                        or (current and session == current[0] and report["sequence"] <= current[1])):
                    return
                if current and session != current[0]:
                    retired.add(current[0])
                self._sessions[device_id] = (session, report["sequence"])
                if len(history) == self.REPORT_HISTORY_LIMIT:
                    reports.remove(history.popleft())
                history.append(report["report_id"])
                reports.add(report["report_id"])
            self._observed[device_id] = dict(value=report["value"], received_at=self.utcnow(),
                environment_sync=report.get("environment_sync", "unknown"), monotonic=self.clock(),
                generation=self._generation)
            self._expire(device_id)
            command = self._commands.get(device_id)
            if (command and command["state"] == "pending" and report.get("command_id") == command["command_id"]
                    and report["value"] is command["value"]):
                command["state"] = "observed"

    def actuators(self):
        registered = self._registered()
        with self._lock:
            states = []
            for device_id, registration in sorted(registered.items()):
                self._expire(device_id)
                observed = self._observed.get(device_id)
                if observed is None:
                    projection = dict(state="unknown", value=None, received_at=None, environment_sync="unknown")
                else:
                    fresh = (self.transport.connected and observed["generation"] == self._generation
                             and self.clock() - observed["monotonic"] < 15)
                    projection = {key: observed[key] for key in ("value", "received_at", "environment_sync")}
                    projection["state"] = "fresh" if fresh else "stale"
                command = self._commands.get(device_id)
                states.append(dict(device_id=device_id, activation=registration["activation"], observed=projection,
                    command={key: value for key, value in command.items() if key != "monotonic"} if command else None))
            return {"actuators": states}
