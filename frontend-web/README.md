# Lesson 11 browser dashboard

Nginx serves the dashboard on port 80 inside Compose and publishes at <http://localhost:18080/> by default. It proxies `/api/` to the backend, directly available at <http://localhost:18000/>. Start from the student repository root with `docker compose up --build -d`. Host ports can be changed with `LESSON11_WEB_PORT` and `LESSON11_API_PORT`; MQTT defaults to loopback port `11883`.

## Existing dashboard controls

The existing **Device registration** section loads supported devices and saved registrations. It starts empty; select a supported sensor or actuator and submit the form. Registration persists in PostgreSQL. Do not use CLI or code to register devices.

In **Manual actuator control**, use the ON/OFF controls after Gateway activation. The interface distinguishes saved registration, activation and observed actuator state. A command acknowledgement does not confirm application; the actuator must report the result. State reports arrive every five seconds and become stale after fifteen seconds or disconnection. A command times out after ten seconds without matching status. Environment delivery shows pending, synced or unknown. Environment computes the simulated readings; no automatic control rules run.

The dashboard shows stored telemetry and the Traces view supports filtering and stage inspection. Existing telemetry and registration persistence, as well as actuator/Environment restart behavior, are described in the parent [starter README](../README.md).

## Personal and sensitive access exercise

Open **Personal and sensitive access exercise**. The displayed labels and controls are:

- **Demo actor** selector: A1: P1 / H1, sensitive grant; A2: P1 / H1, no sensitive grant; A3: P2 / H2, sensitive grant.
- **Requested person UUID** field: P1 is `11000000-0000-4000-8000-000000000001`; P2 is `11000000-0000-4000-8000-000000000002`.
- **List my personal records**, **Read requested personal record**, and **Read requested sensitive note** buttons.
- **Ordinary personal result** and **Separate sensitive result** panels.

Try A1 with P1: list and ordinary read succeed, and the separate sensitive read succeeds. Select A2 and keep P1: ordinary access still succeeds, while sensitive access is denied. Select A1 and replace P1 with P2: the record is unavailable. A3 with P2 can read that person's ordinary and sensitive records. A nonexistent UUID has the same unavailable result as an out-of-scope ID. Switching actors clears prior personal/sensitive results; wait for the visible loading or error state to settle.

All fixtures are invented, including Peter Parker and Bruce Wayne and the example accommodation notes. The selector sends fixed public demo credentials; anyone can impersonate these fictional actors. This demonstrates backend scope and grants, not production authentication. Direct API requests enforce the same policy. Ordinary DTOs omit sensitive fields, and a successful protected response is withheld unless its metadata audit commits. Audit failure is shown as an unavailable service. Protected responses are not cached. Full API routes, errors and audit details are in the parent README and `../backend-api/README.md`.

Synthetic telemetry, traces, registration and control remain public in this local demo and are not joined to personal data or access audits. Ingestion database write failures are traced without retry or replay.
