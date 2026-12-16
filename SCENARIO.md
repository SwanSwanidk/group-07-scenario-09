# S09 · Oil Registration

Scenario ID: S09

An operator at a simulated depot reconciles deliveries against tank readings. The operator needs to see what was received and dispatched, catch a mismatch between a meter and the register, and confirm that equipment responded to a command.

The [Lesson 11 starter](README.md#start-the-stack) simulates connected-home devices, manual air-conditioner/fan commands, SQL telemetry and a browser view. Extend that pattern to a synthetic tank/transfer model with level, oil temperature, flow and pressure controls plus receipt, storage and dispatch transaction history, discrepancy alert and accountable safety commands. Implement the assessed behaviour as student work.

Use synthetic tank and transaction IDs only; no real company, customer, financial or regulated pipeline data.

Use US and AC codes in issues; cite case, requirement and fixture IDs from the [fixture matrix](fixtures/scenario-cases.yml). Record event IDs, expected and observed results and broker, raw, SQL, browser and log evidence. Use the seven US codes in the [group-answer record](template/group-answer.schema.yml).

## US-01 — Read current conditions from a phone

As an oil distribution operator, I want to see the latest readings on my phone so that I can decide where to act first.

Trace `S09-C20` · `S09-R20` · `S09-X20`.

```gherkin
Scenario: AC-01 S09-C20
  Given TANK-01 tank_level is 900 L with scoped synthetic event ID.
  When Publish fixed event; inspect independent MQTT observation, raw row, SQL row and phone view.
  Then One raw and one SQL row for s09-trace-01: tank_level = 900 L, inlet_closed = true; phone browser shows identical source event ID, value, unit and status.
```

## US-02 — Manage the simulated tank and transfer

As an oil distribution operator, I want to see how each device responds to level, temperature, flow or pressure so that I can verify the effect of a command.

Trace `S09-C01` · `S09-R01` · `S09-X01`.

```gherkin
Scenario: AC-02 S09-C01
  Given Synthetic TANK-01 reading satisfies level reaches 900 L.
  When Inject S09-X01 and issue close inlet through authorised network control.
  Then inlet valve reports closed; tank level cannot increase.
```

Trace `S09-C02` · `S09-R02` · `S09-X02`.

```gherkin
Scenario: AC-03 S09-C02
  Given Synthetic TANK-01 reading satisfies temperature above 40 deg C.
  When Inject S09-X02 and issue cool through authorised network control.
  Then cooling system reports on; oil temperature falls by 2 deg C.
```

Trace `S09-C03` · `S09-R03` · `S09-X03`.

```gherkin
Scenario: AC-04 S09-C03
  Given Synthetic TANK-01 reading satisfies flow below target 20 L/min.
  When Inject S09-X03 and issue increase pump speed through authorised network control.
  Then pump reports high; flow rises to 20 L/min.
```

Trace `S09-C04` · `S09-R04` · `S09-X04`.

```gherkin
Scenario: AC-05 S09-C04
  Given Synthetic TANK-01 reading satisfies pressure exceeds 300 kPa.
  When Inject S09-X04 and issue close safety valve through authorised network control.
  Then safety shut-off valve reports closed; transfer flow becomes 0 L/min.
```

Trace `S09-C09` · `S09-R09` · `S09-X09`.

```gherkin
Scenario: AC-06 S09-C09
  Given Fixed synthetic fields: {"pressure_kpa": 310, "tank_level_l": 900}.
  When Inject the fixture and inspect raw, SQL, browser and reported state; reset and test the adjacent boundary described by the rule.
  Then inlet and safety valves closed; flow 0 L/min; SQL/browser agree on source event ID and status.
```

## US-03 — Keep receipts, dispatches and balances traceable

As an oil distribution operator, I want to follow every registered movement so that I can account for the tank balance.

Trace `S09-C05` · `S09-R05` · `S09-X05`.

```gherkin
Scenario: AC-07 S09-C05
  Given Fixed synthetic fields: {"kind": "receipt", "transaction_id": "TX-RECEIPT-01", "volume_l": 100}.
  When Inject the fixture and inspect raw, SQL, browser and reported state; reset and test the adjacent boundary described by the rule.
  Then TX-RECEIPT-01 records receipt 100 L; SQL/browser agree on source event ID and status.
```

Trace `S09-C06` · `S09-R06` · `S09-X06`.

```gherkin
Scenario: AC-08 S09-C06
  Given Fixed synthetic fields: {"dispatch_l": 50, "opening_l": 500, "receipt_l": 100}.
  When Inject the fixture and inspect raw, SQL, browser and reported state; reset and test the adjacent boundary described by the rule.
  Then balance 550 L = 500 + 100 - 50 L; SQL/browser agree on source event ID and status.
```

Trace `S09-C07` · `S09-R07` · `S09-X07`.

```gherkin
Scenario: AC-09 S09-C07
  Given Fixed synthetic fields: {"kind": "dispatch", "role": "operator", "transaction_id": "TX-DISPATCH-01", "volume_l": 50}.
  When Inject the fixture and inspect raw, SQL, browser and reported state; reset and test the adjacent boundary described by the rule.
  Then TX-DISPATCH-01 records authorised dispatch 50 L; SQL/browser agree on source event ID and status.
```

## US-04 — Find a transfer discrepancy

As an oil distribution operator, I want an alert when metered and registered volumes differ beyond tolerance so that I know which transaction to reconcile.

Trace `S09-C08` · `S09-R08` · `S09-X08`.

```gherkin
Scenario: AC-10 S09-C08
  Given Fixed synthetic fields: {"metered_volume_l": 90, "registered_volume_l": 100, "threshold_l": 5, "transaction_id": "TX-01"}.
  When Inject the fixture and inspect raw, SQL, browser and reported state; reset and test the adjacent boundary described by the rule.
  Then TX-01 discrepancy alert: 10 L > 5 L; SQL/browser agree on source event ID and status.
```

## US-05 — Confirm the result of a remote command

As an oil distribution operator, I want a state report from the device so that I can verify the effect of an accepted command.

Trace `S09-C22` · `S09-R22` · `S09-X22`.

```gherkin
Scenario: AC-11 S09-C22
  Given Authorised operator and synthetic device.
  When Send network command and observe state topic and updated process value.
  Then Command accepted, actuator report matches and simulated condition changes.
```

## US-06 — Trace a reading and verify recovery

As a system operator, I want to find where a reading failed so that I can explain what happened and check that service has recovered.

Trace `S09-C21` · `S09-R21` · `S09-X21`.

```gherkin
Scenario: AC-12 S09-C21
  Given Required numeric value is missing.
  When Inject malformed JSON value through simulator.
  Then Rejected; no raw row and no SQL row for event ID.
```

### F-01 · Reliability investigation

Trace `S09-C23` · `S09-R23` · `S09-X23`.

```gherkin
Scenario: AC-13 S09-C23
  Given Clean synthetic run with known event-ID lookup.
  When Publish same event ID twice
  Then Exactly one raw and one SQL record; duplicate recorded without duplicate effect.
```

Inspect: Capture independent MQTT observation, raw/SQL event-ID queries, service status, safe API response and post-recovery query. Reset and rerun: Restore service/write path, clear only this synthetic run, restart from documented seed and rerun the same fixture.

### F-02 · Reliability investigation

Trace `S09-C24` · `S09-R24` · `S09-X24`.

```gherkin
Scenario: AC-14 S09-C24
  Given Clean run; failed and fresh event IDs absent from raw and SQL.
  When Inject one SQL write failure for failed ID, restore writes, query failed ID, then publish fresh post-restore ID.
  Then Failed ID: raw present, SQL absent (missed unless explicit documented replay is run). Fresh ID: one raw and one SQL row. Evidence states whether failed ID was missed or recovered; no implicit retry claim.
```

Inspect: Record independent MQTT observation, raw and SQL queries for both failed and fresh IDs, injected write error, restore action and any explicit replay command. Reset and rerun: Clear only the scoped synthetic run, restore database writes, verify both IDs absent, then run failed-write and fresh-event sequence again.

### F-03 · Reliability investigation

Trace `S09-C25` · `S09-R25` · `S09-X25`.

```gherkin
Scenario: AC-15 S09-C25
  Given Clean synthetic run with known event-ID lookup.
  When Publish invalid numeric field
  Then Rejected with reason; neither raw nor SQL row created.
```

Inspect: Capture independent MQTT observation, raw/SQL event-ID queries, service status, safe API response and post-recovery query. Reset and rerun: Restore service/write path, clear only this synthetic run, restart from documented seed and rerun the same fixture.

### F-04 · Reliability investigation

Trace `S09-C26` · `S09-R26` · `S09-X26`.

```gherkin
Scenario: AC-16 S09-C26
  Given Clean synthetic run with known event-ID lookup.
  When Stop SQL read or inject read failure
  Then API returns safe HTTP 503 without internal details; after restart, same event is readable.
```

Inspect: Capture independent MQTT observation, raw/SQL event-ID queries, service status, safe API response and post-recovery query. Reset and rerun: Restore service/write path, clear only this synthetic run, restart from documented seed and rerun the same fixture.

## US-07 — Measure the time saved on a routine check

As a team lead, I want to compare the manual task with the prototype so that I can judge whether the change saves staff time.

Trace `S09-C30` · `S09-R30` · `S09-X30` · `S09-X31`.

```gherkin
Scenario: AC-17 S09-C30
  Given Fixed synthetic task: TANK-01 registered dispatch TX-01 is 100 L but metered dispatch is 90 L; threshold 5 L. Correct answer: TX-01 has a 10 L discrepancy alert.
  When Present the identical task to the same role; time manual baseline and implemented prototype from task presentation to correct answer with the same stopwatch procedure.
  Then Record two observed elapsed times in s and their prototype-minus-baseline difference in s; answer is correct in both runs. Before execution, elapsed times and difference are null; annual net/payback remain null without sourced frequency/cost data.
```

## Workstreams

| Workstream | Handoff | Verification |
| --- | --- | --- |
| W1 · Device and gateway | Publish typed telemetry and accept scoped commands | S09-C01, S09-C23 (F-01) |
| W2 · Ingestion and raw storage | Broker event ID into accepted raw row | S09-C02, S09-C24 (F-02) |
| W3 · Processing and SQL | Raw event ID into typed SQL row | S09-C03, S09-C25 (F-03) |
| W4 · Dashboard and control | SQL result to browser and network command to reported effect | S09-C04, S09-C26 (F-04) |
| W5 · Failure and recovery | Orchestrate service boundaries and reset | S09-C20, S09-C30 (shared) |
| W6 · Reproducibility and cost | Two clean runs, comparison and ZIP | S09-C20, S09-C30 (shared) |

## Implementation and evidence

Connect to test.mosquitto.org:1883 using QoS 1 and UTF-8 JSON. Use a fresh synthetic run ID, namespace 128-354/s09/{run_id} and distinct client IDs s09-{run_id}-{role}. Use a separate subscriber to capture topic, timestamp, payload and event ID. Observe telemetry, commands and reported state separately.

In your project README, document the simulator CLI command or local HTTP POST for injecting a case and fixture with its device and event IDs. Give read-only queries for the raw payload and timestamp and for the processed SQL value, unit, status and timestamp. Explain how to find the same event at a 390 px browser viewport. Document command permissions, command and reported-state payloads, reset and timeouts. See [student guide](STUDENT-GUIDE.md), [rubric](RUBRIC.md), and [fixtures](fixtures/scenario-cases.yml).

For the cost experiment use the same operator, task presentation and stopwatch for baseline and prototype; record measured seconds and prototype minus baseline. Record actual development hours and supported cost inputs in `evidence/cost-benefit.yml`; leave unsupported projections null.

Use the [cost-benefit schema](template/cost-benefit.schema.yml) and [example](template/cost-benefit.example.yml) for S09-R30. Leave timings and their difference as YAML null until measured. Cite the source and type of each cost input and explain which missing inputs prevent projections.

Explain data collection, access, retention, deletion, command permissions and PDPA rights in the group-answer record. Keep credentials out of files, MQTT payloads and logs. Attribute material WebChat use in your individual AI-use evidence.
