"""Scratch PostgreSQL database for data-preservation tests of the migrations: upgrade to a revision, plant rows, migrate, compare.

Rows are planted with foreign keys switched off and every required column the test does not care about filled by type, so a
test names only the columns its migration actually reads or moves.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

API = Path(__file__).resolve().parents[2]
ADMIN_URL = os.environ.get("TEST_PG_ADMIN_URL")


def alembic(url: str, *args: str) -> None:
    env = {**os.environ, "MELORIN_DATABASE_URL": url, "PYTHONPATH": str(API)}
    done = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=API, env=env, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors="replace")[-3000:]


async def _execute(url: str, statements: list[tuple[str, dict]], *, autocommit: bool = False, replica: bool = False) -> list:
    engine = create_async_engine(url, **({"isolation_level": "AUTOCOMMIT"} if autocommit else {}))
    results = []
    async with engine.connect() as conn:
        if replica:
            await conn.execute(text("SET session_replication_role = replica"))  # planted rows need no FK parents
        for sql, params in statements:
            result = await conn.execute(text(sql), params)
            results.append([tuple(r) for r in result.fetchall()] if result.returns_rows else None)
        if not autocommit:
            await conn.commit()
    await engine.dispose()
    return results


def query(url: str, sql: str, **params) -> list:
    return asyncio.run(_execute(url, [(sql, params)]))[0]


_BY_TYPE = {
    "uuid": uuid.uuid4,
    "integer": lambda: 0,
    "bigint": lambda: 0,
    "numeric": lambda: 0,
    "boolean": lambda: False,
    "timestamp with time zone": lambda: dt.datetime.now(dt.UTC),
    "json": lambda: "{}",
}


def insert(url: str, table: str, **values) -> uuid.UUID:
    """Plant one row; returns its id. Dict/list values are stored as JSON."""
    columns = query(
        url,
        "select column_name, data_type, character_maximum_length from information_schema.columns "
        "where table_schema = 'public' and table_name = :t and is_nullable = 'NO' and column_default is null",
        t=table,
    )
    row = {name: _BY_TYPE.get(kind, lambda: "x")() for name, kind, _size in columns if name not in values}
    row.update({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in values.items()})
    row.setdefault("id", uuid.uuid4())
    names = ", ".join(row)
    marks = ", ".join(f":{name}" for name in row)
    asyncio.run(_execute(url, [(f"insert into {table} ({names}) values ({marks})", row)], replica=True))
    return row["id"]


@contextmanager
def scratch_database():
    name = f"melorin_mg_{uuid.uuid4().hex[:8]}"
    asyncio.run(_execute(ADMIN_URL, [(f"CREATE DATABASE {name}", {})], autocommit=True))
    try:
        yield ADMIN_URL.rsplit("/", 1)[0] + "/" + name
    finally:
        asyncio.run(_execute(ADMIN_URL, [(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)", {})], autocommit=True))
