#!/usr/bin/env bash
# Live-demo script: rebuilds a clean database and walks through every deliverable.
# Usage: SKYPOINTS_DSN=postgresql://user@host:5432/skypoints_dev scripts/demo.sh
set -euo pipefail
cd "$(dirname "$0")/.."
: "${SKYPOINTS_DSN:?set SKYPOINTS_DSN, e.g. postgresql://postgres@localhost:5432/skypoints_dev}"
q() { psql "$SKYPOINTS_DSN" -X -q -P pager=off "$@"; }
step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

step "1. Reset (dev DB only) and create schema (raw, staging, per-country tables, views)"
SKYPOINTS_ALLOW_RESET=1 skypoints reset --yes && skypoints init

step "2. Day 1: the exact sample from the design document"
skypoints load-members data/samples/members_20240115.txt --source skypoints_pipe
q -c "SELECT table_name FROM information_schema.tables WHERE table_schema='core' AND table_name LIKE 'table\_%' ORDER BY 1"
q -c "SELECT member_id, member_name, country_code, dob, age_years, last_flight_date, stale_member FROM core.v_member_all ORDER BY country_code"

step "3. Day 2: dirty data + Elena moves USA -> CAN + duplicate Ravi rows"
skypoints load-members data/samples/members_20240116.txt --source skypoints_pipe
q -c "SELECT member_id, line_no, dq_errors FROM stg.member WHERE NOT is_valid ORDER BY line_no"
q -c "SELECT * FROM core.member_country_history"
q -c "SELECT 'table_usa' t, count(*) FROM core.table_usa WHERE member_id='223457' UNION ALL SELECT 'table_canada', count(*) FROM core.table_canada WHERE member_id='223457'"

step "4. Other sources: IND / AUS / USA files (different layouts, same pipeline)"
for s in IND AUS USA; do skypoints load-members "data/samples/${s}_20240115.csv" --source "$(echo $s | tr A-Z a-z)_csv" | head -1; done

step "5. JSON redemptions: flatten, validate, join back to member"
skypoints load-redemptions data/samples/redemptions_20240115.ndjson
skypoints load-redemptions data/samples/redemptions_20240116.ndjson     # RX10092 PENDING -> COMPLETED
q -c "SELECT txn_id, member_name, country_code, miles_redeemed, status, orphan_member FROM core.v_redemption_member ORDER BY txn_id"

step "6. Data-quality results for day 1"
q -c "SELECT check_name, severity, failed_count, total_count FROM dq.check_result WHERE load_id LIKE 'skypoints_pipe_20240115%' AND (status='FAIL' OR severity='INFO') ORDER BY check_id"

step "7. Re-running a file is a no-op"
skypoints load-members data/samples/members_20240115.txt --source skypoints_pipe
