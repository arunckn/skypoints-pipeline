-- Batch-level validations (row-level ones live in 10_stg_member.sql and are summarised per code by 21_row_code_check.sql).
-- Each statement writes one dq.check_result row for this load.

-- 1. Reconciliation: every raw detail row must be in staging (nothing silently lost).
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'ROW_RECONCILIATION', 'ERROR',
       CASE WHEN x.raw_rows = x.stg_rows THEN 'PASS' ELSE 'FAIL' END,
       ABS(x.raw_rows - x.stg_rows), x.raw_rows, 'raw detail rows vs staging rows'
FROM (SELECT (SELECT COUNT(*) FROM raw.member_feed
              WHERE load_id = '${load_id}' AND COALESCE(record_type, 'D') = 'D') AS raw_rows,
             (SELECT COUNT(*) FROM stg.member WHERE load_id = '${load_id}') AS stg_rows) x;

-- 2. Key uniqueness on the real key (member_id). Repeats are legal (a member can appear again) but are
--    resolved by latest-record-wins, so this is reported, not rejected.
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'KEY_UNIQUENESS_MEMBER_ID', 'WARN',
       CASE WHEN x.dupes = 0 THEN 'PASS' ELSE 'FAIL' END, x.dupes, x.total,
       'extra rows for a repeated member_id in this batch; resolved by latest-record-wins'
FROM (SELECT (SELECT COUNT(*) FROM stg.member WHERE load_id = '${load_id}' AND member_id IS NOT NULL) AS total,
             (SELECT COALESCE(SUM(c - 1), 0) FROM (SELECT COUNT(*) AS c FROM stg.member
                  WHERE load_id = '${load_id}' AND member_id IS NOT NULL
                  GROUP BY member_id HAVING COUNT(*) > 1) g) AS dupes) x;

-- 3. The design document marks Member Name as the key column. Names are not unique people, so this
--    is checked and reported; the table key is member_id (docs/DECISIONS.md D2).
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'KEY_UNIQUENESS_MEMBER_NAME', 'WARN',
       CASE WHEN x.shared = 0 THEN 'PASS' ELSE 'FAIL' END, x.shared, x.total,
       'member_name values shared by more than one distinct member_id'
FROM (SELECT (SELECT COUNT(*) FROM stg.member WHERE load_id = '${load_id}' AND member_name IS NOT NULL) AS total,
             (SELECT COUNT(*) FROM (SELECT member_name FROM stg.member
                  WHERE load_id = '${load_id}' AND member_name IS NOT NULL
                  GROUP BY member_name HAVING COUNT(DISTINCT member_id) > 1) g) AS shared) x;

-- 4. Same member_id arriving with different countries in one batch = a move (or a data error).
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'MEMBER_ID_MULTI_COUNTRY', 'WARN',
       CASE WHEN x.moved = 0 THEN 'PASS' ELSE 'FAIL' END, x.moved, x.total,
       'member_ids appearing under more than one country in this batch; latest record decides'
FROM (SELECT (SELECT COUNT(DISTINCT member_id) FROM stg.member WHERE load_id = '${load_id}' AND member_id IS NOT NULL) AS total,
             (SELECT COUNT(*) FROM (SELECT member_id FROM stg.member
                  WHERE load_id = '${load_id}' AND member_id IS NOT NULL AND country_code IS NOT NULL
                  GROUP BY member_id HAVING COUNT(DISTINCT country_code) > 1) g) AS moved) x;

-- 5. A column where every value is identical across a real-sized batch is almost always a defaulting bug
--    (the spec sample has the same DOB and enrollment date on every row).
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'SUSPICIOUS_CONSTANT_COLUMN', 'WARN', 'FAIL', c.rows_n, c.rows_n,
       'every non-null value of ' || c.col_name || ' is identical'
FROM (SELECT 'dob' AS col_name, COUNT(dob) AS rows_n, COUNT(DISTINCT dob) AS dist FROM stg.member WHERE load_id = '${load_id}'
      UNION ALL
      SELECT 'enrollment_date', COUNT(enrollment_date), COUNT(DISTINCT enrollment_date) FROM stg.member WHERE load_id = '${load_id}'
      UNION ALL
      SELECT 'last_flight_date', COUNT(last_flight_date), COUNT(DISTINCT last_flight_date) FROM stg.member WHERE load_id = '${load_id}') c
WHERE c.rows_n >= ${constant_min_rows} AND c.dist = 1;

-- 6. member_id length outliers vs the batch's most common length (spec sample: 6 digits, 5 digits, 4 digits).
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'MEMBER_ID_LENGTH_OUTLIER', 'WARN', 'FAIL', o.outliers, o.total,
       'member_id length differs from the batch norm of ' || CAST(o.norm AS VARCHAR) || ' characters'
FROM (SELECT (SELECT COUNT(*) FROM stg.member WHERE load_id = '${load_id}' AND member_id IS NOT NULL) AS total,
             n.norm AS norm,
             (SELECT COUNT(*) FROM stg.member WHERE load_id = '${load_id}' AND member_id IS NOT NULL
                  AND LENGTH(member_id) <> n.norm) AS outliers
      FROM (SELECT LENGTH(member_id) AS norm FROM stg.member
            WHERE load_id = '${load_id}' AND member_id IS NOT NULL
            GROUP BY LENGTH(member_id) ORDER BY COUNT(*) DESC, LENGTH(member_id) DESC LIMIT 1) n) o
WHERE o.total >= ${constant_min_rows} AND o.outliers > 0;

-- 7. Information: share of stale members in this batch.
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'STALE_MEMBER_COUNT', 'INFO', 'PASS', x.stale, x.total,
       'members with no flight in more than ${stale_days} days (or never flown) as of the feed date'
FROM (SELECT COUNT(*) AS total,
             COALESCE(SUM(CASE WHEN stale_member THEN 1 ELSE 0 END), 0) AS stale
      FROM stg.member WHERE load_id = '${load_id}' AND is_valid) x;
