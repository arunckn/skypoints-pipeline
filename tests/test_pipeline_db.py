"""End-to-end tests against a real (throwaway) PostgreSQL database."""
import datetime as dt
import json

import pytest
import yaml

from conftest import SAMPLES, rows, write_pipe_file
from skypoints.config import load_config
from skypoints.pipeline import Pipeline

pytestmark = pytest.mark.db
D = dt.date


def member(pipe, member_id):
    r = rows(pipe, "SELECT country_code, member_name, age_years, stale_member, agent_name, feed_date "
                   "FROM core.v_member_all WHERE member_id = %s", (member_id,))
    assert len(r) <= 1, f"member {member_id} live in more than one country table: {r}"
    return r[0] if r else None


def checks(pipe, load_id):
    return {(n, s): (f, t) for n, s, st, f, t in pipe._collect_checks(load_id) if st == "FAIL" or s == "INFO"}


# ---------------------------------------------------------------- deliverable 2 + 3: the sample from the brief
def test_sample_members_land_in_the_right_country_tables(pipe):
    res = pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    assert (res.rows_raw, res.rows_valid, res.rows_rejected, res.rows_applied) == (5, 5, 0, 5)
    expected = {"223457": "USA", "223458": "IND", "223459": "PHL", "22345": "CAN", "2256": "AUS"}
    for mid, country in expected.items():
        assert member(pipe, mid)[0] == country
    assert rows(pipe, "SELECT member_name FROM core.table_india") == [("Ravi",)]
    assert rows(pipe, "SELECT member_name FROM core.table_philippines") == [("Mateo",)]   # PHIL -> PHL


def test_age_and_stale_are_derived_as_of_the_feed_date(pipe):
    pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    # DOB 03051985 (DDMMYYYY = 3 May 1985) as of 2024-01-15 -> 38; last flight 2012 -> stale
    assert member(pipe, "223457")[2:4] == (38, True)


def test_age_birthday_boundary(pipe, tmp_path):
    f = write_pipe_file(tmp_path / "members_20240116.txt", [
        "|D|Today|1|20100101|20240101|GLD|Sam|NSW|AUS|16011990|A",      # birthday is the feed date -> 34
        "|D|Tomorrow|2|20100101|20240101|GLD|Sam|NSW|AUS|17011990|A",   # not yet -> 33
        "|D|Leap|3|20100101|20240101|GLD|Sam|NSW|AUS|29021992|A",       # leap-day birth, as of 16 Jan 2024 -> 31
    ])
    pipe.load_members(f, "skypoints_pipe")
    assert [member(pipe, i)[2] for i in ("1", "2", "3")] == [34, 33, 31]


def test_stale_boundary_is_strictly_greater_than_90_days(pipe, tmp_path):
    # feed 2024-01-16: 90 days earlier = 2023-10-18 (not stale), 91 days = 2023-10-17 (stale)
    f = write_pipe_file(tmp_path / "members_20240116.txt", [
        "|D|Ninety|1|20100101|20231018|GLD|Sam|NSW|AUS|01011990|A",
        "|D|NinetyOne|2|20100101|20231017|GLD|Sam|NSW|AUS|01011990|A",
        "|D|Never|3|20100101||GLD|Sam|NSW|AUS|01011990|A",
    ])
    pipe.load_members(f, "skypoints_pipe")
    assert [member(pipe, i)[3] for i in ("1", "2", "3")] == [False, True, True]


def test_seven_digit_dob_loses_no_information(pipe, tmp_path):
    """The spec's staging sample shows 03051985 stored as 3051985. A 7-digit value must be re-padded."""
    f = write_pipe_file(tmp_path / "members_20240116.txt", ["|D|Pad|1|20100101|20240101|GLD|Sam|NSW|AUS|3051985|A"])
    assert pipe.load_members(f, "skypoints_pipe").rows_valid == 1
    assert rows(pipe, "SELECT dob FROM core.table_australia") == [(D(1985, 5, 3),)]


# ---------------------------------------------------------------- latest record wins
def test_latest_record_wins_inside_a_batch(pipe):
    pipe.load_members(SAMPLES / "members_20240116.txt", "skypoints_pipe")
    # Ravi appears twice: the later flight date (and agent Priya) must win
    assert member(pipe, "223458")[4] == "Priya"
    assert checks(pipe, pipe._scalar("SELECT load_id FROM dq.load_audit"))[("KEY_UNIQUENESS_MEMBER_ID", "WARN")] == (1, 11)


