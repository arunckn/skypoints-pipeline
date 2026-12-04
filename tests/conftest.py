from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

import psycopg
import pytest

from skypoints.config import CONFIG_DIR, load_config
from skypoints.pipeline import Pipeline

SAMPLES = Path(__file__).resolve().parents[1] / "data" / "samples"
ADMIN_DSN = os.environ.get("SKYPOINTS_TEST_ADMIN_DSN", "postgresql://postgres@localhost:5433/postgres")


def _dsn_for(db: str) -> str:
    base, _, _ = ADMIN_DSN.rpartition("/")
    return f"{base}/{db}"


@pytest.fixture(scope="session")
def test_db():
    """A throwaway database so tests never touch real data."""
    name = f"skypoints_test_{uuid.uuid4().hex[:8]}"
    try:
        admin = psycopg.connect(ADMIN_DSN, autocommit=True)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable ({exc}); set SKYPOINTS_TEST_ADMIN_DSN")
    admin.execute(f"CREATE DATABASE {name}")
    try:
        yield _dsn_for(name)
    finally:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.close()


@pytest.fixture
def pipe(test_db):
    conn = psycopg.connect(test_db)
    p = Pipeline(conn, load_config())
    p.init_schema()
    yield p
    conn.rollback()
    with conn.cursor() as cur:       # reset data, keep schema + reference tables
        cur.execute("TRUNCATE raw.member_feed, raw.redemption_feed, stg.member, stg.redemption, "
                    "core.member_directory, core.member_country_history, core.redemption, "
                    "dq.load_audit, dq.check_result")
        for c in p.cfg.countries:
            cur.execute(f"TRUNCATE core.{c.table}")
    conn.commit()
    conn.close()


@pytest.fixture
def cfg_copy(tmp_path):
    """A writable copy of config/ for tests that change configuration."""
    dest = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, dest)
    return dest


def rows(pipe: Pipeline, sql: str, params=()):
    with pipe.conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def write_pipe_file(path: Path, details: list[str], header: str | None = None) -> Path:
    header = header or ("|H|Member_Name|Member_Id|Enrollment_Date|Last_Flight_Date|Tier_Code|Agent_Name|"
                        "State|Country|DOB|Is_Active")
    path.write_text(header + "\n" + "\n".join(details) + "\n", encoding="utf-8")
    return path
