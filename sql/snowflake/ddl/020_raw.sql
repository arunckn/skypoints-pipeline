-- RAW / LANDING (Snowflake). All text, append-only, clustered by feed_date.
-- In production load with: COPY INTO raw.member_feed FROM @stage ... (see docs/ARCHITECTURE.md)
CREATE TABLE IF NOT EXISTS raw.member_feed (
    raw_id           NUMBER AUTOINCREMENT PRIMARY KEY,
    load_id          VARCHAR(128) NOT NULL,
    source_system    VARCHAR(64)  NOT NULL,
    source_file      VARCHAR(512),
    feed_date        DATE         NOT NULL,
    line_no          NUMBER       NOT NULL,
    record_type      VARCHAR(8),
    member_name      VARCHAR,
    member_id        VARCHAR,
    enrollment_date  VARCHAR,
    last_flight_date VARCHAR,
    tier_code        VARCHAR,
    agent_name       VARCHAR,
    state            VARCHAR,
    country          VARCHAR,
    post_code        VARCHAR,
    dob              VARCHAR,
    is_active        VARCHAR,
    member_type      VARCHAR,
    parse_error      VARCHAR,
    loaded_at        TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
) CLUSTER BY (feed_date);

CREATE TABLE IF NOT EXISTS raw.redemption_feed (
    raw_id      NUMBER AUTOINCREMENT PRIMARY KEY,
    load_id     VARCHAR(128) NOT NULL,
    source_file VARCHAR(512),
    feed_date   DATE         NOT NULL,
    line_no     NUMBER       NOT NULL,
    payload     VARIANT      NOT NULL,
    loaded_at   TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
) CLUSTER BY (feed_date);
