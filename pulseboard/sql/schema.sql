CREATE SCHEMA IF NOT EXISTS pulseboard;
CREATE SCHEMA IF NOT EXISTS pulseboard_private;
REVOKE ALL ON SCHEMA pulseboard_private FROM PUBLIC;

CREATE TABLE IF NOT EXISTS pulseboard.records (
    source text NOT NULL CHECK (source IN ('oura', 'garmin')),
    endpoint text NOT NULL,
    record_id text NOT NULL,
    provider_id text,
    day date,
    measured_at timestamptz,
    body jsonb NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}',
    deleted boolean NOT NULL DEFAULT false,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, endpoint, record_id)
);
CREATE INDEX IF NOT EXISTS records_window ON pulseboard.records (source, endpoint, day);

CREATE TABLE IF NOT EXISTS pulseboard.measurements (
    source text NOT NULL,
    endpoint text NOT NULL,
    record_id text NOT NULL,
    field text NOT NULL,
    sample_index integer NOT NULL DEFAULT -1,
    metric text NOT NULL,
    measured_at timestamptz,
    day date,
    resolution text NOT NULL,
    value double precision,
    text_value text,
    unit text,
    kind text NOT NULL CHECK (kind IN ('measurement', 'estimate', 'score', 'context')),
    PRIMARY KEY (source, endpoint, record_id, field, sample_index),
    FOREIGN KEY (source, endpoint, record_id) REFERENCES pulseboard.records ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS measurements_time ON pulseboard.measurements (metric, measured_at);
CREATE INDEX IF NOT EXISTS measurements_day ON pulseboard.measurements (metric, day);

CREATE TABLE IF NOT EXISTS pulseboard.sync_state (
    endpoint text PRIMARY KEY,
    history_start date,
    next_day date,
    full_synced_at timestamptz,
    checked_at timestamptz,
    status text NOT NULL DEFAULT 'pending'
);
ALTER TABLE pulseboard.sync_state ADD COLUMN IF NOT EXISTS history_start date;
CREATE TABLE IF NOT EXISTS pulseboard_private.oauth (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    account_id text,
    token jsonb NOT NULL
);

CREATE OR REPLACE VIEW pulseboard.both_sources AS
SELECT m.*, r.provider_id, r.metadata
FROM pulseboard.measurements m
JOIN pulseboard.records r USING (source, endpoint, record_id)
WHERE NOT r.deleted;

-- Daily totals match by the provider's day. Instant readings match only at the exact timestamp.
-- Separate metrics/resolutions keep daily totals, interval counts and sleep samples apart.
CREATE OR REPLACE VIEW pulseboard.oura_preferred AS
SELECT m.* FROM pulseboard.both_sources m
WHERE (m.value IS NOT NULL OR m.text_value IS NOT NULL) AND (m.source = 'oura' OR NOT EXISTS (
    SELECT 1 FROM pulseboard.both_sources p
    WHERE p.source = 'oura' AND p.metric = m.metric AND p.resolution = m.resolution
      AND p.unit IS NOT DISTINCT FROM m.unit AND p.kind = m.kind
      AND (p.value IS NOT NULL OR p.text_value IS NOT NULL)
      AND CASE WHEN m.resolution = 'daily' THEN p.day = m.day
               ELSE p.measured_at = m.measured_at END
));
CREATE OR REPLACE VIEW pulseboard.garmin_preferred AS
SELECT m.* FROM pulseboard.both_sources m
WHERE (m.value IS NOT NULL OR m.text_value IS NOT NULL) AND (m.source = 'garmin' OR NOT EXISTS (
    SELECT 1 FROM pulseboard.both_sources p
    WHERE p.source = 'garmin' AND p.metric = m.metric AND p.resolution = m.resolution
      AND p.unit IS NOT DISTINCT FROM m.unit AND p.kind = m.kind
      AND (p.value IS NOT NULL OR p.text_value IS NOT NULL)
      AND CASE WHEN m.resolution = 'daily' THEN p.day = m.day
               ELSE p.measured_at = m.measured_at END
));

-- Call with an explicit reference time and window; no download times or synthetic samples.
CREATE OR REPLACE FUNCTION pulseboard.latest_within(as_of timestamptz, lookback interval)
RETURNS SETOF pulseboard.both_sources LANGUAGE sql STABLE AS $$
    SELECT DISTINCT ON (metric, resolution, unit, kind) *
    FROM pulseboard.both_sources
    WHERE lookback > interval '0' AND measured_at > as_of - lookback AND measured_at <= as_of
      AND (value IS NOT NULL OR text_value IS NOT NULL)
    ORDER BY metric, resolution, unit, kind, measured_at DESC,
             source, endpoint, record_id, field, sample_index
$$;
CREATE OR REPLACE VIEW pulseboard.latest_15_minutes AS
SELECT * FROM pulseboard.latest_within(now(), interval '15 minutes');
