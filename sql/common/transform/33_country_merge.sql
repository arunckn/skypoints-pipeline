-- Upsert this load's winners for ${country_code} into core.${table}.
-- The feed_date guard makes re-runs and out-of-order files harmless (idempotent, monotonic).
MERGE INTO core.${table} t
USING (SELECT * FROM tmp_apply WHERE country_code = '${country_code}') s
   ON t.member_id = s.member_id
WHEN MATCHED AND s.feed_date >= t.feed_date THEN UPDATE SET
    member_name = s.member_name, enrollment_date = s.enrollment_date, last_flight_date = s.last_flight_date,
    tier_code = s.tier_code, agent_name = s.agent_name, state = s.state, country_code = s.country_code,
    post_code = s.post_code, dob = s.dob, is_active = s.is_active, member_type = s.member_type,
    age_years = s.age_years, days_since_last_flight = s.days_since_last_flight,
    stale_member = s.stale_member, as_of_date = s.as_of_date,
    source_system = s.source_system, source_file = s.source_file, feed_date = s.feed_date,
    load_id = s.load_id, updated_at = CURRENT_TIMESTAMP
WHEN NOT MATCHED THEN INSERT (
    member_id, member_name, enrollment_date, last_flight_date, tier_code, agent_name, state, country_code,
    post_code, dob, is_active, member_type, age_years, days_since_last_flight, stale_member, as_of_date,
    source_system, source_file, feed_date, load_id)
VALUES (
    s.member_id, s.member_name, s.enrollment_date, s.last_flight_date, s.tier_code, s.agent_name, s.state,
    s.country_code, s.post_code, s.dob, s.is_active, s.member_type, s.age_years, s.days_since_last_flight,
    s.stale_member, s.as_of_date, s.source_system, s.source_file, s.feed_date, s.load_id);
