# Rails layer (API-only) — NOT RUN

> **Status: written but never executed.** RubyGems was unreachable in the environment this repo was built in,
> so `rails new` could not run and none of these files has been loaded by Rails or tested. Treat them as a
> reviewed starting point and expect small fixes on first boot.

Purpose: orchestrate and monitor the pipeline. It holds **no data logic**; every rule lives in `sql/` and
`config/`, so there is one implementation. The Rails app shells out to the `skypoints` CLI.

## Wire-up

```bash
rails new skypoints_api --api -d postgresql --skip-test
cd skypoints_api
cp -r ../rails/lib ../rails/app ../rails/config .       # merge, do not overwrite generated files
# config/routes.rb:   resources :loads, only: %i[index show]
# config/database.yml: point at the same database the pipeline uses (schemas raw/stg/core/ref/dq already exist)
# environment: SKYPOINTS_DSN=postgresql://...   SKYPOINTS_BIN=skypoints (pip install the pipeline on the same host)
bin/rails skypoints:load_members[path/to/members_20240115.txt,skypoints_pipe]
bin/rails s     # GET /loads, GET /loads/:id (audit + dq checks)
```

## Files

- `lib/skypoints/runner.rb` — runs the CLI, raises on non-zero exit, returns parsed `--json` output.
- `lib/tasks/skypoints.rake` — `skypoints:init`, `skypoints:load_members[file,source]`, `skypoints:load_redemptions[file]`.
- `app/jobs/ingest_feed_job.rb` — ActiveJob wrapper for a file-arrival trigger (retries are safe: loads are idempotent).
- `app/models/load_audit.rb`, `check_result.rb` — read-only models over `dq.load_audit` / `dq.check_result`.
- `app/controllers/loads_controller.rb` — JSON endpoints for load status and data-quality results.
