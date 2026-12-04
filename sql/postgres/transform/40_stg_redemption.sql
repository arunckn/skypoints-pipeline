-- JSON -> flattened staging (PostgreSQL / JSONB). One output row per element of redemptions[].
-- Snowflake twin: sql/snowflake/transform/40_stg_redemption.sql (LATERAL FLATTEN).
INSERT INTO stg.redemption (
    load_id, line_no, item_idx, feed_date, member_id, txn_id, txn_date, partner,
    miles_redeemed, status, dq_errors, dq_warnings, is_valid)
WITH flat AS (
    SELECT r.load_id, r.line_no, CAST(e.idx - 1 AS INTEGER) AS item_idx, r.feed_date AS file_feed_date,
           NULLIF(TRIM(r.payload ->> 'member_id'), '')   AS member_id,
           NULLIF(TRIM(r.payload ->> 'feed_date'), '')   AS payload_feed_date,
           NULLIF(TRIM(e.item ->> 'txn_id'), '')         AS txn_id,
           NULLIF(TRIM(e.item ->> 'txn_date'), '')       AS txn_date_raw,
           NULLIF(TRIM(e.item ->> 'partner'), '')        AS partner,
           NULLIF(TRIM(e.item ->> 'miles_redeemed'), '') AS miles_raw,
           UPPER(NULLIF(TRIM(e.item ->> 'status'), ''))  AS status
    FROM raw.redemption_feed r
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE WHEN jsonb_typeof(r.payload -> 'redemptions') = 'array'
             THEN r.payload -> 'redemptions' ELSE '[]'::jsonb END) WITH ORDINALITY AS e(item, idx)
    WHERE r.load_id = '${load_id}'
),
typed AS (
    SELECT f.*,
           COALESCE(try_to_date(f.payload_feed_date, 'YYYYMMDD'), f.file_feed_date) AS feed_dt,
           try_to_date(f.txn_date_raw, 'YYYYMMDD') AS txn_dt,
           CASE WHEN regexp_like(f.miles_raw, '^-?[0-9]{1,15}$$') THEN CAST(f.miles_raw AS BIGINT) END AS miles_n
    FROM flat f
),
checked AS (
    SELECT t.*,
           NULLIF(CONCAT_WS(';',
               CASE WHEN member_id IS NULL THEN 'MISSING_MEMBER_ID'
                    WHEN LENGTH(member_id) > ${max_id_len} THEN 'MEMBER_ID_TOO_LONG'
                    WHEN NOT regexp_like(member_id, '^(?:${id_pattern})$$') THEN 'BAD_MEMBER_ID' END,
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
