"""Publish readings from the 22 sensor instances at their own intervals."""

from __future__ import annotations

import argparse
import copy
import json
import logging
import signal
import sys
import time
from pathlib import Path
from urllib.error import URLError

from configurations import logging_configuration  # noqa: F401
from devices.gas_leak_sensor import GasLeakSensor
from devices.pm25_sensor import Pm25Sensor
from devices.sensor import TankSensor
from devices.smoke_sensor import SmokeSensor
from devices.temperature_sensor import TemperatureSensor
from configurations.constants import S09_RUN_ID
from configurations.device_registry import S09_TANK_ID

logger = logging.getLogger(__name__)


def create_sensors():
    """Create the 22 simulated sensors with their configured IDs."""

    # range stops before its second number: range(1, 10) gives 1..9.
    return (
        [TemperatureSensor(f"t{i}") for i in range(1, 10)]
        + [Pm25Sensor(f"pm{i}") for i in range(1, 10)]
        + [SmokeSensor(f"sm{i}") for i in range(1, 3)]
        + [GasLeakSensor(f"gl{i}") for i in range(1, 3)]
        + [TankSensor(S09_TANK_ID)]
    )


# --- S09 fixture injection through the simulator (US-01, Sai) ----------------
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "scenario-cases.yml"
NOT_TELEMETRY = {"command", "baseline", "prototype"}


def load_fixtures(path: Path = FIXTURES) -> dict:
    # scenario-cases.yml is written as JSON, which is also valid YAML.
    return json.loads(path.read_text(encoding="utf-8"))


def fixture_payload(cases: dict, target: str) -> tuple[str, dict]:
    """Accept a case ID (S09-C20) or fixture ID (S09-X20); return a copy."""
    fixture_id = target
    for case in cases["public_cases"]:
        if case["id"] == target:
            fixture_id = case["fixture_ids"][0]
    fixture = next((item for item in cases["fixtures"] if item["id"] == fixture_id), None)
    if fixture is None:
        raise ValueError(f"Unknown case or fixture: {target}")
    if fixture["kind"] in NOT_TELEMETRY:
        raise ValueError(f"{fixture_id} is a {fixture['kind']} fixture; it is not injected as telemetry")
    payload = copy.deepcopy(fixture["payload"])
    payload["run_id"] = S09_RUN_ID  # scope the copy to this run; event_id is preserved
    return fixture_id, payload


def apply_override(payload: dict, item: str) -> None:
    """--set value=899 stores the number 899; --set value=bad stores text."""
    field, separator, text = item.partition("=")
    if not separator or not field or field in ("event_id", "device_id", "run_id"):
        raise ValueError("--set needs FIELD=VALUE and cannot change event_id, device_id or run_id")
    try:
        payload[field] = json.loads(text)
    except json.JSONDecodeError:
        payload[field] = text


def malformed(payload: dict) -> str:
    """Return the JSON text with the value replaced by a bare word: not JSON."""
    text = json.dumps({**payload, "value": "__MALFORMED__"})
    return text.replace('"__MALFORMED__"', "bad")


def inject(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m sensors.main inject",
                                     description="Publish one S09 fixture through the private broker and Gateway.")
    parser.add_argument("target", help="case ID (S09-C20) or fixture ID (S09-X20)")
    parser.add_argument("--event-id", help="replace the fixture event_id (for a rerun)")
    parser.add_argument("--set", action="append", default=[], metavar="FIELD=JSON",
                        help="override one field for a boundary test, e.g. --set value=899 (repeatable)")
    parser.add_argument("--repeat", type=int, default=1, choices=range(1, 6), metavar="N",
                        help="F-01: publish the same event_id N times (1-5)")
    parser.add_argument("--raw", action="store_true",
                        help="US-06: send the fixture text with its value made unparseable (malformed JSON)")
    args = parser.parse_args(argv)
    fixture_id, payload = fixture_payload(load_fixtures(), args.target)
    if args.event_id:
        payload["event_id"] = args.event_id
    for item in args.set:
        apply_override(payload, item)

    sensor = TankSensor(S09_TANK_ID, client_id=f"s09-{S09_RUN_ID}-injector")
    sensor.start()
    try:
        if not sensor.connection.connected.wait(10):
            print(json.dumps({"fixture": fixture_id, "published": False, "error": "private broker unavailable"}))
            return 2
        body = malformed(payload) if args.raw else payload
        # F-01: identical deliveries keep the same event_id; QoS 1 may also do this.
        published = all(sensor.publish_payload(body) for _ in range(args.repeat))
        # Give QoS 1 time to complete before the process exits.
        time.sleep(1)
    finally:
        sensor.stop()
    print(json.dumps({"fixture": fixture_id, "event_id": payload.get("event_id"),
                      "device_id": payload.get("device_id"), "run_id": S09_RUN_ID,
                      "topic": sensor.topic, "copies": args.repeat, "published": published}))
    return 0 if published else 1


def main() -> None:
    """Connect the sensors and publish each one on its own schedule."""

    signal.signal(signal.SIGTERM, signal.default_int_handler)

    sensors = create_sensors()
    for sensor in sensors:
        sensor.start()
    # monotonic() is a steady timer for intervals, unlike wall-clock time,
    # which can jump if the computer's clock is adjusted.
    due = {sensor.id: time.monotonic() for sensor in sensors}
    logger.info("Sensors started: %s", ", ".join(sensor.id for sensor in sensors))
    try:
        while True:
            now = time.monotonic()
            for sensor in sensors:
                if now >= due[sensor.id]:
                    # publish_reading returns None while MQTT is disconnected.
                    try:
                        message = sensor.publish_reading()
                    except (OSError, URLError, ValueError, KeyError) as exc:
                        logger.warning("Reading %s from Environment failed: %s", sensor.id, exc)
                        message = None
                    if message is not None:
                        logger.info("%s -> %s", sensor.topic, message)
                        due[sensor.id] = now + sensor.interval_seconds
            # A short pause avoids a busy loop while keeping timing responsive.
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        for sensor in sensors:
            sensor.stop()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "inject":
        sys.exit(inject(sys.argv[2:]))
    main()
