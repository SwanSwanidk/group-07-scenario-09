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
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    -- F-01: repeated deliveries of the same event_id are counted, not stored again.
    duplicate_count   INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
    last_duplicate_at TIMESTAMPTZ
);

CREATE INDEX ix_s09_raw_run_time ON s09_raw_events (run_id, received_at);

CREATE TABLE s09_processed_events (
    source_event_id TEXT PRIMARY KEY REFERENCES s09_raw_events (event_id) ON DELETE CASCADE,
    run_id          TEXT NOT NULL,
    device_id       TEXT NOT NULL,
    record_kind     TEXT NOT NULL CHECK (record_kind IN ('reading', 'interlock', 'receipt', 'dispatch', 'balance', 'discrepancy')),
    sensor_field    TEXT,
    numeric_value   NUMERIC,
    unit            TEXT,
    transaction_id  TEXT,
    status          TEXT NOT NULL,
    alert           BOOLEAN NOT NULL DEFAULT false,
    observed_at     TIMESTAMPTZ NOT NULL,
    processed_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    -- F-03: invalid numbers can never become stored data, even if a writer
    -- skipped validation. Same limits as ingestion/event_transformer.py.
    CONSTRAINT s09_reading_in_range CHECK (record_kind <> 'reading' OR CASE sensor_field
        WHEN 'tank_level'      THEN numeric_value BETWEEN 0 AND 1000 AND unit = 'L'
        WHEN 'oil_temperature' THEN numeric_value BETWEEN -20 AND 120 AND unit = 'deg C'
        WHEN 'flow_rate'       THEN numeric_value BETWEEN 0 AND 200 AND unit = 'L/min'
        WHEN 'pressure'        THEN numeric_value BETWEEN 0 AND 1000 AND unit = 'kPa'
        ELSE false END),
    CONSTRAINT s09_volume_not_negative CHECK (
        record_kind NOT IN ('receipt', 'dispatch', 'discrepancy') OR numeric_value >= 0)
);

CREATE INDEX ix_s09_processed_run_kind ON s09_processed_events (run_id, record_kind, observed_at DESC);

-- US-03: synthetic opening stock for the stored-transaction balance.
CREATE TABLE s09_tank_settings (
    device_id TEXT PRIMARY KEY,
    opening_l NUMERIC NOT NULL CHECK (opening_l >= 0)
);

INSERT INTO s09_tank_settings (device_id, opening_l) VALUES ('TANK-01', 500);

