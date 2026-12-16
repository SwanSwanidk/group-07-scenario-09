# Lesson 11 backend API

FastAPI serves the APIs on internal port `8000`; Compose publishes it at <http://localhost:18000/> by default. Nginx serves the dashboard at <http://localhost:18080/> and proxies `/api/` requests to FastAPI. API docs are `/api/doc`, OpenAPI JSON is `/api/openapi.json`. Compose sets `DATABASE_URL` and `PUBLIC_MQTT_HOST`/`PUBLIC_MQTT_PORT`. The application upgrades registration and personal-access schemas before readiness. The additive migration supports fresh and existing Lesson 11 databases, preserves telemetry/registrations, and seeds synthetic actors once without restoring grants removed later. Do not delete the volume to upgrade.

## Seven topic connections

The service stack demonstrates ingestion (Gateway to ingestion to PostgreSQL), validation (device payload and protected request checks), error handling (safe protected responses; ingestion write failures traced without retry/replay), event logging (pipeline traces separated from metadata-only access audits), telemetry storage (typed/raw events and deduplication preserved), personal access (actor-scoped reads), and sensitive access (a separate read requiring an additional grant).

## Existing registration, actuator and telemetry APIs

The registration table starts empty. `GET /api/v1/devices/catalogue` provides supported IDs and capabilities; it is an allow-list, not authentication. Register through the browser's **Device registration** form, which posts to `POST /api/v1/registrations`. Other service interfaces include `GET /api/v1/registrations`, `GET /api/v1/registrations/snapshot`, and `POST /api/v1/gateway/activation`. Do not use CLI or source edits to register devices.

`GET /api/v1/actuators` reports command and observed status. `POST /api/v1/actuators/{device_id}/commands` accepts `{"command":"set_power","value":true}` or `false` for a registered actuator. A `202` indicates publication accepted, not application; use observed status/freshness. Actuators report every five seconds; status is stale after fifteen seconds or disconnection, and commands time out after ten seconds without a matching report. Environment feedback retries every two seconds with a two-second timeout. There are no automatic control rules.

Telemetry remains read-only at `/api/v1/telemetry` and `/api/v1/telemetry/latest`; `/api/v1/traces` exposes ingestion traces and `/api/v1/health` reports health. Existing synthetic telemetry, traces, registration and control APIs remain public in this local demo and do not join personal records or expose access audits. Existing ingestion database failures are traced and not retried/replayed.

## Personal and sensitive records

Protected endpoints require `Authorization: Bearer <demo-credential>`:

- `GET /api/v1/personal-records?limit=20&offset=0`
- `GET /api/v1/personal-records/{person_id}`
- `GET /api/v1/personal-records/{person_id}/sensitive`

List bounds are limit 1–100 and offset 0–10000. UUIDs and query keys are validated. The backend resolves a fixed credential to a seeded actor; caller-supplied person, role or permission values never grant access. SQL binds actor/person/home scope for both list and item reads. Sensitive data is queried separately and requires the same scope plus an explicit stored grant. Responses use explicit DTOs; ordinary personal results omit the sensitive field entirely. Unknown and out-of-scope UUIDs return the same 404 envelope. Missing/invalid credentials return 401; invalid requests 400; database/dependency or required-audit failure 503. Errors do not expose SQL, request fragments or exception text. Protected responses include `Cache-Control: no-store` and a server-generated `X-Correlation-ID`.

The fictional fixture matrix is in the parent README. A1 (`lesson11-peter-granted`) reads Peter Parker's ordinary and sensitive records; A2 (`lesson11-peter-basic`) reads the same ordinary record but is denied the sensitive note; A3 (`lesson11-bruce-granted`) reads Bruce Wayne's records. These fixed credentials are public teaching values: anyone can impersonate the corresponding fixture actor. They are not production authentication. Fixture names and invented accommodation notes are not real personal data.

Each protected decision requires one committed audit write before a response releases data. Audit rows contain actor when resolved, action, opaque resource ID, decision/reason, UTC time and correlation ID, but not names, home details, note contents, credentials, bodies or raw exceptions. Audit failure fails closed with 503, including when a scoped query already returned data. The API has no audit-read route. Browser matrix and direct request examples are in the parent README.