def test_member_moving_country_leaves_exactly_one_live_row(pipe):
    pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    assert member(pipe, "223457")[0] == "USA"
    res = pipe.load_members(SAMPLES / "members_20240116.txt", "skypoints_pipe")
    assert res.moved_countries == 1
    assert member(pipe, "223457")[0] == "CAN"
    assert rows(pipe, "SELECT COUNT(*) FROM core.table_usa WHERE member_id = '223457'") == [(0,)]
    assert rows(pipe, "SELECT from_country, to_country, effective_feed_date FROM core.member_country_history") == \
           [("USA", "CAN", D(2024, 1, 16))]
    assert rows(pipe, "SELECT country_code FROM core.member_directory WHERE member_id = '223457'") == [("CAN",)]


def test_a_move_inside_one_file_is_decided_by_the_newest_record(pipe, tmp_path):
    f = write_pipe_file(tmp_path / "members_20240116.txt", [
        "|D|Mover|7|20100101|20230101|GLD|Sam|CA|USA|01011990|A",
        "|D|Mover|7|20100101|20231201|GLD|Sam|ON|CAN|01011990|A",
    ])
    pipe.load_members(f, "skypoints_pipe")
    assert member(pipe, "7")[0] == "CAN"


def test_out_of_order_old_file_cannot_overwrite_newer_data(pipe):
    pipe.load_members(SAMPLES / "members_20240116.txt", "skypoints_pipe")
    res = pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")   # older file arrives late
    assert member(pipe, "223457")[0] == "CAN"                                      # not dragged back to USA
    assert res.rows_superseded >= 1
    assert rows(pipe, "SELECT COUNT(*) FROM core.member_country_history") == [(0,)]


def test_rejected_newest_record_does_not_resurrect_an_older_one(pipe, tmp_path):
    pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    f = write_pipe_file(tmp_path / "members_20240116.txt", [
        "|D|Elena|223457|20101340|20240110|GLD|Sam|ON|CAN|03051985|A",   # newest record is invalid (bad date)
    ])
    res = pipe.load_members(f, "skypoints_pipe")
    assert res.rows_rejected == 1 and res.latest_record_rejected == 1
    assert member(pipe, "223457")[0] == "USA"                              # live record untouched


# ---------------------------------------------------------------- deliverable 5: validation
def test_dirty_file_rejections_and_their_reasons(pipe):
    pipe.load_members(SAMPLES / "members_20240116.txt", "skypoints_pipe")
    got = dict(rows(pipe, "SELECT member_id, dq_errors FROM stg.member WHERE NOT is_valid AND member_id IS NOT NULL"))
    assert got["223460"] == "MISSING_MEMBER_NAME"
    assert got["223461"] == "BAD_ENROLLMENT_DATE"                          # 20101340: month 13
    assert got["223462"] == "UNKNOWN_COUNTRY"
    assert "MALFORMED_ROW" in got["223464"]
    assert got["22-33"] == "BAD_MEMBER_ID"
    assert got["223466"] == "FUTURE_ENROLLMENT_DATE;FUTURE_FLIGHT_DATE"
    assert rows(pipe, "SELECT COUNT(*) FROM core.v_member_all") == [(4,)]    # only valid rows reach the targets


def test_warnings_do_not_block_loading(pipe):
    pipe.load_members(SAMPLES / "members_20240116.txt", "skypoints_pipe")
    omar = rows(pipe, "SELECT tier_code, dq_warnings FROM stg.member WHERE member_id = '223463'")[0]
    assert omar[0] == "GLD"                                                  # GOLD normalised via tier alias
    assert "INVALID_ACTIVE_FLAG" in omar[1]
    assert member(pipe, "223463") is not None


def test_sample_data_issues_are_all_reported(pipe):
    res = pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    got = checks(pipe, res.load_id)
    assert ("HEADER_MISSING_COLUMN", "WARN") in got                         # spec lists Post_Code, sample omits it
    assert got[("COUNTRY_ALIAS_NORMALISED", "WARN")] == (2, 5)              # PHIL, AU
    assert got[("MEMBER_ID_LENGTH_OUTLIER", "WARN")] == (2, 5)              # 22345, 2256 vs six-digit norm
    constants = [d for n, d in rows(pipe, "SELECT check_name, detail FROM dq.check_result WHERE load_id = %s", (res.load_id,))
                 if n == "SUSPICIOUS_CONSTANT_COLUMN"]
    assert len(constants) == 3                                              # dob, enrollment_date, last_flight_date identical
    assert ("STALE_MEMBER_COUNT", "INFO") in got


