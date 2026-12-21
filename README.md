# Scenario S09 · Oil Registration

Draft for Academic Affairs. Follow the assessment instructions published by the Course Leader for the actual submission and controlled exam.

The source baseline is the IoT Lesson 11 practical at course repository commit `c12a023caf30fb917d59215850617c53470d53b1`. It supplies simulated devices, Gateway, ingestion, PostgreSQL, FastAPI and the web dashboard. The added files support Scenario S09 evidence and CI, and the optional broker overlay changes only the application-side MQTT connection and topic namespace. The [scenario](SCENARIO.md) identifies the prototype work.

## Start the stack

Run from this repository root. Use Docker with Compose v2, Python 3.12 and Node 22 for the supplied checks. The [Compose file](compose.yaml) builds the [simulator](Dockerfile), [API](backend-api/Dockerfile), [ingestion](ingestion/Dockerfile) and [frontend](frontend-web/Dockerfile). It starts the Gateway, simulator, local broker, PostgreSQL and web/API services. Published MQTT, API and web endpoints bind to loopback by default. [Group settings](group.yml) record the defaults and the [workflow guide](GITHUB-ACTIONS.md) gives the test commands. Keep the settings and documented commands aligned when customising the interface.

```sh
docker compose up --build --wait
docker compose ps
docker compose exec postgres pg_isready -U telemetry -d telemetry
docker compose exec public-broker mosquitto_pub -h localhost -t healthcheck -m ok
```

