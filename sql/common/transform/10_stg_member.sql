-- RAW -> STAGING for one load. Set-based: no row loops, so it scales with the warehouse.
-- Does three jobs in one pass: type + clean, derive (Age, Stale_Member), validate (row-level).
-- Never drops a row: a failing row gets is_valid = false and dq_errors says why.
INSERT INTO stg.member (
    load_id, source_system, source_file, feed_date, line_no,
    member_name, member_id, enrollment_date, last_flight_date, tier_code, agent_name, state,
    country_raw, country_code, post_code, dob, is_active, member_type,
    as_of_date, age_years, days_since_last_flight, stale_member,
    dq_errors, dq_warnings, is_valid)
WITH cleaned AS (
    SELECT r.load_id, r.source_system, r.source_file, r.feed_date, r.line_no, r.parse_error,
           NULLIF(TRIM(r.member_name), '')       AS member_name,
           NULLIF(TRIM(r.member_id), '')         AS member_id,
           NULLIF(TRIM(r.enrollment_date), '')   AS enrollment_raw,
           NULLIF(TRIM(r.last_flight_date), '')  AS flight_raw,
           UPPER(NULLIF(TRIM(r.tier_code), ''))  AS tier_raw,
           NULLIF(TRIM(r.agent_name), '')        AS agent_name,
           UPPER(NULLIF(TRIM(r.state), ''))      AS state,
           UPPER(NULLIF(TRIM(r.country), ''))    AS country_raw,
           NULLIF(TRIM(r.post_code), '')         AS post_code,
           NULLIF(TRIM(r.dob), '')               AS dob_raw,
           UPPER(NULLIF(TRIM(r.is_active), ''))  AS is_active,
           NULLIF(TRIM(r.member_type), '')       AS member_type
    FROM raw.member_feed r
    WHERE r.load_id = '${load_id}'
      AND COALESCE(r.record_type, 'D') = 'D'
),
typed AS (
    SELECT c.*,
           ${enrollment_expr}                     AS enrollment_dt,
           ${flight_expr}                         AS flight_dt,
           ${dob_expr}                            AS dob_dt,
           ca.country_code                        AS country_code,
           COALESCE(ta.tier_code, c.tier_raw)     AS tier_code,
           t.code                                 AS tier_known
    FROM cleaned c
    LEFT JOIN ref.country_alias ca ON ca.alias = c.country_raw
    LEFT JOIN ref.tier_alias    ta ON ta.alias = c.tier_raw
    LEFT JOIN ref.tier          t  ON t.code   = COALESCE(ta.tier_code, c.tier_raw)
),
derived AS (
    SELECT ty.*,
           -- completed years: subtract one if the birthday has not happened yet in the as-of year
           CASE WHEN dob_dt IS NULL THEN NULL
                ELSE CAST(EXTRACT(YEAR FROM feed_date) - EXTRACT(YEAR FROM dob_dt)
                     - CASE WHEN (EXTRACT(MONTH FROM feed_date) * 100 + EXTRACT(DAY FROM feed_date))
                               < (EXTRACT(MONTH FROM dob_dt) * 100 + EXTRACT(DAY FROM dob_dt))
                            THEN 1 ELSE 0 END AS INTEGER)
           END AS age_calc,
           datediff('day', flight_dt, feed_date) AS days_calc
    FROM typed ty
),
checked AS (
    SELECT d.*,
           NULLIF(CONCAT_WS(';',
               CASE WHEN parse_error IS NOT NULL THEN 'MALFORMED_ROW' END,
               CASE WHEN member_name IS NULL THEN 'MISSING_MEMBER_NAME'
                    WHEN LENGTH(member_name) > 255 THEN 'MEMBER_NAME_TOO_LONG' END,
               CASE WHEN member_id IS NULL THEN 'MISSING_MEMBER_ID'
                    WHEN LENGTH(member_id) > ${max_id_len} THEN 'MEMBER_ID_TOO_LONG'
                    WHEN NOT regexp_like(member_id, '^(?:${id_pattern})$$') THEN 'BAD_MEMBER_ID' END,
               CASE WHEN enrollment_raw IS NULL THEN 'MISSING_ENROLLMENT_DATE'
                    WHEN enrollment_dt IS NULL THEN 'BAD_ENROLLMENT_DATE'
                    WHEN enrollment_dt > feed_date THEN 'FUTURE_ENROLLMENT_DATE' END,
               CASE WHEN flight_raw IS NOT NULL AND flight_dt IS NULL THEN 'BAD_FLIGHT_DATE'
                    WHEN flight_dt > feed_date THEN 'FUTURE_FLIGHT_DATE' END,
               CASE WHEN dob_raw IS NOT NULL AND dob_dt IS NULL THEN 'BAD_DOB'
                    WHEN age_calc IS NOT NULL AND (age_calc < ${min_age} OR age_calc > ${max_age}) THEN 'DOB_OUT_OF_RANGE' END,
               CASE WHEN country_raw IS NULL THEN 'MISSING_COUNTRY'
                    WHEN country_code IS NULL THEN 'UNKNOWN_COUNTRY' END
           ), '') AS err_str,
           NULLIF(CONCAT_WS(';',
               CASE WHEN tier_raw IS NULL THEN 'MISSING_TIER'
                    WHEN tier_known IS NULL THEN 'UNKNOWN_TIER' END,
               CASE WHEN agent_name IS NULL THEN 'MISSING_AGENT' END,
               CASE WHEN state IS NULL THEN 'MISSING_STATE' END,
               CASE WHEN dob_raw IS NULL THEN 'MISSING_DOB' END,
               CASE WHEN is_active IS NULL THEN 'MISSING_ACTIVE_FLAG'
                    WHEN is_active NOT IN (${active_flags}) THEN 'INVALID_ACTIVE_FLAG' END,
               CASE WHEN country_code IS NOT NULL AND country_raw <> country_code THEN 'COUNTRY_ALIAS_NORMALISED' END,
               CASE WHEN flight_dt IS NOT NULL AND enrollment_dt IS NOT NULL AND flight_dt < enrollment_dt
                    THEN 'FLIGHT_BEFORE_ENROLLMENT' END,
               CASE WHEN dob_dt IS NOT NULL AND enrollment_dt IS NOT NULL AND dob_dt > enrollment_dt
                    THEN 'DOB_AFTER_ENROLLMENT' END,
               CASE WHEN LENGTH(state) > 5 OR LENGTH(tier_code) > 5 OR LENGTH(post_code) > 10
                      OR LENGTH(agent_name) > 255 OR LENGTH(is_active) > 1 OR LENGTH(member_type) > 32
                    THEN 'FIELD_TRUNCATED' END
           ), '') AS warn_str
    FROM derived d
)
SELECT load_id, source_system, source_file, feed_date, line_no,
       LEFT(member_name, 255), LEFT(member_id, 18), enrollment_dt, flight_dt, LEFT(tier_code, 5),
       LEFT(agent_name, 255), LEFT(state, 5),
       LEFT(country_raw, 64), country_code, LEFT(post_code, 10), dob_dt, LEFT(is_active, 1), LEFT(member_type, 32),
       feed_date,
       age_calc,
       days_calc,
       CASE WHEN flight_dt IS NULL THEN ${stale_never_flown}
            WHEN days_calc > ${stale_days} THEN TRUE ELSE FALSE END,
       err_str, warn_str,
       CASE WHEN err_str IS NULL THEN TRUE ELSE FALSE END
FROM checked;
