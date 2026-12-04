"""SQL generation: per-country DDL, date-parsing expressions, and template rendering.

Transform SQL lives in sql/<dialect>/transform/*.sql as string.Template files ($name / ${name}).
Anything dialect-neutral is written once in Snowflake-style SQL; the Postgres shims in
sql/postgres/ddl/010_snowflake_shims.sql make it run locally.
"""
from __future__ import annotations

import re
from pathlib import Path
from string import Template

from .config import SQL_DIR, Config, Country

DIALECTS = ("postgres", "snowflake")
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _ident(name: str) -> str:
    if not _IDENT.match(name):               # table names come from YAML: never interpolate unvetted identifiers
        raise ValueError(f"unsafe SQL identifier: {name!r}")
    return name


def _lit(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def date_expr(column: str, formats: tuple[str, ...]) -> str:
    """Snowflake-style expression that tries each format in order and returns the first valid date.

    Pure-digit values of 7 digits are left-padded to 8 first, because a spreadsheet or integer
    column drops the leading zero of '03051985' -> 3051985 (visible in the spec's staging sample).
    """
    padded = (f"CASE WHEN regexp_like({column}, '^[0-9]{{7}}$') "
              f"THEN LPAD({column}, 8, '0') ELSE {column} END")
    parts = [f"try_to_date({padded}, {_lit(f)})" for f in formats]
    return parts[0] if len(parts) == 1 else "COALESCE(" + ", ".join(parts) + ")"


def country_table_ddl(country: Country, dialect: str) -> str:
    t = _ident(country.table)
    if dialect == "postgres":
        ts, now, extra = "TIMESTAMPTZ", "now()", ""
    else:
        ts, now, extra = "TIMESTAMP_LTZ", "CURRENT_TIMESTAMP()", f"\nCLUSTER BY (tier_code)"
    return f"""CREATE TABLE IF NOT EXISTS core.{t} (
    member_id              VARCHAR(18)  NOT NULL PRIMARY KEY,
    member_name            VARCHAR(255) NOT NULL,
    enrollment_date        DATE         NOT NULL,
    last_flight_date       DATE,
    tier_code              VARCHAR(5),
    agent_name             VARCHAR(255),
    state                  VARCHAR(5),
    country_code           VARCHAR(5)   NOT NULL,
    post_code              VARCHAR(10),
    dob                    DATE,
    is_active              VARCHAR(1),
    member_type            VARCHAR(32),
    age_years              INTEGER,
    days_since_last_flight INTEGER,
    stale_member           BOOLEAN,
    as_of_date             DATE,
    source_system          VARCHAR(64),
    source_file            VARCHAR(512),
    feed_date              DATE         NOT NULL,   -- record version: newer feed_date wins
    load_id                VARCHAR(128) NOT NULL,
    created_at             {ts}  NOT NULL DEFAULT {now},
    updated_at             {ts}  NOT NULL DEFAULT {now}
){extra};
"""


def all_members_view_ddl(cfg: Config) -> str:
    cols = ("member_id, member_name, enrollment_date, last_flight_date, tier_code, agent_name, state, "
            "country_code, post_code, dob, is_active, member_type, age_years, days_since_last_flight, "
            "stale_member, as_of_date, feed_date")
    unions = "\nUNION ALL\n".join(f"SELECT {cols} FROM core.{_ident(c.table)}" for c in cfg.countries)
    return f"CREATE OR REPLACE VIEW core.v_member_all AS\n{unions};\n"


REDEMPTION_VIEW_DDL = """CREATE OR REPLACE VIEW core.v_redemption_member AS
SELECT r.txn_id, r.txn_date, r.partner, r.miles_redeemed, r.status, r.feed_date AS redemption_feed_date,
       r.member_id,
       d.country_code,
       m.member_name, m.tier_code, m.age_years, m.stale_member, m.is_active,
       CASE WHEN d.member_id IS NULL THEN TRUE ELSE FALSE END AS orphan_member
FROM core.redemption r
LEFT JOIN core.member_directory d ON d.member_id = r.member_id
LEFT JOIN core.v_member_all m     ON m.member_id = r.member_id;
"""


def reference_inserts(cfg: Config) -> list[tuple[str, list[tuple]]]:
    """(sql, rows) pairs with %s placeholders, for reference-table sync (executemany)."""
    countries = [(c.code, c.name, c.table) for c in cfg.countries]
    aliases = [(a, c.code) for c in cfg.countries for a in c.aliases]
    tiers = list(cfg.rules.tiers.items())
    tier_aliases = list(cfg.rules.tier_aliases.items())
    return [
        ("INSERT INTO ref.country (code, name, table_name) VALUES (%s, %s, %s)", countries),
        ("INSERT INTO ref.country_alias (alias, country_code) VALUES (%s, %s)", aliases),
        ("INSERT INTO ref.tier (code, name) VALUES (%s, %s)", tiers),
        ("INSERT INTO ref.tier_alias (alias, tier_code) VALUES (%s, %s)", tier_aliases),
    ]


def ddl_files(dialect: str) -> list[Path]:
    return sorted((SQL_DIR / dialect / "ddl").glob("*.sql"))


def render(dialect: str, name: str, **params: object) -> str:
    """Render sql/<dialect>/transform/<name>.sql, else sql/common/transform/<name>.sql; a missing parameter is an error, never silent."""
    path = SQL_DIR / dialect / "transform" / f"{name}.sql"
    if not path.exists():                      # dialect-neutral SQL is shared
        path = SQL_DIR / "common" / "transform" / f"{name}.sql"
    return Template(path.read_text(encoding="utf-8")).substitute({k: str(v) for k, v in params.items()})


def schema_script(cfg: Config, dialect: str) -> str:
    """Full DDL (static + generated per-country tables + views) for a dialect, as one script."""
    parts = [p.read_text(encoding="utf-8") for p in ddl_files(dialect)]
    parts += [country_table_ddl(c, dialect) for c in cfg.countries]
    parts += [all_members_view_ddl(cfg), REDEMPTION_VIEW_DDL]
    return "\n".join(parts)