def test_key_name_uniqueness_is_reported_not_enforced(pipe, tmp_path):
    f = write_pipe_file(tmp_path / "members_20240116.txt", [
        "|D|Sam Lee|1|20100101|20240101|GLD|A|NSW|AUS|01011990|A",
        "|D|Sam Lee|2|20100101|20240101|GLD|A|NSW|AUS|01011991|A",
    ])
    res = pipe.load_members(f, "skypoints_pipe")
    assert res.rows_applied == 2                                            # two different people, both loaded
    assert checks(pipe, res.load_id)[("KEY_UNIQUENESS_MEMBER_NAME", "WARN")] == (1, 2)


def test_over_long_values_are_rejected_or_truncated_never_crash(pipe, tmp_path):
    f = write_pipe_file(tmp_path / "members_20240116.txt", [
        f"|D|{'N' * 300}|1|20100101|20240101|GLD|Sam|NSW|AUS|01011990|A",
        "|D|Ok|12345678901234567890|20100101|20240101|GLD|Sam|NSW|AUS|01011990|A",
        "|D|Trunc|3|20100101|20240101|GLD|Sam|TOOLONGSTATE|AUS|01011990|A",
    ])
    res = pipe.load_members(f, "skypoints_pipe")
    assert (res.rows_valid, res.rows_rejected) == (1, 2)


def test_reload_is_idempotent(pipe):
    first = pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    again = pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    assert again.skipped and again.load_id == first.load_id
    forced = pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe", force=True)
    assert forced.rows_applied == 5
    assert rows(pipe, "SELECT COUNT(*) FROM core.v_member_all") == [(5,)]
    assert rows(pipe, "SELECT COUNT(*) FROM stg.member") == [(5,)]


def test_failed_load_is_audited_and_leaves_targets_untouched(pipe, tmp_path, monkeypatch):
    from skypoints import sqlgen
    real = sqlgen.render

    def boom(dialect, name, **kw):
        if name == "33_country_merge":
            raise RuntimeError("simulated warehouse failure")
        return real(dialect, name, **kw)

    monkeypatch.setattr(sqlgen, "render", boom)
    with pytest.raises(RuntimeError):
        pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    assert rows(pipe, "SELECT status FROM dq.load_audit") == [("FAILED",)]
    assert rows(pipe, "SELECT COUNT(*) FROM core.v_member_all") == [(0,)]
    assert rows(pipe, "SELECT COUNT(*) FROM raw.member_feed")[0][0] == 5     # raw kept for forensics


# ---------------------------------------------------------------- other sources
def test_csv_sources_use_file_country_and_tier_names(pipe):
    for src, fname in (("ind_csv", "IND"), ("aus_csv", "AUS"), ("usa_csv", "USA")):
        res = pipe.load_members(SAMPLES / f"{fname}_20240115.csv", src)
        assert res.rows_rejected == 0, (src, res.checks)
    assert member(pipe, "410001")[0] == "AUS"
    assert rows(pipe, "SELECT tier_code FROM core.table_australia WHERE member_id = '410001'") == [("GLD",)]  # 'Gold' -> GLD
    assert rows(pipe, "SELECT age_years FROM core.table_usa WHERE member_id = '510001'") == [(None,)]        # USA file has no DOB
    assert rows(pipe, "SELECT member_type FROM core.table_india WHERE member_id = '310003'") == [("Corporate",)]


# ---------------------------------------------------------------- deliverable 4: JSON redemptions
def test_redemptions_are_flattened_one_row_per_transaction(pipe):
    pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    res = pipe.load_redemptions(SAMPLES / "redemptions_20240115.ndjson")
    assert res.rows_raw == 6                       # six documents, one of them not JSON
    assert rows(pipe, "SELECT COUNT(*) FROM stg.redemption WHERE load_id = %s", (res.load_id,)) == [(8,)]
    assert rows(pipe, "SELECT txn_id, member_id, txn_date, miles_redeemed, status FROM core.redemption WHERE txn_id = 'RX10091'") == \
           [("RX10091", "223457", D(2024, 1, 10), 12000, "COMPLETED")]
    # numeric string "7500" is coerced, duplicate RX10093 collapses to one row
    assert rows(pipe, "SELECT miles_redeemed FROM core.redemption WHERE txn_id = 'RX10093'") == [(7500,)]


