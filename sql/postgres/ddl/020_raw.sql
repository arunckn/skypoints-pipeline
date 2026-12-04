-- RAW / LANDING: exactly what arrived, every field TEXT, nothing rejected at this layer.
-- Append-only, keyed by load_id so any load can be replayed or reprocessed.
-- At production volume: partition by feed_date (Postgres) / cluster by feed_date (Snowflake).
CREATE TABLE IF NOT EXISTS raw.member_feed (
    raw_id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_id          VARCHAR(128) NOT NULL,
    source_system    VARCHAR(64)  NOT NULL,
    source_file      VARCHAR(512),
    feed_date        DATE         NOT NULL,
    line_no          BIGINT       NOT NULL,
    record_type      VARCHAR(8),
    member_name      TEXT,
    member_id        TEXT,
    enrollment_date  TEXT,
    last_flight_date TEXT,
    tier_code        TEXT,
    agent_name       TEXT,
    state            TEXT,
    country          TEXT,
    post_code        TEXT,
    dob              TEXT,
    is_active        TEXT,
    member_type      TEXT,
    parse_error      TEXT,                       -- set by the adapter for structurally broken lines
    loaded_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_raw_member_feed_load ON raw.member_feed (load_id);

-- Redemption feed: the JSON document is stored untouched.
CREATE TABLE IF NOT EXISTS raw.redemption_feed (
    raw_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_id     VARCHAR(128) NOT NULL,
    source_file VARCHAR(512),
    feed_date   DATE         NOT NULL,
    line_no     BIGINT       NOT NULL,
    payload     JSONB        NOT NULL,
    loaded_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_raw_redemption_feed_load ON raw.redemption_feed (load_id);
