-- Keep the member -> country directory in step with the country tables.
MERGE INTO core.member_directory t
USING tmp_apply s
   ON t.member_id = s.member_id
WHEN MATCHED AND s.feed_date >= t.feed_date THEN UPDATE SET
    country_code = s.country_code, feed_date = s.feed_date, updated_at = CURRENT_TIMESTAMP
WHEN NOT MATCHED THEN INSERT (member_id, country_code, feed_date)
VALUES (s.member_id, s.country_code, s.feed_date);