-- F-02: one documented SQL write fault per listed event_id. Insert a row to
-- inject the failure; delete it to restore writes. Not run-scoped on purpose.
CREATE TABLE s09_write_faults (
    event_id   TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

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
    tx     TEXT;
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

    -- F-02: injected SQL write failure for this event (raw row is already committed).
    IF EXISTS (SELECT 1 FROM s09_write_faults WHERE event_id = p_event_id) THEN
        RAISE EXCEPTION 's09_process: injected SQL write failure for event %', p_event_id;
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
    ELSIF p ? 'registered_volume_l' AND p ? 'metered_volume_l' AND p ? 'threshold_l' THEN
        -- US-04 S09-G04: alert when |registered - metered| is above the threshold.
        tx := p->>'transaction_id';
        v := abs((p->>'registered_volume_l')::numeric - (p->>'metered_volume_l')::numeric);
        level := (p->>'threshold_l')::numeric;
        result := CASE WHEN v > level
            THEN format('%s discrepancy alert: %s L > %s L', tx, s09_num(v), s09_num(level))
            ELSE format('%s within tolerance: %s L <= %s L', tx, s09_num(v), s09_num(level)) END;
        INSERT INTO s09_processed_events
            (source_event_id, run_id, device_id, record_kind, numeric_value, unit, transaction_id,
             status, alert, observed_at)
        VALUES (raw.event_id, raw.run_id, raw.device_id, 'discrepancy', v, 'L', tx,
                result, v > level, (p->>'timestamp')::timestamptz);
    ELSIF p->>'kind' IN ('receipt', 'dispatch') THEN
        -- US-03 S09-G01 / S09-G03: register one movement. alert = not counted.
        tx := p->>'transaction_id';
        v := (p->>'volume_l')::numeric;
        IF EXISTS (SELECT 1 FROM s09_processed_events
                   WHERE run_id = raw.run_id AND transaction_id = tx AND record_kind IN ('receipt', 'dispatch')) THEN
            result := format('%s rejected: transaction ID already recorded', tx);
        ELSIF p->>'kind' = 'receipt' THEN
            result := format('%s records receipt %s L', tx, s09_num(v));
        ELSIF p->>'role' = 'operator' THEN
            result := format('%s records authorised dispatch %s L', tx, s09_num(v));
        ELSE
            result := format('%s dispatch rejected: role %s is not authorised', tx, p->>'role');
        END IF;
        INSERT INTO s09_processed_events
            (source_event_id, run_id, device_id, record_kind, numeric_value, unit, transaction_id,
             status, alert, observed_at)
        VALUES (raw.event_id, raw.run_id, raw.device_id, p->>'kind', v, 'L', tx,
                result, result LIKE '%rejected%', (p->>'timestamp')::timestamptz);
    ELSIF p ? 'opening_l' AND p ? 'receipt_l' AND p ? 'dispatch_l' THEN
        -- US-03 S09-G02: balance = opening + receipt - dispatch.
        v := (p->>'opening_l')::numeric + (p->>'receipt_l')::numeric - (p->>'dispatch_l')::numeric;
        result := format('balance %s L = %s + %s - %s L', s09_num(v), s09_num((p->>'opening_l')::numeric),
                         s09_num((p->>'receipt_l')::numeric), s09_num((p->>'dispatch_l')::numeric));
        INSERT INTO s09_processed_events
            (source_event_id, run_id, device_id, record_kind, numeric_value, unit, status, alert, observed_at)
        VALUES (raw.event_id, raw.run_id, raw.device_id, 'balance', v, 'L', result, v < 0,
                (p->>'timestamp')::timestamptz);
    ELSE
        RAISE EXCEPTION 's09_process: unsupported record for event %', p_event_id;
    END IF;
    RETURN result;
END
$$;

-- US-06: where a reading failed. Reason only (no payload); not a raw or SQL row.
CREATE TABLE s09_rejections (
    rejection_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id     TEXT,
    run_id       TEXT NOT NULL,
    device_id    TEXT,
    stage        TEXT NOT NULL CHECK (stage IN ('ingestion_validation')),
    reason       TEXT NOT NULL,
    rejected_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX ix_s09_rejections_event ON s09_rejections (event_id, rejected_at);

-- US-05: accountable command record. Acceptance and the actuator's own report
-- are separate columns, correlated by command_id. No token is ever stored.
CREATE TABLE s09_command_audit (
    command_id      UUID PRIMARY KEY,
    run_id          TEXT NOT NULL,
    device_id       TEXT NOT NULL,
    actuator_id     TEXT NOT NULL,
    command         TEXT NOT NULL,
    requested_state TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role = 'operator'),
    accepted_at     TIMESTAMPTZ NOT NULL,
    outcome         TEXT NOT NULL DEFAULT 'accepted'
                    CHECK (outcome IN ('accepted', 'publication_failed', 'observed', 'rejected')),
    reported_state  TEXT,
    report_event_id UUID,
    reported_at     TIMESTAMPTZ
);

CREATE INDEX ix_s09_command_audit_run ON s09_command_audit (run_id, accepted_at DESC);

-- US-03: balance from stored, counted movements (alert = false) in one run.
CREATE FUNCTION s09_balance(p_run_id TEXT)
RETURNS TABLE (opening_l NUMERIC, receipts_l NUMERIC, dispatches_l NUMERIC, balance_l NUMERIC, status TEXT)
LANGUAGE sql STABLE AS $$
    WITH totals AS (
        SELECT (SELECT s.opening_l FROM s09_tank_settings s WHERE s.device_id = 'TANK-01') AS o,
               COALESCE(SUM(e.numeric_value) FILTER (WHERE e.record_kind = 'receipt' AND NOT e.alert), 0) AS r,
               COALESCE(SUM(e.numeric_value) FILTER (WHERE e.record_kind = 'dispatch' AND NOT e.alert), 0) AS d
        FROM s09_processed_events e
        WHERE e.run_id = p_run_id
    )
    SELECT o, r, d, o + r - d,
           format('balance %s L = %s + %s - %s L', s09_num(o + r - d), s09_num(o), s09_num(r), s09_num(d))
    FROM totals
$$;

-- Clear only one synthetic run (typed rows go with their raw rows).
CREATE FUNCTION s09_reset_run(p_run_id TEXT) RETURNS INTEGER
LANGUAGE plpgsql AS $$
DECLARE
    removed INTEGER;
BEGIN
    DELETE FROM s09_raw_events WHERE run_id = p_run_id;
    GET DIAGNOSTICS removed = ROW_COUNT;
    DELETE FROM s09_command_audit WHERE run_id = p_run_id;
    DELETE FROM s09_rejections WHERE run_id = p_run_id;
    RETURN removed;
END
$$;
