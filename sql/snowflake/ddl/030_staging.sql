-- STAGING (Snowflake). PRIMARY KEY is informational in Snowflake (not enforced): uniqueness is
-- enforced by the pipeline (ROW_NUMBER dedupe + MERGE) and reported by the dq checks.
CREATE TABLE IF NOT EXISTS stg.member (
    load_id                VARCHAR(128) NOT NULL,
    source_system          VARCHAR(64)  NOT NULL,
    source_file            VARCHAR(512),
    feed_date              DATE         NOT NULL,
    line_no                NUMBER       NOT NULL,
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
    as_of_date             DATE,
    age_years              NUMBER(3,0),
    days_since_last_flight NUMBER,
    stale_member           BOOLEAN,
    dq_errors              VARCHAR,
    dq_warnings            VARCHAR,
    is_valid               BOOLEAN      NOT NULL,
    PRIMARY KEY (load_id, line_no)
) CLUSTER BY (feed_date);

CREATE TABLE IF NOT EXISTS stg.redemption (
    load_id          VARCHAR(128) NOT NULL,
    line_no          NUMBER       NOT NULL,
    item_idx         NUMBER       NOT NULL,
    feed_date        DATE         NOT NULL,
    member_id        VARCHAR(18),
    txn_id           VARCHAR(64),
    txn_date         DATE,
    partner          VARCHAR(64),
    miles_redeemed   NUMBER,
    status           VARCHAR(16),
    dq_errors        VARCHAR,
    dq_warnings      VARCHAR,
    is_valid         BOOLEAN      NOT NULL,
    PRIMARY KEY (load_id, line_no, item_idx)
) CLUSTER BY (feed_date);
