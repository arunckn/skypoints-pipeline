-- Keep the member -> country directory in step with the country tables (PostgreSQL, ON CONFLICT).
INSERT INTO core.member_directory (member_id, country_code, feed_date)
SELECT member_id, country_code, feed_date FROM tmp_apply
ON CONFLICT (member_id) DO UPDATE SET
    country_code = EXCLUDED.country_code, feed_date = EXCLUDED.feed_date, updated_at = CURRENT_TIMESTAMP
WHERE EXCLUDED.feed_date >= core.member_directory.feed_date;
