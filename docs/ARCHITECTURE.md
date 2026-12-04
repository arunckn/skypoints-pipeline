# Architecture and scaling

## Layers

| Layer | Schema | Purpose | Written by |
|-------|--------|---------|-----------|
| Raw / landing | `raw.*` | Exactly what arrived (all text, JSON as `JSONB`/`VARIANT`), keyed by `load_id`. Append-only, replayable. | adapters → bulk load |
| Staging | `stg.*` | Typed, cleaned, derived (`age_years`, `stale_member`), validated per row. Rejects stay, flagged. | `10_stg_member.sql`, `40_stg_redemption.sql` |
| Core | `core.*` | One table per country, `member_directory`, `redemption`, move history, views. | `30`–`34`, `42` |
| Reference | `ref.*` | Countries, aliases, tiers; synced from `config/*.yml` by `skypoints init`. | `init` |
| Data quality | `dq.*` | `load_audit` (one row per file), `check_result` (one row per check per load). | every step |

## One member load, step by step

1. **Adapter** reads the file (pipe/CSV/XLSX), header-driven, and streams canonical rows. A broken line becomes a row with `parse_error`; the adapter never throws away data.
2. **Land** into `raw.member_feed` with `COPY`. Committed immediately, so raw survives a later failure.
3. **Stage** (one `INSERT … SELECT`): trim, type, normalise country/tier through reference joins, derive `age_years` / `days_since_last_flight` / `stale_member`, compute `dq_errors` / `dq_warnings`.
4. **Check**: per-code summaries plus batch checks (reconciliation, uniqueness, constant-column, id-length outlier).
5. **Split** inside a single transaction: rank rows per member (`ROW_NUMBER`), drop members already loaded from a newer feed, log moves, delete moved members from their old country table, upsert winners into each country table, update `member_directory`.
6. **Audit**: `dq.load_audit` set to `SUCCEEDED` (or `FAILED` after rollback). Re-running the same file is a no-op (`load_id` = source + feed date + content hash); `--force` reprocesses safely because every write is an upsert guarded by `feed_date`.

Redemptions follow the same shape: land JSON → flatten (`jsonb_array_elements` / `LATERAL FLATTEN`) → validate → upsert on `txn_id`.

## Design for billions of rows a day

These are design properties of the code; they were **not** benchmarked at volume.

- **No row loops in Python.** Python only reads files and sequences steps. Typing, validation, derivation, ranking and upserts are single set-based statements, so throughput is the warehouse's, not the app's.
- **Bulk loads, parallel by file.** Adapters are stateless and per-file. At volume, split the feed into parts, run one adapter per part, write CSV/Parquet to a stage, and bulk-load. Local dev uses `COPY … FROM STDIN`; on Snowflake it becomes:
  ```sql
  COPY INTO raw.member_feed (load_id, source_system, source_file, feed_date, line_no, record_type,
                             member_name, member_id, enrollment_date, last_flight_date, tier_code, agent_name,
                             state, country, post_code, dob, is_active, member_type, parse_error)
  FROM @skypoints_stage/members/20240115/ FILE_FORMAT = (TYPE = CSV FIELD_OPTIONALLY_ENCLOSED_BY = '"') ON_ERROR = ABORT_STATEMENT;
  ```
  JSON feeds load as NDJSON into a `VARIANT` column (`TYPE = JSON`, one document per row).
- **Incremental by construction.** A day touches only that day's partition of raw/staging plus the members present in the file; country tables are upserted, never rebuilt.
- **`member_directory` is the scale lever.** "Which country is this member in?" is a primary-key lookup, so moves and out-of-order protection never scan the country tables, and redemptions for one country join through the directory to one table instead of a `UNION ALL` of all.
- **Physical layout.** Snowflake: `CLUSTER BY (feed_date)` on raw/staging, `CLUSTER BY (txn_date)` on redemptions, `CLUSTER BY (tier_code)` on country tables as a starting point; revisit with `SYSTEM$CLUSTERING_INFORMATION` on real data. Postgres: partition `raw.*`/`stg.*` by `feed_date` (range) and drop old partitions for retention.
- **Retention.** `raw.*` and `stg.*` grow fastest and exist for audit/replay; keep N days (or move to cheap storage), keep `core.*` and `dq.*` indefinitely.
- **Failure model.** Raw is committed before transform; transform is one transaction; a failed load is marked `FAILED` and can simply be re-run.

### Where Python is (and isn't) used
Python is used for file adapters (header-driven parsing, spreadsheet cell normalisation, JSON reading) and orchestration, where it has a clear advantage. Anything that touches every row's meaning is SQL.

## Orchestration and the Rails layer
The CLI (`skypoints …`) is the single execution surface. In production an orchestrator (Airflow, Snowflake Tasks, or Rails jobs) invokes it per arriving file. `rails/` contains an unrun, thin layer: a job that shells out to the CLI, rake tasks, and read-only endpoints over `dq.load_audit` / `dq.check_result` for monitoring. It deliberately holds no data logic, so there is one implementation of the rules.

## Snowflake notes
- `PRIMARY KEY`/`UNIQUE` are not enforced; uniqueness is by dedupe + upsert and reported by `dq`.
- Postgres-only shims (`try_to_date`, `datediff`) live in `sql/postgres/ddl/010_snowflake_shims.sql`; Snowflake has them natively. All shared SQL is anchored-regex, `CONCAT_WS`, `MERGE`, window functions and `CREATE TEMPORARY TABLE … AS`, which exist in both. Upserts differ: Snowflake uses `MERGE`; Postgres uses `INSERT … ON CONFLICT` so it works before PostgreSQL 15.
- Dialect-specific SQL is limited to DDL types and JSON flattening.
