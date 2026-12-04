import datetime as dt
import json

import pytest

from conftest import SAMPLES, write_pipe_file
from skypoints import adapters
from skypoints.config import load_config

CFG = load_config()
PIPE = CFG.sources["skypoints_pipe"]


def test_pipe_sample_from_the_brief_parses_all_five_rows():
    parsed = adapters.read_pipe(PIPE, SAMPLES / "members_20240115.txt")
    rows = list(parsed.rows)
    assert [r["member_name"] for r in rows] == ["Elena", "Ravi", "Mateo", "Nora", "Jacob"]
    assert rows[0]["member_id"] == "223457"
    assert rows[0]["dob"] == "03051985"          # kept as text: the leading zero matters
    assert rows[2]["country"] == "PHIL"          # raw value preserved; normalisation is the SQL layer's job
    assert all(r["parse_error"] is None for r in rows)


def test_missing_documented_column_is_reported_and_does_not_shift_fields():
    parsed = adapters.read_pipe(PIPE, SAMPLES / "members_20240115.txt")
    assert any(n[0] == "HEADER_MISSING_COLUMN" and "Post_Code" in n[2] for n in parsed.notes)
    first = next(parsed.rows)
    assert first["post_code"] is None and first["is_active"] == "A" and first["dob"] == "03051985"


def test_header_with_post_code_maps_by_name(tmp_path):
    p = write_pipe_file(tmp_path / "members_20240201.txt", ["|D|Ana|1|20200101|20230101|GLD|Sam|NSW|AUS|2000|01011990|A"],
                        header="|H|Member_Name|Member_Id|Enrollment_Date|Last_Flight_Date|Tier_Code|Agent_Name|State|Country|Post_Code|DOB|Is_Active")
    row = next(adapters.read_pipe(PIPE, p).rows)
    assert (row["post_code"], row["dob"], row["is_active"]) == ("2000", "01011990", "A")


def test_wrong_field_count_becomes_a_parse_error_row_not_an_exception(tmp_path):
    p = write_pipe_file(tmp_path / "members_20240201.txt", ["|D|Short|9|20200101"])
    row = next(adapters.read_pipe(PIPE, p).rows)
    assert row["parse_error"] and "expected 10 fields" in row["parse_error"]
    assert row["member_id"] == "9"


def test_trailing_delimiter_is_tolerated(tmp_path):
    p = write_pipe_file(tmp_path / "members_20240201.txt", ["|D|Ana|1|20200101|20230101|GLD|Sam|NSW|AUS|01011990|A|"])
    row = next(adapters.read_pipe(PIPE, p).rows)
    assert row["parse_error"] is None and row["is_active"] == "A"


def test_file_without_header_record_is_rejected(tmp_path):
    f = tmp_path / "members_20240201.txt"
    f.write_text("|D|Ana|1|20200101\n")
    with pytest.raises(ValueError, match="header"):
        adapters.read_pipe(PIPE, f)


def test_required_header_column_missing_is_a_hard_failure(tmp_path):
    p = write_pipe_file(tmp_path / "members_20240201.txt", ["|D|Ana|20200101"], header="|H|Member_Name|Enrollment_Date")
    with pytest.raises(ValueError, match="Member_Id"):
        adapters.read_pipe(PIPE, p)


def test_csv_maps_columns_and_applies_default_country():
    parsed = adapters.read_csv(CFG.sources["ind_csv"], SAMPLES / "IND_20240115.csv")
    first = next(parsed.rows)
    assert first["country"] == "IND"             # the IND file has no Country column
    assert first["member_type"] == "Individual" and first["last_flight_date"] == "20240102"


def test_csv_with_integer_dates_and_no_dob():
    first = next(adapters.read_csv(CFG.sources["usa_csv"], SAMPLES / "USA_20240115.csv").rows)
    assert first["enrollment_date"] == "20120815" and first["dob"] is None and first["country"] == "USA"


def test_xlsx_reader_handles_numeric_and_date_cells(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Unique ID", "Member Name", "Tier Type", "Date of Birth", "Date of Enrollment", "Date of Flight"])
    ws.append([410001, "Olivia", "Gold", dt.datetime(1985, 9, 22), 20170310.0, dt.date(2023, 12, 15)])
    f = tmp_path / "AUS_20240115.xlsx"
    wb.save(f)
    row = next(adapters.read_xlsx(CFG.sources["aus_csv"], f).rows)
    assert (row["member_id"], row["dob"], row["enrollment_date"], row["last_flight_date"]) == \
           ("410001", "19850922", "20170310", "20231215")


@pytest.mark.parametrize("value,expected", [
    (None, None), ("  ", None), (20121013, "20121013"), (20121013.0, "20121013"), ("20121013.0", "20121013"),
    (" GLD ", "GLD"), (dt.date(2024, 1, 5), "20240105"), (dt.datetime(2024, 1, 5, 9, 30), "20240105"),
])
def test_stringify(value, expected):
    assert adapters.stringify(value) == expected


def test_feed_date_from_file_name():
    assert adapters.feed_date_from_name("members_20240115.txt", r"(\d{8})") == dt.date(2024, 1, 15)
    assert adapters.feed_date_from_name("members_20241345.txt", r"(\d{8})") is None
    assert adapters.feed_date_from_name("members.txt", r"(\d{8})") is None


def test_redemption_reader_accepts_ndjson_array_and_pretty_object(tmp_path):
    doc = {"member_id": "1", "feed_date": "20240115", "redemptions": []}
    nd = tmp_path / "a.ndjson"
    nd.write_text(json.dumps(doc) + "\n" + json.dumps(doc) + "\nnot json\n")
    assert [n for n, _ in adapters.read_redemption_documents(nd)] == [1, 2, 3]
    arr = tmp_path / "b.json"
    arr.write_text(json.dumps([doc, doc]))
    assert len(list(adapters.read_redemption_documents(arr))) == 2
    pretty = tmp_path / "c.json"
    pretty.write_text(json.dumps(doc, indent=2))
    assert len(list(adapters.read_redemption_documents(pretty))) == 1
