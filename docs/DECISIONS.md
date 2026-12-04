# Decisions and assumptions

Where the brief was ambiguous or the sample data contradicted the spec, this is what I chose and why.
Items marked **Confirm** are the ones I would check with the product owner first.

| # | Topic | Decision | Why |
|---|-------|----------|-----|
| D1 | Raw layer | Every field is `TEXT`; nothing is rejected on load. | Bad data must be countable and replayable, not lost by a failed cast. |
| D2 | **Key column** | Table key is `member_id`. The spec marks *Member Name* as key; that is checked and reported (`KEY_UNIQUENESS_MEMBER_NAME`) but not enforced. **Confirm.** | Names are not unique people (two "Sam Lee"s are two members). A name key would merge distinct members. |
| D3 | Types | `CHAR(n)` → `VARCHAR(n)`; `Post_Code INT` → `VARCHAR(10)`. | Postgres pads `CHAR`; Snowflake treats it as `VARCHAR`. An `INT` post code drops leading zeros (US `02134`) and cannot hold Canadian `M5V 2T6`. |
| D4 | Derived-column reference date | `Age`, `days_since_last_flight` and `Stale_Member` are computed as of the **feed date**, not `now()`. | Replaying a file gives the same answer; stored values are a snapshot, labelled by `as_of_date`. |
| D5 | Stale rule | `Stale_Member = days since last flight > 90` (strictly greater). A member with **no** flight date is stale (`stale_if_never_flown`, switchable in `rules.yml`). **Confirm.** | Matches the brief literally; never-flown members are inactive by any sensible reading. |
| D6 | **DOB format** | `03051985` is parsed as `DDMMYYYY` (3 May 1985) for the flat file; set per source in `sources.yml`. **Confirm.** | The value is ambiguous (3 May vs 5 March). A wrong guess shifts ages by months for roughly the whole file, so it is explicit config, not inferred. |
| D7 | Lost leading zeros | A 7-digit all-numeric date is left-padded to 8 before parsing. | The brief's own staging sample shows `03051985` stored as `3051985`. |
| D8 | Country codes | Aliases map to ISO-3 (`PHIL`→`PHL`, `AU`→`AUS`, …). Unknown or missing country **rejects** the row. `CA` is deliberately **not** an alias for Canada. | `CA` is also the California state code in the sample. Aliases that collide across countries fail config loading. |
| D9 | Latest record wins | Order: `feed_date`, then `last_flight_date`, then later line in the file. Applies within a batch and across batches. | Gives a deterministic winner even when two records share a day. |
| D10 | Newest record invalid | The member's **live record is left untouched** and counted (`LATEST_RECORD_REJECTED`); we do not fall back to an older valid record. | Falling back would publish stale data as if it were current. |
| D11 | Out-of-order files | A file older than what is already loaded for a member cannot overwrite it (guard on `feed_date`). | Late-arriving files and re-runs are routine at this volume. |
| D12 | Moves between countries | One live row per member. A move deletes from the old country table, inserts into the new one, and logs `core.member_country_history`. | "Latest record wins" must not leave a member in two country tables. Full row-history (SCD2) is out of scope. |
| D13 | Rejected rows | Stay in `stg.member` with `is_valid = false` and `dq_errors`; they do not reach country tables. | Nothing is silently dropped; rejects are queryable. |
| D14 | Missing optional columns | Header-driven parsing: the sample has no `Post_Code` column although the spec lists it. The file is accepted, a `HEADER_MISSING_COLUMN` warning is recorded, and later columns do not shift. | Position-based parsing would have corrupted every field after column 8. |
| D15 | Redemption key | `txn_id` is assumed globally unique. Latest report of a `txn_id` wins, so `PENDING` → `COMPLETED` updates in place. **Confirm.** | If ids are only unique per partner the key must become `(partner, txn_id)`. |
| D16 | Orphan redemptions | Loaded anyway and exposed as `orphan_member = true`. | The profile feed can legitimately arrive after the redemption. |
| D17 | Snowflake constraints | `PRIMARY KEY` is declared but not enforced by Snowflake. Uniqueness comes from the dedupe + `MERGE` and is reported by the dq checks. | Platform behaviour. |
| D18 | Regex portability | Patterns are anchored explicitly (`^…$`). | `regexp_like()` is built in only from PostgreSQL 15 and matches anywhere in the string, unlike Snowflake's whole-string match. Older Postgres needs a shim (see `010_snowflake_shims.sql`), and 15+ would shadow it, so anchoring is what keeps all three identical. |
| D19 | Sample CSVs | Synthetic, derived from column names only. | The attached IND/AUS/USA files were visible to me as schema summaries, not row data. |

## Open questions for the product owner
1. DOB layout per source (D6) and whether US-sourced files use `MMDDYYYY`.
2. Is Member Name really the intended key (D2), or is that a documentation slip?
3. Never-flown members: stale or not (D5)?
4. Should rejected rows be returned to the source system as a reject file?
5. Is `txn_id` unique across partners (D15)?
6. Retention: how long to keep `raw.*` and `stg.*` (they grow fastest)?
