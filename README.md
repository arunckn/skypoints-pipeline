# SkyPoints member & redemption pipeline

Ingests the daily SkyPoints loyalty feeds, validates them, derives `Age` and `Stale_Member`, splits members
into **per-country tables** with a **latest-record-wins** rule, and flattens the partner **JSON redemption feed**
into a queryable table that joins back to the member profile.

Local development runs on **PostgreSQL**; all SQL is written in Snowflake style so it carries over to
**Snowflake** (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the production path and how it scales to billions of rows).

```
 flat file / CSV / XLSX ──► adapter ──► raw.member_feed ─┐
                                                          ├─► stg.member ──► core.table_<country>  (+ member_directory)
 JSON redemptions ──────► adapter ──► raw.redemption_feed ┴─► stg.redemption ─► core.redemption ──► core.v_redemption_member
                                                 every step writes dq.load_audit / dq.check_result
```

## Quick start

```bash
pip install -e ".[dev]"
export SKYPOINTS_DSN=postgresql://postgres@localhost:5432/skypoints_dev   # any empty PostgreSQL 12+ database

skypoints init                                                            # schemas, per-country tables, reference data
skypoints load-members   data/samples/members_20240115.txt --source skypoints_pipe
skypoints load-redemptions data/samples/redemptions_20240115.ndjson
make demo                                                                 # guided walk-through of everything below
make test                                                                 # 52 tests (needs Postgres; SKYPOINTS_TEST_ADMIN_DSN)
```

## Where each deliverable lives

| # | Deliverable | Where |
|---|-------------|-------|
| 1 | DDL: raw, staging, per-country targets | `sql/postgres/ddl/`, `sql/snowflake/ddl/`; country tables are generated from `config/countries.yml` (`skypoints render-ddl --dialect snowflake`) |
| 2 | Staging load with `Age` and `Stale_Member` | `sql/common/transform/10_stg_member.sql` |
| 3 | Per-country split, latest record wins | `sql/common/transform/30_*.sql`, `31_*`, `32_*`; upserts in `33_*`, `34_*` (Postgres: ON CONFLICT, Snowflake: MERGE), orchestrated in `src/skypoints/pipeline.py` |
| 4 | JSON flattening + join back to members | `sql/postgres/transform/40_stg_redemption.sql` (Snowflake twin alongside), `42_redemption_merge.sql` (per dialect), view `core.v_redemption_member` |
| 5 | Validations | row-level in `10_stg_member.sql` / `40_*`, batch-level in `20_member_checks.sql` / `41_*`; results in `dq.check_result` |
| 6 | Live demo | `scripts/demo.sh` (`make demo`) |

### Joining redemptions back to members
Redemptions carry only `member_id`; the member's country table is not known from the JSON. `core.member_directory`
(member_id → current country) is maintained by the member load, so:

```sql
-- any country (view over all country tables; follows a member who moves)
SELECT * FROM core.v_redemption_member WHERE orphan_member;          -- redemptions with no profile yet

-- one country, cheap at scale: directory prunes to a single country table
SELECT r.*, m.tier_code, m.stale_member
FROM core.redemption r
JOIN core.member_directory d ON d.member_id = r.member_id AND d.country_code = 'IND'
JOIN core.table_india m      ON m.member_id = r.member_id;
```

## Validation summary

Errors reject the row from the targets (it stays in `stg.member` with `dq_errors`); warnings load the row and are counted.

- **Mandatory**: name, member id, enrollment date, country (`MISSING_*`)
- **Format/range**: member id charset/length, unparseable or future dates, DOB giving an impossible age, unknown country, field overflow, malformed lines
- **Key uniqueness**: `member_id` repeats in a batch (resolved by latest-wins), `member_name` shared by several ids (the brief names Name as the key), same member under several countries
- **Issues visible in the sample data**: header lacks the documented `Post_Code`; non-ISO country codes (`PHIL`, `AU`); member ids of inconsistent length (`22345`, `2256`); every row sharing one DOB/enrollment/flight date; leading zero lost in DOB (`3051985`); agent missing
- **Reconciliation**: raw rows = staging rows; superseded, moved and rejected-latest counts per load

## Extending it

- **New country**: add it to `config/countries.yml`, run `skypoints init`. A test proves the table, routing and view update with no code change.
- **New feed / layout**: add a block to `config/sources.yml` (column mapping, date formats, default country).
- **New rule or threshold**: `config/rules.yml` (stale days, tiers, statuses, age range).

## Status — what is and isn't verified

- Verified here: all Python, the PostgreSQL DDL and every transform, with 52 passing tests (including mutation checks on the stale boundary and latest-wins ordering) and a clean `make demo` run.
- **Not executed**: the Snowflake DDL and `sql/snowflake/transform/40_stg_redemption.sql` (no Snowflake account in this environment). They mirror the verified Postgres versions; run them on a sample load first.
- **Not executed**: the Rails layer in `rails/` (RubyGems was unreachable here, so `rails new` could not run). See `rails/README.md`.
- **Synthetic data**: the three sample CSVs (`IND_`, `AUS_`, `USA_`) were built from the column list of your files, not from their contents. Run your real files through them and adjust `config/sources.yml` date formats if needed.
- Not benchmarked at volume. The scale story is design-level (set-based SQL, bulk loads, incremental upserts); see the architecture doc.

Assumptions on ambiguous points are listed in [docs/DECISIONS.md](docs/DECISIONS.md), including questions worth confirming.
