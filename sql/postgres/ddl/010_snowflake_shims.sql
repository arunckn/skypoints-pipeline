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

-- REGEXP_LIKE: deliberately NOT shimmed. PostgreSQL 15+ has a built-in regexp_like() that matches
-- anywhere in the string, whereas Snowflake's matches the whole string. A shim would be shadowed by
-- the built-in (pg_catalog wins), so every pattern in the shared SQL is explicitly anchored (^...$),
-- which means the same thing on both engines.
DROP FUNCTION IF EXISTS public.regexp_like(text, text);