Open [the API readiness endpoint](http://127.0.0.1:18000/api/v1/health) and [the dashboard](http://127.0.0.1:18080/).

If startup fails, check `docker compose ps` and `docker compose logs gateway ingestion postgres backend`. Check the port mappings and use the browser's API requests to distinguish an empty history from a failed read. Restart with `docker compose down` followed by the startup command. This retains SQL data. For a disposable test, start with `docker compose -p s09-replay up --build --wait` and finish with `docker compose -p s09-replay down --volumes`. This erases that test project's database.

## Seed synthetic data

These instructions exercise the Lesson 11 baseline.

PostgreSQL init and backend startup apply the [migrations](database/). Use **Device registration** to register `t1` and `ac1`. Wait for Gateway activation and temperature history.

To test ingestion at the Gateway output boundary, publish [the baseline temperature fixture](fixtures/baseline-temperature.json) using a fresh event UUID and current Unix timestamp in a temporary copy. On Linux or macOS a local MQTT client can publish using the following command. On Windows use the same client options with PowerShell syntax.

```sh
mosquitto_pub -h 127.0.0.1 -p 11883 -q 1 -t my-house/gw/out -f reading.json
```

## Inspect readings and actuator state

Use the dashboard ON/OFF controls to check the reported actuator state, freshness and Environment feedback. The [OpenAPI page](http://127.0.0.1:18000/api/doc) documents registration and actuator endpoints. Use `GET /api/v1/actuators` to inspect status and `POST /api/v1/actuators/ac1/commands` with `{"command":"set_power","value":true}` to send the baseline command.

```sh
docker compose exec postgres psql -U telemetry -d telemetry
```

In the SQL client, substitute the emitted UUID for the example UUID in both queries.

```sql
SELECT event_id, raw_event FROM telemetry_events
WHERE event_id = 'b57c2762-e14a-40c5-96b1-7dc765304841';
SELECT event_id, metric, numeric_value, unit, observed_at FROM telemetry_events
WHERE event_id = 'b57c2762-e14a-40c5-96b1-7dc765304841';
```

The baseline stores the raw JSON envelope and transformed fields on the same PostgreSQL row. Read history at `GET /api/v1/telemetry?device_id=synthetic-probe` and traces at `GET /api/v1/traces?event_id=<UUID>`. Refresh the dashboard and inspect the temperature history. The default history window is five minutes. To observe the end-to-end device path, register `t1` and use its Gateway-generated event ID from the history endpoint instead of injecting directly at the output.

## External MQTT baseline test

Use the provided [external overlay](compose.external.yaml) in a disposable project with simulated devices and synthetic readings. Use a fresh unpredictable alphanumeric run ID for each attempt. The Gateway, ingestion and control publisher use unique run-prefixed client IDs, broker `test.mosquitto.org:1883` and QoS 1. The application input and output are `iot-class/<run-id>/gw/in` and `iot-class/<run-id>/gw/out`. Keep credentials, protected data and physical equipment off the public broker. The public connection is a test transport.

Stop the default stack to free the ports. Run these POSIX shell commands, or set `$env:IOT_RUN_ID` to a random value in PowerShell and use the equivalent environment variable expansion.

```sh
export IOT_RUN_ID="$(python -c 'import uuid; print(uuid.uuid4().hex)')"
docker compose -p s09-external -f compose.yaml -f compose.external.yaml up --build --wait
mosquitto_sub -h test.mosquitto.org -p 1883 -i "observe-${IOT_RUN_ID}" -q 1 -t "iot-class/${IOT_RUN_ID}/gw/out" -v
```

With the independent subscriber running, register `t1` and wait for its telemetry envelope. Match an observed UUID to the raw JSON, typed SQL and dashboard API results using the queries above. In a second terminal, a direct ingestion probe can publish a fresh fixture with `mosquitto_pub -h test.mosquitto.org -p 1883 -i "inject-${IOT_RUN_ID}" -q 1 -t "iot-class/${IOT_RUN_ID}/gw/out" -f reading.json`. Identify which observations came from the Gateway and which came from the injector. Record broker, topic, UUID, raw/SQL/UI results and limitations in group-answer YAML. Stop the independent subscriber and run `docker compose -p s09-external -f compose.yaml -f compose.external.yaml down --volumes` at the end of this disposable test. The local CI run uses the local broker.

## Oil Registration transport

For the assessed prototype, adapt the application-side transport to `test.mosquitto.org:1883` with QoS 1 and UTF-8 JSON. Set a fresh synthetic run ID and use `128-354/s09/{run_id}/telemetry/{device_id}`, `128-354/s09/{run_id}/command/{device_id}` and `128-354/s09/{run_id}/state/{device_id}`. Assign each participant a distinct `s09-{run_id}-{role}` client ID. Use the observer role to subscribe independently to the scoped topics and record topic, timestamp, payload and event ID. The external baseline above continues to use its `iot-class/<run-id>/gw/out` topic.

Document the prototype injection, raw and processed lookups, 390 px browser view, authorised command, separate reported state referencing the command ID, and run-scoped reset. Use the [synthetic cases](fixtures/scenario-cases.yml) and preserve the observables when adapting the baseline.

## Project materials

- [Simulator configuration](configurations/) and source for [devices](devices/), [sensors](sensors/), [actuators](actuators/), [Environment](environment/), [Gateway](gateway/), [ingestion](ingestion/), [API](backend-api/) and [dashboard](frontend-web/)

- [Student guide](STUDENT-GUIDE.md), [scenario stories](SCENARIO.md), [synthetic cases](fixtures/scenario-cases.yml) and [rubric](RUBRIC.md)
- [AI evidence guide](AI-EVIDENCE.md) and [YAML schemas and examples](template/)
- [GitHub Actions guide](GITHUB-ACTIONS.md), [PR workflow](.github/workflows/check-project.yml) and [merge workflow](.github/workflows/build-submission.yml)
- [Device dependencies](requirements.txt), [API dependencies](backend-api/requirements.txt), [ingestion dependencies](ingestion/requirements.txt), [CI dependencies](requirements-ci.txt) and [baseline tests](tests/)
- [Student validation](tools/validate.py) and [build, runtime and ZIP command](tools/project.py). The merge generates `evidence/run.yml`, `evidence/runtime.yml` and `evidence/tests.yml`.

## S09 runbook (Group 7)

Every S09 check below follows the same path as the component flow: simulator (Sensor clients) → private MQTT broker → Gateway → public MQTT broker → ingestion → PostgreSQL → Backend API → Frontend. Commands travel Frontend → Backend API → public broker → Gateway → private broker → Actuator clients, and state reports come back the same way.

### Run ID, topics and client IDs

Pick one run ID per attempt and use it in every terminal. The local stack uses `local` when `IOT_RUN_ID` is not set.

```sh
export IOT_RUN_ID="$(python -c 'import uuid; print(uuid.uuid4().hex)')"   # PowerShell: $env:IOT_RUN_ID = ...
```

| Topic | Publisher | Subscriber |
| --- | --- | --- |
| `128-354/s09/{run_id}/telemetry/TANK-01` | Gateway (`s09-{run_id}-gateway`) | ingestion (`s09-{run_id}-ingestion-1`) |
| `128-354/s09/{run_id}/command/TANK-01` | Backend API (`s09-{run_id}-backend`) | Gateway |
| `128-354/s09/{run_id}/state/TANK-01` | Gateway | Backend API |

All S09 messages are UTF-8 JSON at QoS 1. With `compose.external.yaml` the public broker is `test.mosquitto.org:1883`.

### Start and register TANK-01

```sh
docker compose down --volumes          # once after pulling S09 changes: init.sql runs only on a new database
docker compose up --build --wait
curl -X POST http://127.0.0.1:18000/api/v1/registrations -H 'Content-Type: application/json' -d '{"device_id":"TANK-01"}'
```

The Gateway admits TANK-01 a few seconds after registration (Device registration → Gateway activation shows Active).

### Independent observer (keep it running in its own terminal)

```sh
# Local broker
docker compose exec public-broker mosquitto_sub -h localhost -i "s09-${IOT_RUN_ID:-local}-observer" -q 1 -v -F '%I %t %p' -t "128-354/s09/${IOT_RUN_ID:-local}/#"
# External broker
mosquitto_sub -h test.mosquitto.org -p 1883 -i "s09-${IOT_RUN_ID}-observer" -q 1 -v -F '%I %t %p' -t "128-354/s09/${IOT_RUN_ID}/#"
```

Each line shows the receive time, topic and JSON payload, including `event_id`.

### Inject a case through the simulator

```sh
docker compose exec sensors python -m sensors.main inject S09-C20                       # case ID
docker compose exec sensors python -m sensors.main inject S09-X20 --event-id s09-trace-01-r2   # fixture ID, rerun with a new event ID
```

The command prints the fixture, `event_id`, `device_id`, `run_id`, topic and whether the publish succeeded. The fixture `event_id` and `device_id` are preserved; `run_id` is set to the current run.

### Read-only raw and SQL lookups by event ID

```sh
docker compose exec -e PGOPTIONS='-c default_transaction_read_only=on' postgres psql -U telemetry -d telemetry
```

```sql
-- Raw row: accepted payload and receive timestamp (no row = not accepted)
SELECT event_id, payload, received_at FROM s09_raw_events WHERE event_id = 's09-trace-01';
-- SQL row: typed value, unit, rule status and timestamps
SELECT source_event_id, sensor_field, numeric_value, unit, status, observed_at, processed_at
FROM s09_processed_events WHERE source_event_id = 's09-trace-01';
```

API: `GET http://127.0.0.1:18000/api/v1/s09/events/s09-trace-01` returns the raw and SQL rows side by side; `GET /api/v1/s09/latest` returns the newest reading per field.

### Phone view (390 px)

The S09 dashboard is its own page, separate from the starter lab: `http://127.0.0.1:18080/s09.html`. Open `http://127.0.0.1:18080/s09.html?event=s09-trace-01#lookup`. In Chrome DevTools, turn on the device toolbar and set the width to 390 px. **Event lookup** shows the same source event ID, value, unit and status as the SQL row. **Tank overview** refreshes every 5 seconds. TANK-01 and its four actuators are registered under **Devices** on that page; the starter lab page (`/`) lists only the starter devices.

### Reset one run only

```sh
docker compose exec postgres psql -U telemetry -d telemetry -c "SELECT s09_reset_run('${IOT_RUN_ID:-local}');"
```

This deletes the raw rows of that run and, with them, their SQL rows. Other runs and the baseline tables are untouched.

### US-01 · AC-01 · S09-C20 / S09-X20

1. Reset the run and check that `s09-trace-01` has no raw or SQL row.
2. Start the observer, then run `inject S09-C20`.
3. Expected: the observer shows one message on `.../telemetry/TANK-01` with `event_id` `s09-trace-01`; one raw row; one SQL row with `tank_level`, `900`, `L`, `inlet_closed`; the phone view shows the same ID, value, unit and `inlet_closed = true`.

### Operator token (command permission)

Only the **operator** role may send TANK-01 commands. Create a git-ignored `.env` file once; Compose reads it automatically:

```sh
printf 'S09_OPERATOR_TOKEN=%s\n' "$(python -c 'import secrets; print(secrets.token_urlsafe(24))')" > .env
docker compose up --build --wait
```

Never commit `.env`, paste the token into evidence, or put it in MQTT payloads. Without a token the API answers 503; a missing or wrong token gets 401. The old ON/OFF route refuses the four safety actuators with 403.

Register the actuators once (or use Device registration in the dashboard):

```sh
for id in INLET-01 COOL-01 PUMP-01 SAFETY-01; do
  curl -s -X POST http://127.0.0.1:18000/api/v1/registrations -H 'Content-Type: application/json' -d "{\"device_id\":\"$id\"}"; echo
done
```

### Send a command and read the reported state

```sh
TOKEN=$(sed -n 's/^S09_OPERATOR_TOKEN=//p' .env)
curl -s -X POST http://127.0.0.1:18000/api/v1/s09/commands -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"device_id":"TANK-01","command":"close inlet"}'
```

The API answers `202` with `command_id`, `actuator_id` and `requested_state`. That is acceptance only. The observer then shows two separate messages:

| Topic | Payload (main fields) |
| --- | --- |
| `.../command/TANK-01` | `event_id` = `command_id`, `run_id`, `device_id`, `command`, `role: operator`, `issued_at` |
| `.../state/TANK-01` | `type: state`, `event_id` (report ID), `actuator_id`, `state` (closed/on/high/closed), `value`, `command_id` (same as the command), `effect`, `environment_sync`, `timestamp` |

A refused command appears on the state topic as `type: command_rejected` with a `reason`. Commands: `close inlet` / `open inlet`, `cool` / `stop cooling`, `increase pump speed` / `normal pump speed`, `close safety valve` / `open safety valve`.

Timeouts: a command stays pending for at most 10 s, then shows "timed out"; a reported state is "fresh" for 15 s; Gateway registration admission lasts 6 s between polls; the API waits 2 s for broker acknowledgement.

### US-02 · AC-02 to AC-06

| AC | Inject | Command | Expected report | Expected effect (next TANK-01 reading) |
| --- | --- | --- | --- | --- |
| AC-02 S09-C01 | `inject S09-C01` | `close inlet` | INLET-01 `closed` | `tank_level` stops rising |
| AC-03 S09-C02 | `inject S09-C02` | `cool` | COOL-01 `on` | `oil_temperature` 42 → 40 deg C |
| AC-04 S09-C03 | `inject S09-C03` | `increase pump speed` | PUMP-01 `high` | `flow_rate` 15 → 20 L/min |
| AC-05 S09-C04 | `inject S09-C04` | `close safety valve` | SAFETY-01 `closed` | `flow_rate` → 0 L/min |
| AC-06 S09-C09 | `inject S09-C09` | `close inlet` and `close safety valve` | both `closed` | SQL status `inlet and safety valves closed; flow 0 L/min` |

Adjacent boundaries for AC-06 (reset the run first, then inject with your own event IDs):

```sh
docker compose exec sensors python -m sensors.main inject S09-X09 --event-id s09-rule-09-b1 --set pressure_kpa=300 --set tank_level_l=899
```

The SQL rule gives `safety valve closed; flow 0 L/min` for 310/899, `inlet valve closed; tank level cannot increase` for 300/900 and `no interlock: valves open` for 300/899.

### US-03 · AC-07 to AC-09 (receipts, dispatches and balance)

Reset the run first so the stored-transaction balance starts at the synthetic opening stock of 500 L (`s09_tank_settings`).

| AC | Inject | Expected SQL/browser status |
| --- | --- | --- |
| AC-07 S09-C05 | `inject S09-C05` | `TX-RECEIPT-01 records receipt 100 L` |
| AC-08 S09-C06 | `inject S09-C06` | `balance 550 L = 500 + 100 - 50 L` |
| AC-09 S09-C07 | `inject S09-C07` | `TX-DISPATCH-01 records authorised dispatch 50 L` |

After AC-07 and AC-09, **Receipts, dispatches and balance** in the phone view shows `Balance from stored movements: balance 550 L = 500 + 100 - 50 L`, the same figure as AC-08.

Adjacent boundaries (new event IDs; reset between runs if you reuse transaction IDs):

```sh
docker compose exec sensors python -m sensors.main inject S09-C05 --event-id s09-rule-05-b1 --set volume_l=0                 # rejected by ingestion: volume_l must be greater than 0
docker compose exec sensors python -m sensors.main inject S09-C06 --event-id s09-rule-06-b1 --set dispatch_l=600             # balance 0 L = 500 + 100 - 600 L
docker compose exec sensors python -m sensors.main inject S09-C07 --event-id s09-rule-07-b1 --set role=viewer --set transaction_id=TX-DISPATCH-02   # dispatch rejected: role viewer is not authorised
docker compose exec sensors python -m sensors.main inject S09-C05 --event-id s09-rule-05-b2                                  # same TX-RECEIPT-01 again: rejected, not counted
```

```sql
SELECT source_event_id, record_kind, transaction_id, numeric_value, unit, status, alert
FROM s09_processed_events WHERE run_id = 'local' AND record_kind IN ('receipt', 'dispatch', 'balance');
SELECT * FROM s09_balance('local');
```

Operators can also register a movement from the phone view (token required) or with `POST /api/v1/s09/transactions` and body `{"kind":"receipt","transaction_id":"TX-RECEIPT-02","volume_l":100}`. That path writes a raw row with `source = 'api'` and its SQL row in one transaction.

### US-04 · AC-10 · S09-C08 (discrepancy alert)

```sh
docker compose exec sensors python -m sensors.main inject S09-C08
```

Expected: SQL and browser status `TX-01 discrepancy alert: 10 L > 5 L` for source event `s09-rule-08`. In the phone view, **Discrepancy alerts** lists it, and **Find a transaction** with `TX-01` shows the same status. API: `GET /api/v1/s09/alerts?transaction_id=TX-01`.

Adjacent boundary: `inject S09-C08 --event-id s09-rule-08-b1 --set metered_volume_l=95` gives `TX-01 within tolerance: 5 L <= 5 L` (no alert); `--set metered_volume_l=94.9` gives `TX-01 discrepancy alert: 5.1 L > 5 L`.

```sql
SELECT source_event_id, transaction_id, numeric_value AS difference_l, status, alert, observed_at
FROM s09_processed_events WHERE record_kind = 'discrepancy' AND transaction_id = 'TX-01';
```

### US-05 · AC-11 · S09-C22 (command accepted, report matches, condition changes)

S09-X22 is a command fixture, so it is sent through the authorised API rather than injected as telemetry.

1. Observer running; INLET-01 registered and active; `.env` token set.
2. Send `close inlet` (curl above, or the TANK-01 controls in the phone view).
3. Record three separate observations, all with the same `command_id`:
   - API `202` response and the observer's `.../command/TANK-01` message (acceptance);
   - the observer's `.../state/TANK-01` message with `type: state`, `state: closed` and that `command_id` (actuator report);
   - the next `.../telemetry/TANK-01` `tank_level` reading, which stays at the same value from then on (simulated effect).
4. `GET /api/v1/s09/commands/{command_id}` (and the **Command** panel in the phone view) shows all three steps together.

```sql
SELECT command_id, command, actuator_id, requested_state, role, accepted_at, outcome, reported_state, report_event_id, reported_at
FROM s09_command_audit ORDER BY accepted_at DESC LIMIT 5;
```

The audit row is written before the command is published; if PostgreSQL is unavailable the API answers 503 and nothing is sent. Tokens are never stored or logged.

### US-06 · AC-12 · S09-C21 (rejected reading: where it failed)

```sh
docker compose exec sensors python -m sensors.main inject S09-C21          # value "bad": rejected by ingestion
docker compose exec sensors python -m sensors.main inject S09-C21 --raw --event-id s09-bad-02   # malformed JSON: rejected at the Gateway
```

Expected for `s09-bad-01`: the observer sees the message on `.../telemetry/TANK-01`; there is no raw row and no SQL row; `s09_rejections` and the phone lookup show `Rejected at ingestion validation: value must be a finite number`. For `s09-bad-02` the observer sees nothing, because the Gateway cannot read the JSON; its log has `rejected_at_gateway`.

Where to look, in flow order:

```sh
docker compose logs gateway   | grep rejected_at_gateway     # private broker -> Gateway
docker compose logs ingestion | grep '"s09"'                 # validated / rejected / processed / duplicate / sql_write_failed
```

```sql
SELECT event_id, stage, reason, rejected_at FROM s09_rejections WHERE event_id = 's09-bad-01';
SELECT count(*) FROM s09_raw_events WHERE event_id = 's09-bad-01';            -- expect 0
SELECT count(*) FROM s09_processed_events WHERE source_event_id = 's09-bad-01'; -- expect 0
```

Rejections store the reason only, never the rejected payload.

### US-07 · AC-17 · S09-C30 (time saved on a routine check)

Fixed task for both runs (S09-X30 baseline, S09-X31 prototype): *TANK-01 registered dispatch TX-01 is 100 L but metered dispatch is 90 L; threshold 5 L.* Correct answer: **TX-01 has a 10 L discrepancy alert.**

Setup (prototype only): reset the run, then `inject S09-C08` so TX-01 exists in SQL. Use the same operator, the same printed task card and the same stopwatch for both runs.

| Step | Baseline (manual) | Prototype |
| --- | --- | --- |
| Start | Stopwatch starts when the task card is shown | Same |
| Work | Operator compares the paper register (100 L) with the meter sheet (90 L), subtracts and compares with 5 L | Operator opens the phone view, types `TX-01` in **Find a transaction** |
| Stop | Operator states the correct answer | Operator reads `TX-01 discrepancy alert: 10 L > 5 L` aloud |

Record both measured times in seconds and `difference = prototype - baseline` in `evidence/cost-benefit.yml` (schema `template/cost-benefit.schema.yml`, requirement `S09-R30`). Until both runs are done, the times and the difference stay `null`. Annual benefit, net benefit and payback stay `null` unless the team has a sourced task frequency and labour cost.

## S09 failure investigations

Before each one: reset the run, confirm the event ID has no raw or SQL row, start the observer. After each one: record the observer lines, the raw/SQL queries, `docker compose ps`, the API response and the post-recovery query in `evidence/debugging.yml`.

### F-01 · AC-13 · S09-C23 (same event ID twice)

```sh
docker compose exec sensors python -m sensors.main inject S09-C23 --repeat 2
```

Expected: the observer shows two messages with `event_id` `s09-failure-01`; exactly one raw row with `duplicate_count = 1`; exactly one SQL row (`tank_level`, 900 L, `inlet_closed`); the ingestion log has one `"processed"` and one `"duplicate"` line; the phone lookup shows "1 repeated delivery recorded and ignored".

```sql
SELECT event_id, duplicate_count, last_duplicate_at FROM s09_raw_events WHERE event_id = 's09-failure-01';
SELECT count(*) FROM s09_processed_events WHERE source_event_id = 's09-failure-01';   -- expect 1
```

### F-02 · AC-14 · S09-C24 (one SQL write failure, then a fresh event)

```sh
P="docker compose exec postgres psql -U telemetry -d telemetry -c"
$P "INSERT INTO s09_write_faults (event_id) VALUES ('s09-failure-02');"              # 1. inject the write fault
docker compose exec sensors python -m sensors.main inject S09-C24                   # 2. failed ID
$P "DELETE FROM s09_write_faults WHERE event_id = 's09-failure-02';"                 # 3. restore writes
docker compose exec sensors python -m sensors.main inject S09-C24 --event-id s09-failure-02-fresh --set timestamp=2026-11-25T12:24:01Z   # 4. fresh ID
```

Expected: ingestion logs `"sql_write_failed"` for `s09-failure-02` with `missed unless explicitly replayed`. After step 3, `s09-failure-02` still has a raw row and **no** SQL row, so record it as **missed**. `s09-failure-02-fresh` has one raw and one SQL row. Nothing retries on its own.

```sql
SELECT r.event_id, r.received_at, p.status
FROM s09_raw_events r LEFT JOIN s09_processed_events p ON p.source_event_id = r.event_id
WHERE r.event_id IN ('s09-failure-02', 's09-failure-02-fresh');
```

Only if you choose to recover it, run the documented replay and record that you did:

```sh
docker compose exec ingestion python main.py replay s09-failure-02
```

Reset for a rerun: delete any leftover fault row, `SELECT s09_reset_run('...')`, confirm both IDs are absent, then repeat steps 1 to 4.

### F-03 · AC-15 · S09-C25 (invalid numeric field)

S09-X25 carries a valid 900 L, so the trigger changes the number:

```sh
docker compose exec sensors python -m sensors.main inject S09-C25 --set value=-1
docker compose exec sensors python -m sensors.main inject S09-C25 --event-id s09-failure-03-b --set value='"900"'   # number sent as text
```

Expected: the observer shows the message; the ingestion log has `"rejected"` with `tank_level must be between 0 and 1000 L` (or `value must be a finite number`); `s09_rejections` holds that reason; there is no raw row and no SQL row. The phone lookup shows the reason. The service keeps running (`docker compose ps`); a following valid inject (for example `inject S09-C20`) is processed normally.

Limits: tank_level 0-1000 L, oil_temperature -20-120 deg C, flow_rate 0-200 L/min, pressure 0-1000 kPa. PostgreSQL enforces the same limits with CHECK constraints.

### F-04 · AC-16 · S09-C26 (SQL read outage)

```sh
docker compose exec sensors python -m sensors.main inject S09-C26
curl -i http://127.0.0.1:18000/api/v1/s09/events/s09-failure-04     # 200, status inlet_closed
docker compose stop postgres                                         # trigger: SQL reads stop
curl -i http://127.0.0.1:18000/api/v1/s09/events/s09-failure-04     # 503
docker compose ps
docker compose start postgres && docker compose up --wait            # recovery
curl -i http://127.0.0.1:18000/api/v1/s09/events/s09-failure-04     # 200 again, same event
```

Expected during the outage: HTTP 503 with exactly `{"error":{"code":"service_unavailable","message":"Telemetry data is temporarily unavailable."}}`, with no host names, SQL text or credentials; the phone lookup shows "HTTP 503 — … The stored event is not lost". After restart the same `s09-failure-04` row is returned, because the data lives in the `postgres_data` volume. Do not inject other events during the outage: ingestion cannot write raw rows while PostgreSQL is stopped and will log `raw_write_failed`.
