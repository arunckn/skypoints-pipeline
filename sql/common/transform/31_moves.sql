-- Members whose latest record puts them in a different country than the directory says: log the move.
-- Must run before the directory is updated and before the old-country rows are deleted.
INSERT INTO core.member_country_history (member_id, from_country, to_country, effective_feed_date, load_id)
SELECT a.member_id, d.country_code, a.country_code, a.feed_date, a.load_id
FROM tmp_apply a
JOIN core.member_directory d ON d.member_id = a.member_id
WHERE d.country_code <> a.country_code;
