CREATE TABLE ingestion_trace_events (
    trace_event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trace_id       UUID NOT NULL,
    event_id       UUID,
    stage          TEXT NOT NULL
                   CHECK (stage IN (
                       'mqtt_received',
                       'message_validated',
                       'message_rejected',
                       'queue_enqueued',
                       'queue_enqueue_failed',
                       'transform_started',
                       'transform_succeeded',
                       'transform_failed',
                       'database_write_started',
                       'database_inserted',
                       'database_duplicate',
                       'database_write_failed'
                   )),
    outcome        TEXT NOT NULL
                   CHECK (outcome IN (
                       'started',
                       'succeeded',
                       'rejected',
                       'duplicate',
                       'failed'
                   )),
    occurred_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    device_id      TEXT,
    worker_name    TEXT,
    duration_ms    BIGINT CHECK (duration_ms IS NULL OR duration_ms >= 0),
    error_type     TEXT,
    error_message  TEXT,
    details        JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX ix_ingestion_trace_event_time
    ON ingestion_trace_events (event_id, occurred_at);

CREATE INDEX ix_ingestion_trace_id_time
    ON ingestion_trace_events (trace_id, occurred_at);


CREATE TABLE telemetry_events (
    event_id      UUID PRIMARY KEY,
    device_id     TEXT NOT NULL,
    metric        TEXT NOT NULL
                  CHECK (metric IN ('temperature', 'pm25', 'smoke', 'leak')),
    observed_at   TIMESTAMPTZ NOT NULL,
    received_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    numeric_value NUMERIC,
    boolean_value BOOLEAN,
    unit          TEXT,
    raw_event     JSONB NOT NULL,

    CHECK (
        (
            metric IN ('temperature', 'pm25')
            AND numeric_value IS NOT NULL
            AND boolean_value IS NULL
        )
        OR
        (
            metric IN ('smoke', 'leak')
            AND numeric_value IS NULL
            AND boolean_value IS NOT NULL
        )
    )
);

CREATE INDEX ix_telemetry_device_metric_time
    ON telemetry_events (device_id, metric, observed_at DESC);

CREATE TABLE IF NOT EXISTS device_registrations (
    device_id TEXT PRIMARY KEY,
    registered_at TIMESTAMPTZ NOT NULL DEFAULT now()
);


-- ===== S09 Oil Registration (US-01, Thein) ==================================
-- Two stores for every accepted S09 event, both keyed by its source event_id:
--   s09_raw_events        the accepted JSON exactly as received (raw row)
--   s09_processed_events  typed value, unit, rule status and timestamp (SQL row)
CREATE TABLE s09_raw_events (
    event_id    TEXT PRIMARY KEY CHECK (event_id ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$'),
    run_id      TEXT NOT NULL CHECK (run_id ~ '^[A-Za-z0-9_-]{1,64}$'),
    device_id   TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('mqtt', 'api')),
    topic       TEXT,
    payload     JSONB NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX ix_s09_raw_run_time ON s09_raw_events (run_id, received_at);

CREATE TABLE s09_processed_events (
    source_event_id TEXT PRIMARY KEY REFERENCES s09_raw_events (event_id) ON DELETE CASCADE,
    run_id          TEXT NOT NULL,
    device_id       TEXT NOT NULL,
    record_kind     TEXT NOT NULL CHECK (record_kind IN ('reading', 'interlock')),
    sensor_field    TEXT,
    numeric_value   NUMERIC,
    unit            TEXT,
    transaction_id  TEXT,
    status          TEXT NOT NULL,
    alert           BOOLEAN NOT NULL DEFAULT false,
    observed_at     TIMESTAMPTZ NOT NULL,
    processed_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX ix_s09_processed_run_kind ON s09_processed_events (run_id, record_kind, observed_at DESC);

-- 900.0 -> '900', 12.50 -> '12.5': numbers inside status text.
CREATE FUNCTION s09_num(value NUMERIC) RETURNS TEXT
LANGUAGE sql IMMUTABLE AS $$ SELECT trim_scale(value)::text $$;

-- Deterministic rules: read one raw row, write at most one typed row.
CREATE FUNCTION s09_process(p_event_id TEXT) RETURNS TEXT
LANGUAGE plpgsql AS $$
DECLARE
    raw    s09_raw_events%ROWTYPE;
    p      JSONB;
    v      NUMERIC;
    level  NUMERIC;
    result TEXT;
BEGIN
    SELECT * INTO raw FROM s09_raw_events WHERE event_id = p_event_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 's09_process: no raw row for event %', p_event_id;
    END IF;

    -- Idempotent: an existing typed row is returned and never written twice.
    SELECT status INTO result FROM s09_processed_events WHERE source_event_id = p_event_id;
    IF FOUND THEN
        RETURN result;
    END IF;

    p := raw.payload;
    IF p ? 'sensor_field' THEN
        v := (p->>'value')::numeric;
        result := CASE p->>'sensor_field'
            WHEN 'tank_level'      THEN CASE WHEN v >= 900 THEN 'inlet_closed'  ELSE 'normal' END
            WHEN 'oil_temperature' THEN CASE WHEN v > 40   THEN 'cooling_on'    ELSE 'normal' END
            WHEN 'flow_rate'       THEN CASE WHEN v < 20   THEN 'pump_high'     ELSE 'normal' END
            WHEN 'pressure'        THEN CASE WHEN v > 300  THEN 'safety_closed' ELSE 'normal' END
        END;
        IF result IS NULL THEN
            RAISE EXCEPTION 's09_process: unknown sensor_field for event %', p_event_id;
        END IF;
        INSERT INTO s09_processed_events
            (source_event_id, run_id, device_id, record_kind, sensor_field, numeric_value, unit,
             status, alert, observed_at)
        VALUES (raw.event_id, raw.run_id, raw.device_id, 'reading', p->>'sensor_field', v, p->>'unit',
                result, result <> 'normal', (p->>'timestamp')::timestamptz);
    ELSIF p ? 'pressure_kpa' AND p ? 'tank_level_l' THEN
        -- US-02 S09-G05: pressure above 300 kPa or level at least 900 L closes valves.
        v := (p->>'pressure_kpa')::numeric;
        level := (p->>'tank_level_l')::numeric;
        result := CASE
            WHEN v > 300 AND level >= 900 THEN 'inlet and safety valves closed; flow 0 L/min'
            WHEN v > 300 THEN 'safety valve closed; flow 0 L/min'
            WHEN level >= 900 THEN 'inlet valve closed; tank level cannot increase'
            ELSE 'no interlock: valves open'
        END;
        INSERT INTO s09_processed_events
            (source_event_id, run_id, device_id, record_kind, numeric_value, unit, status, alert, observed_at)
        VALUES (raw.event_id, raw.run_id, raw.device_id, 'interlock', v, 'kPa',
                result, result <> 'no interlock: valves open', (p->>'timestamp')::timestamptz);
    ELSE
        RAISE EXCEPTION 's09_process: unsupported record for event %', p_event_id;
    END IF;
    RETURN result;
END
$$;

-- Clear only one synthetic run (typed rows go with their raw rows).
CREATE FUNCTION s09_reset_run(p_run_id TEXT) RETURNS INTEGER
LANGUAGE plpgsql AS $$
DECLARE
    removed INTEGER;
BEGIN
    DELETE FROM s09_raw_events WHERE run_id = p_run_id;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END
$$;
