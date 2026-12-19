"""MQTT topics for the smart-home demonstration."""

import os

# An MQTT topic is a route for published messages. Devices use routes under
# this common prefix; /in and /out connect the application to the Gateway.
TOPIC_ROOT = "my-house/gw"
PUBLIC_RUN_ID = os.getenv("PUBLIC_MQTT_RUN_ID")
PUBLIC_TOPIC_ROOT = f"iot-class/{PUBLIC_RUN_ID}/gw" if PUBLIC_RUN_ID else TOPIC_ROOT
APPLICATION_IN = f"{PUBLIC_TOPIC_ROOT}/in"
APPLICATION_OUT = f"{PUBLIC_TOPIC_ROOT}/out"

# --- S09 Oil Registration transport (US-01, Sai) -----------------------------
# Every S09 message on the public broker lives under one run-scoped namespace:
#   128-354/s09/{run_id}/telemetry/{device_id}
#   128-354/s09/{run_id}/command/{device_id}
#   128-354/s09/{run_id}/state/{device_id}
# Compose passes IOT_RUN_ID as S09_RUN_ID; "local" is the offline default.
import re as _re

S09_RUN_ID = os.getenv("S09_RUN_ID") or PUBLIC_RUN_ID or "local"
if not _re.fullmatch(r"[A-Za-z0-9_-]{1,64}", S09_RUN_ID):
    # MQTT wildcards (+ #) or slashes in a run ID would leak into other topics.
    raise RuntimeError("S09_RUN_ID may contain only letters, digits, _ and -")
S09_NAMESPACE = f"128-354/s09/{S09_RUN_ID}"


def s09_topic(kind: str, device_id: str) -> str:
    """Build one scoped S09 topic, for example .../telemetry/TANK-01."""
    if kind not in ("telemetry", "command", "state"):
        raise ValueError("Unknown S09 topic kind")
    return f"{S09_NAMESPACE}/{kind}/{device_id}"


def s09_client_id(role: str) -> str:
    """Distinct client IDs on the public broker: s09-{run_id}-{role}."""
    return f"s09-{S09_RUN_ID}-{role}"


S09_TELEMETRY_FILTER = f"{S09_NAMESPACE}/telemetry/+"
S09_COMMAND_FILTER = f"{S09_NAMESPACE}/command/+"
S09_STATE_FILTER = f"{S09_NAMESPACE}/state/+"
