"""Run the Environment as a small HTTP application on port 8081.

Actuator delivery workers call PUT /actuators/{device_id}. POST /sites accepts
the same fixed layout for compatibility. Sensors
call GET /devices/{device_id}/telemetry. This module translates HTTP requests
into method calls on the single Environment object in environment.py.
"""

from __future__ import annotations

import json
import logging
import os
import signal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from configurations import logging_configuration  # noqa: F401
from environment.environment import Environment

logger = logging.getLogger(__name__)


def make_handler(environment: Environment):
    """Give every HTTP request access to the same Environment instance.

    A class defined inside a function can refer to ``environment`` from the
    surrounding function. This avoids making the simulation a global value.
    """

    class Handler(BaseHTTPRequestHandler):
        """Handle layout, applied actuator state and sensor reading routes."""

        def _json(self, status: int, body: dict) -> None:
            """Send a Python dictionary as an HTTP response containing JSON."""

            # HTTP sends bytes. Convert the dictionary to JSON text, then
            # encode that text as UTF-8 bytes for the response body.
            payload = json.dumps(body).encode("utf-8")

            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            # The client uses this byte count to know where the body ends.
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _body(self) -> object:
            """Read and decode a bounded JSON request body."""

            # A client announces its body size in Content-Length. The limit
            # stops one request from making the server read an unlimited body.
            length = int(self.headers.get("Content-Length", "0"))

            if not 0 < length <= 8192:
                raise ValueError("Content-Length must be between 1 and 8192")

            # json.loads converts JSON text into Python values. The route
            # checks the resulting fields before changing Environment.
            return json.loads(self.rfile.read(length))

        def do_POST(self) -> None:
            """Accept the Application's room layout at POST /sites."""

            if self.path != "/sites":
                self._json(404, {"error": "Use POST /sites"})
                return

            try:
                body = self._body()

                # Require one rooms field so a typo cannot silently change
                # which devices belong to which room.
                if not isinstance(body, dict) or set(body) != {"rooms"}:
                    raise ValueError("Expected rooms")

                environment.set_disposition(body["rooms"])

            except (ValueError, json.JSONDecodeError) as exc:
                # 400 means the request data was invalid; no layout is saved.
                self._json(400, {"error": str(exc)})
                return

            self._json(200, {"result": "disposition_set"})

        def do_PUT(self) -> None:
            """Accept one actuator's applied power state from its worker."""

            # Split /actuators/ac1 into ["actuators", "ac1"]. urlsplit
            # separates a possible query string from the path first.
            parts = urlsplit(self.path).path.strip("/").split("/")

            if len(parts) != 2 or parts[0] != "actuators":
                self._json(404, {"error": "Use PUT /actuators/{device_id}"})
                return

            try:
                body = self._body()

                if not isinstance(body, dict) or set(body) != {"value"}:
                    raise ValueError("Expected value")

                # unquote decodes any percent-encoded characters in the ID.
                # Environment checks that the ID is a supported actuator and
                # that value is exactly a JSON boolean.
                environment.set_actuator_state(unquote(parts[1]), body["value"])

            except (ValueError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
                return

            self._json(200, {"result": "actuator_state_set"})

        def do_GET(self) -> None:
            """Return one sensor reading to the requesting sensor process."""

            parts = urlsplit(self.path).path.strip("/").split("/")

            if len(parts) != 3 or parts[0] != "devices" or parts[2] != "telemetry":
                self._json(404, {"error": "Use GET /devices/{device_id}/telemetry"})
                return

            try:
                # The Environment calculates any elapsed ticks just before
                # returning this value; sensors do not calculate it locally.
                value = environment.get_telemetry_value(unquote(parts[1]))

            except ValueError as exc:
                # 404 also covers an unknown sensor or a layout not yet sent.
                self._json(404, {"error": str(exc)})
                return

            self._json(200, {"value": value})

        def log_message(self, format: str, *args) -> None:
            """Write HTTP access messages through the shared project logger."""

            logger.info("HTTP %s", format % args)

    return Handler


def main() -> None:
    """Create the simulation and serve HTTP requests until interrupted."""

    signal.signal(signal.SIGTERM, signal.default_int_handler)

    # A container uses 0.0.0.0 to accept connections from other containers.
    # Environment variables allow the host and port to be changed at launch.
    host = os.environ.get("HTTP_HOST", "0.0.0.0")
    port = int(os.environ.get("HTTP_PORT", "8081"))

    # ThreadingHTTPServer can serve several sensors at once. All handlers
    # share this one Environment object, whose lock protects shared data.
    simulation = Environment()
    server = ThreadingHTTPServer((host, port), make_handler(simulation))
    logger.info("Environment listening on %s:%s", host, port)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        # Always release the port, including after Ctrl+C during local use.
        server.server_close()


if __name__ == "__main__":
    # Importing this module for tests does not start a server. Running it with
    # python -m environment.main does.
    main()
