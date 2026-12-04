-- LATEST RECORD WINS (per load).
-- Recency order: feed_date, then last_flight_date, then position in file (later line wins).
-- The winner is chosen across ALL rows (valid or not). If the newest record is invalid we do NOT fall
-- back to an older valid one: that would publish stale data as current. The member is left untouched
-- and counted as LATEST_RECORD_REJECTED instead.
DROP TABLE IF EXISTS tmp_latest;
DROP TABLE IF EXISTS tmp_apply;

CREATE TEMPORARY TABLE tmp_latest AS
SELECT * FROM (
    SELECT s.*,
           ROW_NUMBER() OVER (PARTITION BY s.member_id
                              ORDER BY s.feed_date DESC, s.last_flight_date DESC NULLS LAST, s.line_no DESC) AS rn
    FROM stg.member s
    WHERE s.load_id = '${load_id}' AND s.member_id IS NOT NULL
) x
WHERE rn = 1;

-- Out-of-order protection: a late-arriving OLD file must not overwrite newer data already loaded.
CREATE TEMPORARY TABLE tmp_apply AS
SELECT l.*
FROM tmp_latest l
LEFT JOIN core.member_directory d ON d.member_id = l.member_id
WHERE l.is_valid
  AND (d.member_id IS NULL OR d.feed_date <= l.feed_date);
