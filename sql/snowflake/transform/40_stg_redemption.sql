-- JSON -> flattened staging (Snowflake / VARIANT). NOT executed in this repo's local tests (no Snowflake
-- available here); it mirrors the verified PostgreSQL version in sql/postgres/transform/.
-- Run it in a Snowflake worksheet against a sample load before relying on it.
INSERT INTO stg.redemption (
    load_id, line_no, item_idx, feed_date, member_id, txn_id, txn_date, partner,
    miles_redeemed, status, dq_errors, dq_warnings, is_valid)
WITH flat AS (
    SELECT r.load_id, r.line_no, f.index AS item_idx, r.feed_date AS file_feed_date,
           NULLIF(TRIM(r.payload:member_id::STRING), '')   AS member_id,
           NULLIF(TRIM(r.payload:feed_date::STRING), '')   AS payload_feed_date,
           NULLIF(TRIM(f.value:txn_id::STRING), '')        AS txn_id,
           NULLIF(TRIM(f.value:txn_date::STRING), '')      AS txn_date_raw,
           NULLIF(TRIM(f.value:partner::STRING), '')       AS partner,
           NULLIF(TRIM(f.value:miles_redeemed::STRING), '') AS miles_raw,
           UPPER(NULLIF(TRIM(f.value:status::STRING), '')) AS status
    FROM raw.redemption_feed r,
         LATERAL FLATTEN(input => r.payload:redemptions) f
    WHERE r.load_id = '${load_id}'
),
typed AS (
    SELECT f.*,
           COALESCE(TRY_TO_DATE(f.payload_feed_date, 'YYYYMMDD'), f.file_feed_date) AS feed_dt,
           TRY_TO_DATE(f.txn_date_raw, 'YYYYMMDD') AS txn_dt,
           CASE WHEN REGEXP_LIKE(f.miles_raw, '^-?[0-9]{1,15}$$') THEN CAST(f.miles_raw AS NUMBER) END AS miles_n
    FROM flat f
),
checked AS (
    SELECT t.*,
           NULLIF(CONCAT_WS(';',
               CASE WHEN member_id IS NULL THEN 'MISSING_MEMBER_ID'
                    WHEN LENGTH(member_id) > ${max_id_len} THEN 'MEMBER_ID_TOO_LONG'
                    WHEN NOT REGEXP_LIKE(member_id, '^(?:${id_pattern})$$') THEN 'BAD_MEMBER_ID' END,
               CASE WHEN txn_id IS NULL THEN 'MISSING_TXN_ID'
                    WHEN LENGTH(txn_id) > 64 THEN 'TXN_ID_TOO_LONG' END,
               CASE WHEN txn_date_raw IS NULL THEN 'MISSING_TXN_DATE'
                    WHEN txn_dt IS NULL THEN 'BAD_TXN_DATE'
                    WHEN txn_dt > feed_dt THEN 'FUTURE_TXN_DATE' END,
               CASE WHEN miles_raw IS NULL THEN 'MISSING_MILES'
                    WHEN miles_n IS NULL THEN 'BAD_MILES'
                    WHEN miles_n <= 0 THEN 'NON_POSITIVE_MILES' END
           ), '') AS err_str,
           NULLIF(CONCAT_WS(';',
               CASE WHEN status IS NULL THEN 'MISSING_STATUS'
                    WHEN status NOT IN (${statuses}) THEN 'UNKNOWN_STATUS' END,
               CASE WHEN partner IS NULL THEN 'MISSING_PARTNER' END,
               CASE WHEN LENGTH(partner) > 64 OR LENGTH(status) > 16 THEN 'FIELD_TRUNCATED' END
           ), '') AS warn_str
    FROM typed t
)
SELECT load_id, line_no, item_idx, feed_dt, LEFT(member_id, 18), LEFT(txn_id, 64), txn_dt, LEFT(partner, 64),
       miles_n, LEFT(status, 16), err_str, warn_str,
       CASE WHEN err_str IS NULL THEN TRUE ELSE FALSE END
FROM checked;
