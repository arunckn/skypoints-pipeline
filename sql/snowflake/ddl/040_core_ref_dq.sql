CREATE TABLE IF NOT EXISTS ref.country (
    code VARCHAR(5) PRIMARY KEY, name VARCHAR(64) NOT NULL, table_name VARCHAR(64) NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS ref.country_alias (
    alias VARCHAR(64) PRIMARY KEY, country_code VARCHAR(5) NOT NULL REFERENCES ref.country (code)
);
CREATE TABLE IF NOT EXISTS ref.tier (code VARCHAR(5) PRIMARY KEY, name VARCHAR(32) NOT NULL);
CREATE TABLE IF NOT EXISTS ref.tier_alias (
    alias VARCHAR(32) PRIMARY KEY, tier_code VARCHAR(5) NOT NULL REFERENCES ref.tier (code)
);

CREATE TABLE IF NOT EXISTS core.member_directory (
    member_id    VARCHAR(18) PRIMARY KEY,
    country_code VARCHAR(5)  NOT NULL,
    feed_date    DATE        NOT NULL,
    updated_at   TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
);

CREATE TABLE IF NOT EXISTS core.member_country_history (
    history_id          NUMBER AUTOINCREMENT PRIMARY KEY,
    member_id           VARCHAR(18)  NOT NULL,
    from_country        VARCHAR(5)   NOT NULL,
    to_country          VARCHAR(5)   NOT NULL,
    effective_feed_date DATE         NOT NULL,
    load_id             VARCHAR(128) NOT NULL,
    recorded_at         TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
);

CREATE TABLE IF NOT EXISTS core.redemption (
    txn_id               VARCHAR(64) PRIMARY KEY,
    member_id            VARCHAR(18) NOT NULL,
    txn_date             DATE        NOT NULL,
    partner              VARCHAR(64),
    miles_redeemed       NUMBER      NOT NULL,
    status               VARCHAR(16),
    feed_date            DATE        NOT NULL,
    first_seen_feed_date DATE        NOT NULL,
    load_id              VARCHAR(128) NOT NULL,
    updated_at           TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
) CLUSTER BY (txn_date);

CREATE TABLE IF NOT EXISTS dq.load_audit (
    load_id VARCHAR(128) PRIMARY KEY, kind VARCHAR(16) NOT NULL, source_system VARCHAR(64),
    source_file VARCHAR(512), feed_date DATE, rows_raw NUMBER, rows_valid NUMBER,
    rows_rejected NUMBER, rows_applied NUMBER, rows_superseded NUMBER, status VARCHAR(16) NOT NULL,
    started_at TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP(), finished_at TIMESTAMP_LTZ
);

CREATE TABLE IF NOT EXISTS dq.check_result (
    check_id NUMBER AUTOINCREMENT PRIMARY KEY, load_id VARCHAR(128) NOT NULL,
    check_name VARCHAR(64) NOT NULL, severity VARCHAR(8) NOT NULL, status VARCHAR(8) NOT NULL,
    failed_count NUMBER NOT NULL, total_count NUMBER NOT NULL, detail VARCHAR,
    checked_at TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
);
