-- Upsert this load's winners for ${country_code} into core.${table}.
-- PostgreSQL version using INSERT ... ON CONFLICT (works on 9.5+; MERGE needs 15+).
-- Snowflake twin: sql/snowflake/transform/33_country_merge.sql (MERGE).
-- The feed_date guard makes re-runs and out-of-order files harmless (idempotent, monotonic).
-- tmp_apply holds one row per member_id, so "cannot affect row a second time" cannot occur.
INSERT INTO core.${table} (
    member_id, member_name, enrollment_date, last_flight_date, tier_code, agent_name, state, country_code,
    post_code, dob, is_active, member_type, age_years, days_since_last_flight, stale_member, as_of_date,
    source_system, source_file, feed_date, load_id)
SELECT member_id, member_name, enrollment_date, last_flight_date, tier_code, agent_name, state, country_code,
       post_code, dob, is_active, member_type, age_years, days_since_last_flight, stale_member, as_of_date,
       source_system, source_file, feed_date, load_id
FROM tmp_apply
WHERE country_code = '${country_code}'
ON CONFLICT (member_id) DO UPDATE SET
    member_name = EXCLUDED.member_name, enrollment_date = EXCLUDED.enrollment_date,
    last_flight_date = EXCLUDED.last_flight_date, tier_code = EXCLUDED.tier_code,
    agent_name = EXCLUDED.agent_name, state = EXCLUDED.state, country_code = EXCLUDED.country_code,
    post_code = EXCLUDED.post_code, dob = EXCLUDED.dob, is_active = EXCLUDED.is_active,
    member_type = EXCLUDED.member_type, age_years = EXCLUDED.age_years,
    days_since_last_flight = EXCLUDED.days_since_last_flight, stale_member = EXCLUDED.stale_member,
    as_of_date = EXCLUDED.as_of_date, source_system = EXCLUDED.source_system,
    source_file = EXCLUDED.source_file, feed_date = EXCLUDED.feed_date, load_id = EXCLUDED.load_id,
    updated_at = CURRENT_TIMESTAMP
WHERE EXCLUDED.feed_date >= core.${table}.feed_date;
