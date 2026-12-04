-- PostgreSQL-only shims so the transform SQL can be written once in Snowflake-style
-- and run unchanged on local Postgres. Snowflake has these natively; this file has no
-- Snowflake counterpart.

-- TRY_TO_DATE(str, fmt): NULL instead of an error. Round-trips through to_char so that
-- Postgres' lenient to_date() (which skips separators) cannot accept e.g. '2010-10-12' for 'YYYYMMDD'.
CREATE OR REPLACE FUNCTION public.try_to_date(s text, fmt text) RETURNS date
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE d date;
BEGIN
  IF s IS NULL OR btrim(s) = '' THEN RETURN NULL; END IF;
  d := to_date(btrim(s), fmt);
  IF to_char(d, fmt) <> btrim(s) THEN RETURN NULL; END IF;
  RETURN d;
EXCEPTION WHEN OTHERS THEN
  RETURN NULL;
END $$;

-- DATEDIFF('day', start, end) -> integer (only the unit we use)
CREATE OR REPLACE FUNCTION public.datediff(unit text, d1 date, d2 date) RETURNS integer
LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE lower(unit) WHEN 'day' THEN (d2 - d1) END
$$;

-- REGEXP_LIKE(str, pattern): PostgreSQL only has this built in from version 15; older versions
-- (e.g. 14, common on dev machines) fail with "function regexp_like does not exist".
-- This shim is a plain unanchored match. On 15+ the built-in (pg_catalog) shadows it, which is fine
-- because it behaves the same way. Snowflake's version matches the WHOLE string, so every pattern in
-- the shared SQL is explicitly anchored (^...$) and means the same thing on all three.
CREATE OR REPLACE FUNCTION public.regexp_like(s text, p text) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
  SELECT s ~ p
$$;
