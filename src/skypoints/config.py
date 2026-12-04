"""Typed access to config/*.yml. Everything business-specific lives in YAML, not code."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = Path(os.environ.get("SKYPOINTS_CONFIG_DIR", REPO_ROOT / "config"))
SQL_DIR = Path(os.environ.get("SKYPOINTS_SQL_DIR", REPO_ROOT / "sql"))

CANONICAL_FIELDS = (
    "member_name", "member_id", "enrollment_date", "last_flight_date", "tier_code",
    "agent_name", "state", "country", "post_code", "dob", "is_active", "member_type",
)


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    table: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Source:
    name: str
    type: str                                   # pipe | csv | xlsx
    columns: dict[str, str]                     # file column -> canonical field
    date_formats: tuple[str, ...] = ("YYYYMMDD",)
    dob_formats: tuple[str, ...] = ("YYYYMMDD",)
    default_country: str | None = None
    feed_date_regex: str = r"(\d{8})"
    required_header_columns: tuple[str, ...] = ()
    expected_header_columns: tuple[str, ...] = ()


@dataclass(frozen=True)
class Rules:
    stale_member_days: int = 90
    stale_if_never_flown: bool = True
    member_id_max_length: int = 18
    member_id_pattern: str = "[A-Za-z0-9]+"
    min_age: int = 0
    max_age: int = 120
    active_flags: tuple[str, ...] = ("A", "I")
    tiers: dict[str, str] = field(default_factory=dict)
    tier_aliases: dict[str, str] = field(default_factory=dict)
    redemption_statuses: tuple[str, ...] = ("COMPLETED", "PENDING", "CANCELLED", "FAILED")
    constant_column_min_rows: int = 5


@dataclass(frozen=True)
class Config:
    countries: tuple[Country, ...]
    sources: dict[str, Source]
    rules: Rules
    redemption_feed_date_regex: str = r"(\d{8})"

    def country(self, code: str) -> Country:
        for c in self.countries:
            if c.code == code:
                return c
        raise KeyError(code)


def _load(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_config(config_dir: Path | None = None) -> Config:
    d = Path(config_dir) if config_dir else CONFIG_DIR

    countries = tuple(
        Country(
            code=c["code"].upper(), name=c["name"], table=c["table"],
            aliases=tuple(sorted({a.upper() for a in c.get("aliases", [])} | {c["code"].upper()})),
        )
        for c in _load(d / "countries.yml")["countries"]
    )
    seen: dict[str, str] = {}
    for c in countries:                      # an alias that maps to two countries would silently misroute members
        for a in c.aliases:
            if a in seen and seen[a] != c.code:
                raise ValueError(f"country alias {a!r} is claimed by both {seen[a]} and {c.code}")
            seen[a] = c.code

    raw_sources = _load(d / "sources.yml")
    sources = {
        name: Source(
            name=name, type=s["type"], columns=dict(s["columns"]),
            date_formats=tuple(s.get("date_formats", ["YYYYMMDD"])),
            dob_formats=tuple(s.get("dob_formats", ["YYYYMMDD"])),
            default_country=(s.get("default_country") or None),
            feed_date_regex=s.get("feed_date_regex", r"(\d{8})"),
            required_header_columns=tuple(s.get("required_header_columns", [])),
            expected_header_columns=tuple(s.get("expected_header_columns", [])),
        )
        for name, s in raw_sources["sources"].items()
    }

    r = _load(d / "rules.yml")
    rules = Rules(
        stale_member_days=int(r.get("stale_member_days", 90)),
        stale_if_never_flown=bool(r.get("stale_if_never_flown", True)),
        member_id_max_length=int(r.get("member_id", {}).get("max_length", 18)),
        member_id_pattern=r.get("member_id", {}).get("pattern", "[A-Za-z0-9]+"),
        min_age=int(r.get("dob", {}).get("min_age", 0)),
        max_age=int(r.get("dob", {}).get("max_age", 120)),
        active_flags=tuple(r.get("active_flags", ["A", "I"])),
        tiers=dict(r.get("tiers", {})),
        tier_aliases={k.upper(): v for k, v in r.get("tier_aliases", {}).items()},
        redemption_statuses=tuple(r.get("redemption_statuses", [])),
        constant_column_min_rows=int(r.get("constant_column_min_rows", 5)),
    )
    return Config(
        countries=countries, sources=sources, rules=rules,
        redemption_feed_date_regex=raw_sources.get("redemptions", {}).get("feed_date_regex", r"(\d{8})"),
    )