def test_redemption_bad_rows_are_flagged_precisely(pipe):
    res = pipe.load_redemptions(SAMPLES / "redemptions_20240115.ndjson")
    got = checks(pipe, res.load_id)
    assert got[("MALFORMED_JSON_DOCUMENT", "ERROR")] == (1, 6)
    assert got[("NON_POSITIVE_MILES", "ERROR")][0] == 1
    assert got[("MISSING_TXN_ID", "ERROR")][0] == 1
    assert got[("UNKNOWN_STATUS", "WARN")][0] == 1
    assert got[("KEY_UNIQUENESS_TXN_ID", "WARN")][0] == 1


def test_pending_becomes_completed_in_place(pipe):
    pipe.load_redemptions(SAMPLES / "redemptions_20240115.ndjson")
    assert rows(pipe, "SELECT status FROM core.redemption WHERE txn_id = 'RX10092'") == [("PENDING",)]
    pipe.load_redemptions(SAMPLES / "redemptions_20240116.ndjson")
    assert rows(pipe, "SELECT status, first_seen_feed_date, feed_date FROM core.redemption WHERE txn_id = 'RX10092'") == \
           [("COMPLETED", D(2024, 1, 15), D(2024, 1, 16))]
    assert rows(pipe, "SELECT COUNT(*) FROM core.redemption WHERE txn_id = 'RX10092'") == [(1,)]


def test_older_redemption_feed_cannot_revert_a_status(pipe):
    pipe.load_redemptions(SAMPLES / "redemptions_20240116.ndjson")
    pipe.load_redemptions(SAMPLES / "redemptions_20240115.ndjson")           # stale PENDING arrives late
    assert rows(pipe, "SELECT status FROM core.redemption WHERE txn_id = 'RX10092'") == [("COMPLETED",)]


def test_redemptions_join_back_to_the_member_wherever_the_member_lives(pipe):
    pipe.load_members(SAMPLES / "members_20240115.txt", "skypoints_pipe")
    pipe.load_redemptions(SAMPLES / "redemptions_20240115.ndjson")
    pipe.load_members(SAMPLES / "members_20240116.txt", "skypoints_pipe")    # Elena moves USA -> CAN
    got = {r[0]: r[1:] for r in rows(pipe, "SELECT txn_id, member_name, country_code, orphan_member "
                                           "FROM core.v_redemption_member")}
    assert got["RX10091"] == ("Elena", "CAN", False)                          # follows the member to the new country
    assert got["RX10094"] == (None, None, True)                               # member 999999 unknown -> orphan


def test_redemption_feed_date_falls_back_to_the_payload(pipe, tmp_path):
    f = tmp_path / "redemptions.ndjson"                                       # no date in the name
    f.write_text(json.dumps({"member_id": "1", "feed_date": "20240201", "redemptions": [
        {"txn_id": "T1", "txn_date": "20240131", "partner": "P", "miles_redeemed": 10, "status": "COMPLETED"}]}) + "\n")
    pipe.load_redemptions(f)
    assert rows(pipe, "SELECT feed_date FROM core.redemption") == [(D(2024, 2, 1),)]


# ---------------------------------------------------------------- expandability
def test_adding_a_country_is_configuration_only(test_db, cfg_copy, tmp_path):
    import psycopg
    path = cfg_copy / "countries.yml"
    data = yaml.safe_load(path.read_text())
    data["countries"].append({"code": "SGP", "name": "Singapore", "table": "table_singapore", "aliases": ["SGP", "SG"]})
    path.write_text(yaml.safe_dump(data))
    with psycopg.connect(test_db) as conn:
        p = Pipeline(conn, load_config(cfg_copy))
        p.init_schema()
        f = write_pipe_file(tmp_path / "members_20240116.txt", ["|D|Wei|88|20100101|20240101|GLD|Sam|SG|SG|01011990|A"])
        assert p.load_members(f, "skypoints_pipe").rows_applied == 1
        assert rows(p, "SELECT member_id FROM core.table_singapore") == [("88",)]
        assert rows(p, "SELECT country_code FROM core.v_member_all WHERE member_id = '88'") == [("SGP",)]
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("TRUNCATE raw.member_feed, stg.member, core.member_directory, dq.load_audit, dq.check_result, core.table_singapore")
        conn.commit()
