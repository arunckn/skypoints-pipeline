-- REFERENCE (synced from config/*.yml by `skypoints init`)
CREATE TABLE IF NOT EXISTS ref.country (
    code       VARCHAR(5)  PRIMARY KEY,
    name       VARCHAR(64) NOT NULL,
    table_name VARCHAR(64) NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS ref.country_alias (
    alias        VARCHAR(64) PRIMARY KEY,
    country_code VARCHAR(5)  NOT NULL REFERENCES ref.country (code)
);
CREATE TABLE IF NOT EXISTS ref.tier (
    code VARCHAR(5)  PRIMARY KEY,
    name VARCHAR(32) NOT NULL
);
CREATE TABLE IF NOT EXISTS ref.tier_alias (
    alias     VARCHAR(32) PRIMARY KEY,
    tier_code VARCHAR(5)  NOT NULL REFERENCES ref.tier (code)
);

-- CORE (country tables are generated from ref.country: see skypoints.sqlgen)
-- member_directory = "which country is each member currently in". It makes latest-record-wins
-- and moves between countries cheap, and lets redemptions join without scanning every country table.
CREATE TABLE IF NOT EXISTS core.member_directory (
    member_id    VARCHAR(18) PRIMARY KEY,
    country_code VARCHAR(5)  NOT NULL,
    feed_date    DATE        NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.member_country_history (
    history_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    member_id           VARCHAR(18) NOT NULL,
    from_country        VARCHAR(5)  NOT NULL,
    to_country          VARCHAR(5)  NOT NULL,
    effective_feed_date DATE        NOT NULL,
    load_id             VARCHAR(128) NOT NULL,
    recorded_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.redemption (
    txn_id               VARCHAR(64) PRIMARY KEY,
    member_id            VARCHAR(18) NOT NULL,
    txn_date             DATE        NOT NULL,
    partner              VARCHAR(64),
    miles_redeemed       BIGINT      NOT NULL,
    status               VARCHAR(16),
    feed_date            DATE        NOT NULL,   -- feed that last touched the row (PENDING -> COMPLETED)
    first_seen_feed_date DATE        NOT NULL,
    load_id              VARCHAR(128) NOT NULL,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_core_redemption_member ON core.redemption (member_id);

-- DATA QUALITY / AUDIT
CREATE TABLE IF NOT EXISTS dq.load_audit (
    load_id        VARCHAR(128) PRIMARY KEY,
    kind           VARCHAR(16)  NOT NULL,        -- MEMBER | REDEMPTION
    source_system  VARCHAR(64),
    source_file    VARCHAR(512),
    feed_date      DATE,
    rows_raw       BIGINT,
    rows_valid     BIGINT,
    rows_rejected  BIGINT,
    rows_applied   BIGINT,
    rows_superseded BIGINT,
    status         VARCHAR(16)  NOT NULL,        -- RUNNING | SUCCEEDED | FAILED
    started_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    finished_at    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS dq.check_result (
    check_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_id      VARCHAR(128) NOT NULL,
    check_name   VARCHAR(64)  NOT NULL,
    severity     VARCHAR(8)   NOT NULL,          -- ERROR | WARN | INFO
    status       VARCHAR(8)   NOT NULL,          -- PASS | FAIL
    failed_count BIGINT       NOT NULL,
    total_count  BIGINT       NOT NULL,
    detail       TEXT,
    checked_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_dq_check_result_load ON dq.check_result (load_id);
