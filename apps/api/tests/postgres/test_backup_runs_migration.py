"""``0002_backup_runs_history`` must move EVERY existing database forward, not only the empty ones.

The five history columns first lived inside the baseline itself, so a database that was already at ``0001`` stayed without them and the
backup history failed with ``column "kind" does not exist``. Runs only when ``TEST_PG_ADMIN_URL`` is set; it creates and drops scratch databases.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

API = Path(__file__).resolve().parents[2]
ADMIN_URL = os.environ.get("TEST_PG_ADMIN_URL")

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not ADMIN_URL, reason="TEST_PG_ADMIN_URL not set")]

NEW_COLUMNS = {"kind", "file_name", "note", "requested_by", "finished_at"}


def _alembic(url: str, *args: str) -> None:
    env = {**os.environ, "MELORIN_DATABASE_URL": url, "PYTHONPATH": str(API)}
    subprocess.run([sys.executable, "-m", "alembic", *args], cwd=API, env=env, check=True, capture_output=True)


async def _sql(url: str, sql: str, *, scalar: bool = False):
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text(sql))
            return result.all() if scalar else None
    finally:
        await engine.dispose()


async def _columns(url: str) -> set[str]:
    rows = await _sql(url, "select column_name from information_schema.columns where table_name = 'backup_runs'", scalar=True)
    return {r[0] for r in rows}


@pytest.fixture
def db():
    name = f"melorin_mg_{uuid.uuid4().hex[:8]}"
    url = ADMIN_URL.rsplit("/", 1)[0] + "/" + name
    asyncio.run(_sql(ADMIN_URL, f"CREATE DATABASE {name}"))
    yield url
    asyncio.run(_sql(ADMIN_URL, f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))


def test_a_database_at_the_baseline_gets_the_columns_and_keeps_its_rows(db):
    _alembic(db, "upgrade", "0001_initial_baseline")
    assert asyncio.run(_columns(db)).isdisjoint(NEW_COLUMNS)  # what a database built from main looks like
    asyncio.run(_sql(db, "insert into backup_runs (id, status, created_at) values (gen_random_uuid(), 'succeeded', now())"))
    _alembic(db, "upgrade", "head")
    assert NEW_COLUMNS <= asyncio.run(_columns(db))
    rows = asyncio.run(_sql(db, "select kind, file_name, finished_at from backup_runs", scalar=True))
    assert [tuple(r) for r in rows] == [("scheduled", None, None)]


def test_a_database_that_already_has_the_columns_is_not_an_error(db):
    """Built from the earlier, edited baseline: at revision 0001 but with the columns. 0002 must add only what is missing."""
    _alembic(db, "upgrade", "0001_initial_baseline")
    asyncio.run(_sql(db, "alter table backup_runs add column kind varchar(16) not null default 'scheduled'"))
    asyncio.run(_sql(db, "alter table backup_runs add column note varchar(200)"))
    _alembic(db, "upgrade", "head")
    assert NEW_COLUMNS <= asyncio.run(_columns(db))


def test_downgrade_removes_only_what_0002_added_and_can_be_repeated(db):
    _alembic(db, "upgrade", "head")
    _alembic(db, "downgrade", "0001_initial_baseline")
    assert asyncio.run(_columns(db)).isdisjoint(NEW_COLUMNS)
    _alembic(db, "upgrade", "head")
    assert NEW_COLUMNS <= asyncio.run(_columns(db))
