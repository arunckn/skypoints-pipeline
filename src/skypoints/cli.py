"""Command line entry point (also what the Rails layer shells out to).

  skypoints init
  skypoints load-members <file> --source skypoints_pipe [--feed-date YYYYMMDD] [--force]
  skypoints load-redemptions <file> [--feed-date YYYYMMDD] [--force]
  skypoints render-ddl --dialect snowflake      # print the full DDL for a dialect
  skypoints report <load_id>
  SKYPOINTS_ALLOW_RESET=1 skypoints reset --yes  # dev/demo only: drops every pipeline schema
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from . import sqlgen
from .config import load_config
from .pipeline import LoadResult, Pipeline, connect

DEFAULT_DSN = "postgresql://postgres@localhost:5432/skypoints_dev"


def _date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


def _print_result(res: LoadResult, as_json: bool) -> None:
    if as_json:
        print(json.dumps(res.__dict__, default=str, indent=2))
        return
    if res.skipped:
        print(f"{res.load_id}: already loaded, skipped (use --force to reload)")
        return
    print(f"{res.load_id}: raw={res.rows_raw} valid={res.rows_valid} rejected={res.rows_rejected} "
          f"applied={res.rows_applied} superseded={res.rows_superseded} moved={res.moved_countries}")
    for name, severity, status, failed, total in res.checks:
        if status == "FAIL" or severity == "INFO":
            print(f"  [{severity:5}] {name}: {failed}/{total}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="skypoints")
    p.add_argument("--dsn", default=os.environ.get("SKYPOINTS_DSN", DEFAULT_DSN))
    p.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create/refresh schema, per-country tables, reference data")
    m = sub.add_parser("load-members")
    m.add_argument("file")
    m.add_argument("--source", required=True)
    m.add_argument("--feed-date", type=_date)
    m.add_argument("--force", action="store_true")
    r = sub.add_parser("load-redemptions")
    r.add_argument("file")
    r.add_argument("--feed-date", type=_date)
    r.add_argument("--force", action="store_true")
    d = sub.add_parser("render-ddl")
    d.add_argument("--dialect", choices=sqlgen.DIALECTS, default="postgres")
    rs = sub.add_parser("reset", help="DROP all pipeline schemas (dev/demo only)")
    rs.add_argument("--yes", action="store_true", help="required: confirms the data will be deleted")
    rep = sub.add_parser("report")
    rep.add_argument("load_id")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "render-ddl":
        print(sqlgen.schema_script(load_config(), args.dialect))
        return 0
    with connect(args.dsn) as conn:
        pipe = Pipeline(conn)
        if args.cmd == "init":
            pipe.init_schema()
            print("schema ready; countries: " + ", ".join(c.code for c in pipe.cfg.countries))
        elif args.cmd == "load-members":
            _print_result(pipe.load_members(args.file, args.source, args.feed_date, args.force), args.json)
        elif args.cmd == "load-redemptions":
            _print_result(pipe.load_redemptions(args.file, args.feed_date, args.force), args.json)
        elif args.cmd == "reset":
            if not args.yes or os.environ.get("SKYPOINTS_ALLOW_RESET") != "1":
                print("refusing to reset: pass --yes AND set SKYPOINTS_ALLOW_RESET=1 (dev/demo databases only)",
                      file=sys.stderr)
                return 2
            with conn.cursor() as cur:
                cur.execute("DROP SCHEMA IF EXISTS raw, stg, core, ref, dq CASCADE")
            conn.commit()
            print("all pipeline schemas dropped")
        elif args.cmd == "report":
            for row in pipe._collect_checks(args.load_id):
                print(" | ".join(str(c) for c in row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
