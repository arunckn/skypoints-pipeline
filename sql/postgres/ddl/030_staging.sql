-- STAGING: typed, cleaned, derived columns and per-row validation outcome.
-- Rejected rows stay here (is_valid = false, dq_errors says why) so nothing is silently dropped.
-- Types follow the design document. Deviations (see docs/DECISIONS.md):
--   * CHAR(n) -> VARCHAR(n): Postgres pads CHAR and Snowflake treats CHAR as VARCHAR anyway.
--   * Post_Code INT -> VARCHAR(10): INT drops leading zeros and cannot hold CA/UK style codes.
CREATE TABLE IF NOT EXISTS stg.member (
    load_id                VARCHAR(128) NOT NULL,
    source_system          VARCHAR(64)  NOT NULL,
    source_file            VARCHAR(512),
    feed_date              DATE         NOT NULL,
    line_no                BIGINT       NOT NULL,
    member_name            VARCHAR(255),
    member_id              VARCHAR(18),
    enrollment_date        DATE,
    last_flight_date       DATE,
    tier_code              VARCHAR(5),
    agent_name             VARCHAR(255),
    state                  VARCHAR(5),
    country_raw            VARCHAR(64),
    country_code           VARCHAR(5),
    post_code              VARCHAR(10),
    dob                    DATE,
    is_active              VARCHAR(1),
    member_type            VARCHAR(32),
    -- derived
    as_of_date             DATE,                 -- = feed_date, so results are reproducible on replay
    age_years              INTEGER,
    days_since_last_flight INTEGER,
    stale_member           BOOLEAN,
    -- validation outcome
    dq_errors              TEXT,                 -- ';'-separated codes; NULL = clean
    dq_warnings            TEXT,
    is_valid               BOOLEAN      NOT NULL,
    PRIMARY KEY (load_id, line_no)
);
CREATE INDEX IF NOT EXISTS ix_stg_member_member ON stg.member (member_id);

-- Flattened redemption transactions (one row per redemption element).
CREATE TABLE IF NOT EXISTS stg.redemption (
    load_id          VARCHAR(128) NOT NULL,
    line_no          BIGINT       NOT NULL,       -- document position in the raw feed
    item_idx         INTEGER      NOT NULL,       -- position inside redemptions[]
    feed_date        DATE         NOT NULL,
    member_id        VARCHAR(18),
    txn_id           VARCHAR(64),
    txn_date         DATE,
    partner          VARCHAR(64),
    miles_redeemed   BIGINT,
    status           VARCHAR(16),
    dq_errors        TEXT,
    dq_warnings      TEXT,
    is_valid         BOOLEAN      NOT NULL,
    PRIMARY KEY (load_id, line_no, item_idx)
);
