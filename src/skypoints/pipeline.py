"""Orchestration: file -> raw -> staging -> per-country targets, with audit and data-quality results.

All heavy lifting is set-based SQL (sql/common/transform, sql/<dialect>/transform). Python only reads
files (adapters) and sequences steps, so the same flow runs on Snowflake by swapping the connection and
the bulk-load step (see docs/ARCHITECTURE.md).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
from dataclasses import dataclass, field
from pathlib import Path

import psycopg

from . import adapters, sqlgen
from .config import CANONICAL_FIELDS, Config, load_config

DIALECT = "postgres"

# Row-level codes emitted by 10_stg_member.sql / 40_stg_redemption.sql. Kept here so each fired code
# gets one summarised dq.check_result row.
MEMBER_ERROR_CODES = [
    "MALFORMED_ROW", "MISSING_MEMBER_NAME", "MEMBER_NAME_TOO_LONG", "MISSING_MEMBER_ID", "MEMBER_ID_TOO_LONG",
    "BAD_MEMBER_ID", "MISSING_ENROLLMENT_DATE", "BAD_ENROLLMENT_DATE", "FUTURE_ENROLLMENT_DATE",
    "BAD_FLIGHT_DATE", "FUTURE_FLIGHT_DATE", "BAD_DOB", "DOB_OUT_OF_RANGE", "MISSING_COUNTRY", "UNKNOWN_COUNTRY",
]
MEMBER_WARN_CODES = [
    "MISSING_TIER", "UNKNOWN_TIER", "MISSING_AGENT", "MISSING_STATE", "MISSING_DOB", "MISSING_ACTIVE_FLAG",
    "INVALID_ACTIVE_FLAG", "COUNTRY_ALIAS_NORMALISED", "FLIGHT_BEFORE_ENROLLMENT", "DOB_AFTER_ENROLLMENT",
    "FIELD_TRUNCATED",
]
REDEMPTION_ERROR_CODES = [
    "MISSING_MEMBER_ID", "MEMBER_ID_TOO_LONG", "BAD_MEMBER_ID", "MISSING_TXN_ID", "TXN_ID_TOO_LONG",
    "MISSING_TXN_DATE", "BAD_TXN_DATE", "FUTURE_TXN_DATE", "MISSING_MILES", "BAD_MILES", "NON_POSITIVE_MILES",
]
REDEMPTION_WARN_CODES = ["MISSING_STATUS", "UNKNOWN_STATUS", "MISSING_PARTNER", "FIELD_TRUNCATED"]


@dataclass
class LoadResult:
    load_id: str
    kind: str
    skipped: bool = False
    rows_raw: int = 0
    rows_valid: int = 0
    rows_rejected: int = 0
    rows_applied: int = 0
    rows_superseded: int = 0
    moved_countries: int = 0
    latest_record_rejected: int = 0
    checks: list[tuple] = field(default_factory=list)   # (name, severity, status, failed, total)


def _sql_list(values) -> str:
    return ", ".join("'" + str(v).replace("'", "''") + "'" for v in values)


def file_digest(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:10]


def connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn)


class Pipeline:
    def __init__(self, conn: psycopg.Connection, cfg: Config | None = None):
        self.conn = conn
        self.cfg = cfg or load_config()

    # ---------------------------------------------------------------- setup
    def init_schema(self) -> None:
        """Create/refresh all schemas, tables, views; sync reference data from YAML. Idempotent."""
        with self.conn.cursor() as cur:
            cur.execute(sqlgen.schema_script(self.cfg, DIALECT))
            for table in ("ref.country_alias", "ref.tier_alias", "ref.tier", "ref.country"):
                cur.execute(f"DELETE FROM {table}")
            for sql, rows in sqlgen.reference_inserts(self.cfg):
                if rows:
                    cur.executemany(sql, rows)
        self.conn.commit()

    # ---------------------------------------------------------------- helpers
    def _exec(self, sql: str):
        with self.conn.cursor() as cur:
            cur.execute(sql)

    def _scalar(self, sql: str):
        with self.conn.cursor() as cur:
            cur.execute(sql)
            return cur.fetchone()[0]

    def _prior_success(self, load_id: str) -> bool:
        with self.conn.cursor() as cur:
            cur.execute("SELECT status FROM dq.load_audit WHERE load_id = %s", (load_id,))
            row = cur.fetchone()
        return bool(row and row[0] == "SUCCEEDED")

    def _reset_load(self, load_id: str, kind: str) -> None:
        """Make a re-run of the same file clean: wipe this load's raw/staging/check rows (targets are MERGEd, so safe)."""
        tables = (["raw.member_feed", "stg.member"] if kind == "MEMBER" else ["raw.redemption_feed", "stg.redemption"])
        with self.conn.cursor() as cur:
            for t in tables + ["dq.check_result", "dq.load_audit"]:
                cur.execute(f"DELETE FROM {t} WHERE load_id = %s", (load_id,))
        self.conn.commit()

    def _audit_start(self, load_id, kind, source, path, feed_date) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO dq.load_audit (load_id, kind, source_system, source_file, feed_date, status) "
                "VALUES (%s, %s, %s, %s, %s, 'RUNNING')", (load_id, kind, source, Path(path).name, feed_date))
        self.conn.commit()

    def _add_check(self, load_id, name, severity, status, failed, total, detail) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)", (load_id, name, severity, status, failed, total, detail))

    def _code_checks(self, load_id, table, flag_column, codes, severity) -> None:
        for code in codes:
            self._exec(sqlgen.render(DIALECT, "21_row_code_check", load_id=load_id, table_name=table,
                                     flag_column=flag_column, code=code, severity=severity))

    def _collect_checks(self, load_id: str) -> list[tuple]:
        with self.conn.cursor() as cur:
            cur.execute("SELECT check_name, severity, status, failed_count, total_count FROM dq.check_result "
                        "WHERE load_id = %s ORDER BY check_id", (load_id,))
            return cur.fetchall()

    # ---------------------------------------------------------------- members
    def load_members(self, path: str | Path, source_name: str, feed_date: dt.date | None = None,
                     force: bool = False) -> LoadResult:
        path = Path(path)
        source = self.cfg.sources[source_name]
        feed_date = feed_date or adapters.feed_date_from_name(path, source.feed_date_regex)
        if feed_date is None:
            raise ValueError(f"cannot derive feed date from {path.name!r}; pass feed_date explicitly")
        load_id = f"{source_name}_{feed_date:%Y%m%d}_{file_digest(path)}"
        if not force and self._prior_success(load_id):
            return LoadResult(load_id=load_id, kind="MEMBER", skipped=True)

        self._reset_load(load_id, "MEMBER")
        self._audit_start(load_id, "MEMBER", source_name, path, feed_date)
        try:
            self._land_members(load_id, source, source_name, path, feed_date)      # commits: raw is kept for forensics
            return self._transform_members(load_id, source, source_name)
        except Exception:
            self.conn.rollback()
            with self.conn.cursor() as cur:
                cur.execute("UPDATE dq.load_audit SET status = 'FAILED', finished_at = now() WHERE load_id = %s", (load_id,))
            self.conn.commit()
            raise

    def _land_members(self, load_id, source, source_name, path, feed_date) -> None:
        parsed = adapters.read_members(source, path)
        cols = ["load_id", "source_system", "source_file", "feed_date", "line_no", "record_type",
                *CANONICAL_FIELDS, "parse_error"]
        with self.conn.cursor() as cur:
            with cur.copy(f"COPY raw.member_feed ({', '.join(cols)}) FROM STDIN") as cp:
                for row in parsed.rows:
                    cp.write_row((load_id, source_name, path.name, feed_date, row["line_no"], row["record_type"],
                                  *(row[f] for f in CANONICAL_FIELDS), row["parse_error"]))
            for name, severity, detail in parsed.notes:
                self._add_check(load_id, name, severity, "FAIL", 1, 1, detail)
        self.conn.commit()

    def _transform_members(self, load_id: str, source, source_name: str) -> LoadResult:
        r = self.cfg.rules
        common = dict(load_id=load_id)
        self._exec(sqlgen.render(
            DIALECT, "10_stg_member", **common,
            enrollment_expr=sqlgen.date_expr("enrollment_raw", source.date_formats),
            flight_expr=sqlgen.date_expr("flight_raw", source.date_formats),
            dob_expr=sqlgen.date_expr("dob_raw", source.dob_formats),
            max_id_len=r.member_id_max_length, id_pattern=r.member_id_pattern.replace("'", "''"),
            min_age=r.min_age, max_age=r.max_age, active_flags=_sql_list(r.active_flags),
            stale_days=r.stale_member_days, stale_never_flown="TRUE" if r.stale_if_never_flown else "FALSE"))

        self._code_checks(load_id, "stg.member", "dq_errors", MEMBER_ERROR_CODES, "ERROR")
        self._code_checks(load_id, "stg.member", "dq_warnings", MEMBER_WARN_CODES, "WARN")
        self._exec(sqlgen.render(DIALECT, "20_member_checks", **common,
                                 constant_min_rows=r.constant_column_min_rows, stale_days=r.stale_member_days))

        # --- split into per-country tables, latest record wins
        self._exec(sqlgen.render(DIALECT, "30_latest_wins", **common))
        valid_winners = self._scalar("SELECT COUNT(*) FROM tmp_latest WHERE is_valid")
        existing_winners = self._scalar(
            "SELECT COUNT(*) FROM tmp_latest l JOIN core.member_directory d ON d.member_id = l.member_id")
        rejected_winners = self._scalar(      # only members already loaded: their live record stays as it was
            "SELECT COUNT(*) FROM tmp_latest l JOIN core.member_directory d ON d.member_id = l.member_id "
            "WHERE NOT l.is_valid")
        applied = self._scalar("SELECT COUNT(*) FROM tmp_apply")
        moved = self._scalar(
            "SELECT COUNT(*) FROM tmp_apply a JOIN core.member_directory d ON d.member_id = a.member_id "
            "WHERE d.country_code <> a.country_code")
        self._exec(sqlgen.render(DIALECT, "31_moves", **common))
        for c in self.cfg.countries:
            self._exec(sqlgen.render(DIALECT, "32_country_delete_moved", table=sqlgen._ident(c.table), country_code=c.code))
        for c in self.cfg.countries:
            self._exec(sqlgen.render(DIALECT, "33_country_merge", table=sqlgen._ident(c.table), country_code=c.code))
        self._exec(sqlgen.render(DIALECT, "34_directory_merge"))
        self._exec("DROP TABLE IF EXISTS tmp_latest")
        self._exec("DROP TABLE IF EXISTS tmp_apply")

        self._add_check(load_id, "LATEST_RECORD_REJECTED", "WARN", "FAIL" if rejected_winners else "PASS",
                        rejected_winners, existing_winners,
                        "existing members whose newest record failed validation; their live record is left untouched")
        self._add_check(load_id, "MEMBERS_SUPERSEDED", "INFO", "FAIL" if valid_winners - applied else "PASS",
                        valid_winners - applied, valid_winners,
                        "valid winners skipped because a newer feed is already loaded (out-of-order file)")
        self._add_check(load_id, "MEMBERS_MOVED_COUNTRY", "INFO", "PASS", moved, applied,
                        "members moved to a different country table (history in core.member_country_history)")

        raw_n = self._scalar(f"SELECT COUNT(*) FROM raw.member_feed WHERE load_id = '{load_id}' AND COALESCE(record_type,'D') = 'D'")
        valid_n = self._scalar(f"SELECT COUNT(*) FROM stg.member WHERE load_id = '{load_id}' AND is_valid")
        rej_n = self._scalar(f"SELECT COUNT(*) FROM stg.member WHERE load_id = '{load_id}' AND NOT is_valid")
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE dq.load_audit SET rows_raw=%s, rows_valid=%s, rows_rejected=%s, rows_applied=%s, "
                "rows_superseded=%s, status='SUCCEEDED', finished_at=now() WHERE load_id=%s",
                (raw_n, valid_n, rej_n, applied, valid_winners - applied, load_id))
        self.conn.commit()
        return LoadResult(load_id=load_id, kind="MEMBER", rows_raw=raw_n, rows_valid=valid_n, rows_rejected=rej_n,
                          rows_applied=applied, rows_superseded=valid_winners - applied, moved_countries=moved,
                          latest_record_rejected=rejected_winners, checks=self._collect_checks(load_id))

    # ---------------------------------------------------------------- redemptions
    def load_redemptions(self, path: str | Path, feed_date: dt.date | None = None, force: bool = False) -> LoadResult:
        path = Path(path)
        feed_date = feed_date or adapters.feed_date_from_name(path, self.cfg.redemption_feed_date_regex)
        docs = adapters.read_redemption_documents(path)
        if feed_date is None:                                     # fall back to the date inside the first document
            first = next(docs, None)
            if first is None:
                raise ValueError(f"{path.name}: no documents")
            try:
                feed_date = dt.datetime.strptime(str(json.loads(first[1])["feed_date"]), "%Y%m%d").date()
            except (KeyError, ValueError, TypeError):
                raise ValueError(f"cannot derive feed date for {path.name!r}; pass feed_date explicitly")
            docs = itertools.chain([first], docs)
        load_id = f"redemptions_{feed_date:%Y%m%d}_{file_digest(path)}"
        if not force and self._prior_success(load_id):
            return LoadResult(load_id=load_id, kind="REDEMPTION", skipped=True)

        self._reset_load(load_id, "REDEMPTION")
        self._audit_start(load_id, "REDEMPTION", "redemptions", path, feed_date)
        try:
            malformed = 0
            with self.conn.cursor() as cur:
                with cur.copy("COPY raw.redemption_feed (load_id, source_file, feed_date, line_no, payload) FROM STDIN") as cp:
                    for line_no, text in docs:
                        try:
                            doc = json.loads(text)
                            if not isinstance(doc, dict):
                                raise ValueError("document is not a JSON object")
                        except ValueError:
                            malformed += 1
                            doc = {"_malformed": text[:500]}
                        cp.write_row((load_id, path.name, feed_date, line_no, json.dumps(doc)))
            self.conn.commit()
            return self._transform_redemptions(load_id, malformed)
        except Exception:
            self.conn.rollback()
            with self.conn.cursor() as cur:
                cur.execute("UPDATE dq.load_audit SET status = 'FAILED', finished_at = now() WHERE load_id = %s", (load_id,))
            self.conn.commit()
            raise

    def _transform_redemptions(self, load_id: str, malformed: int) -> LoadResult:
        r = self.cfg.rules
        self._exec(sqlgen.render(
            DIALECT, "40_stg_redemption", load_id=load_id, max_id_len=r.member_id_max_length,
            id_pattern=r.member_id_pattern.replace("'", "''"), statuses=_sql_list(r.redemption_statuses)))
        if malformed:
            self._add_check(load_id, "MALFORMED_JSON_DOCUMENT", "ERROR", "FAIL", malformed,
                            self._scalar(f"SELECT COUNT(*) FROM raw.redemption_feed WHERE load_id = '{load_id}'"),
                            "documents that are not valid JSON objects; kept in raw, no rows produced")
        self._code_checks(load_id, "stg.redemption", "dq_errors", REDEMPTION_ERROR_CODES, "ERROR")
        self._code_checks(load_id, "stg.redemption", "dq_warnings", REDEMPTION_WARN_CODES, "WARN")
        self._exec(sqlgen.render(DIALECT, "41_redemption_batch_checks", load_id=load_id))
        applied = self._scalar(f"SELECT COUNT(DISTINCT txn_id) FROM stg.redemption WHERE load_id = '{load_id}' AND is_valid")
        self._exec(sqlgen.render(DIALECT, "42_redemption_merge", load_id=load_id))
        raw_n = self._scalar(f"SELECT COUNT(*) FROM raw.redemption_feed WHERE load_id = '{load_id}'")
        valid_n = self._scalar(f"SELECT COUNT(*) FROM stg.redemption WHERE load_id = '{load_id}' AND is_valid")
        rej_n = self._scalar(f"SELECT COUNT(*) FROM stg.redemption WHERE load_id = '{load_id}' AND NOT is_valid")
        with self.conn.cursor() as cur:
            cur.execute("UPDATE dq.load_audit SET rows_raw=%s, rows_valid=%s, rows_rejected=%s, rows_applied=%s, "
                        "status='SUCCEEDED', finished_at=now() WHERE load_id=%s", (raw_n, valid_n, rej_n, applied, load_id))
        self.conn.commit()
        return LoadResult(load_id=load_id, kind="REDEMPTION", rows_raw=raw_n, rows_valid=valid_n, rows_rejected=rej_n,
                          rows_applied=applied, checks=self._collect_checks(load_id))
