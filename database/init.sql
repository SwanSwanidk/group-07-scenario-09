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

CREATE TABLE s09_raw_events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    topic TEXT,
    source TEXT NOT NULL DEFAULT 'mqtt',
    payload JSONB NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_s09_raw_events_run ON s09_raw_events (run_id);

CREATE TABLE s09_processed_events (
    source_event_id TEXT PRIMARY KEY REFERENCES s09_raw_events(event_id) ON DELETE CASCADE,
    run_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    sensor_field TEXT NOT NULL,
    numeric_value NUMERIC NOT NULL,
    unit TEXT NOT NULL,
    status TEXT NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_s09_processed_events_run_field_time
    ON s09_processed_events (run_id, sensor_field, observed_at DESC);

CREATE FUNCTION s09_process(p_event_id TEXT) RETURNS TEXT
LANGUAGE plpgsql AS $$
DECLARE
    raw s09_raw_events%ROWTYPE;
    field TEXT;
    reading NUMERIC;
    rule_status TEXT;
BEGIN
    SELECT * INTO STRICT raw FROM s09_raw_events WHERE event_id = p_event_id;
    field := raw.payload->>'sensor_field';
    reading := (raw.payload->>'value')::NUMERIC;

    IF field IS NULL OR reading IS NULL OR raw.payload->>'unit' IS NULL
       OR raw.payload->>'timestamp' IS NULL THEN
        RAISE EXCEPTION 'Missing required reading field for event %', p_event_id;
    END IF;

    CASE field
        WHEN 'tank_level' THEN
            rule_status := CASE WHEN reading >= 900 THEN 'inlet_closed' ELSE 'normal' END;
        WHEN 'oil_temperature' THEN
            rule_status := CASE WHEN reading > 40 THEN 'cooling_on' ELSE 'normal' END;
        WHEN 'flow_rate' THEN
            rule_status := CASE WHEN reading < 20 THEN 'pump_high' ELSE 'normal' END;
        WHEN 'pressure' THEN
            rule_status := CASE WHEN reading > 300 THEN 'safety_closed' ELSE 'normal' END;
        ELSE
            RAISE EXCEPTION 'Unsupported sensor field % for event %', field, p_event_id;
    END CASE;

    INSERT INTO s09_processed_events
        (source_event_id, run_id, device_id, sensor_field, numeric_value, unit, status, observed_at)
    VALUES
        (raw.event_id, raw.run_id, raw.device_id, field, reading, raw.payload->>'unit',
         rule_status, (raw.payload->>'timestamp')::TIMESTAMPTZ);
    RETURN rule_status;
END;
$$;

CREATE FUNCTION s09_reset_run(p_run_id TEXT) RETURNS VOID
LANGUAGE sql AS $$
    DELETE FROM s09_raw_events WHERE run_id = p_run_id;
$$;

