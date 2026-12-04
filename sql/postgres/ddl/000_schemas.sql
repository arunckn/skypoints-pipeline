-- Layers: raw (as received) -> stg (typed, derived, validated) -> core (per-country targets)
-- ref = reference data synced from config/*.yml, dq = audit + data-quality results
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS ref;
CREATE SCHEMA IF NOT EXISTS dq;
