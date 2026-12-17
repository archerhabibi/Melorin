"""``pg_client`` must never hand back a client of another major than the server (a newer pg_dump makes a dump an older server rejects).

CI found it the hard way: the runner's default pg_dump was newer than the postgres:16 service and 15 restore tests failed with
``unrecognized configuration parameter "transaction_timeout"``. The engine now refuses at backup time instead of at restore time.
"""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from melorin.backup import pg
from melorin.backup.errors import BackupError
from melorin.backup.restore import _async_url

NO_SUCH_MAJOR = 99  # /usr/lib/postgresql/99/bin never exists, so only the PATH fallback is exercised


def _fake_client(tmp_path: Path, banner: str) -> str:
    script = tmp_path / "pg_dump"
    script.write_text(f"#!/bin/sh\necho '{banner}'\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return str(script)


def test_a_client_of_another_major_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(pg.shutil, "which", lambda name: _fake_client(tmp_path, "pg_dump (PostgreSQL) 18.1"))
    with pytest.raises(BackupError) as err:
        pg.pg_client("pg_dump", NO_SUCH_MAJOR)
    assert err.value.code == "tool_mismatch" and "postgresql-client-99" in str(err.value)


def test_a_fallback_client_of_the_same_major_is_fine(tmp_path, monkeypatch):
    fake = _fake_client(tmp_path, "pg_dump (PostgreSQL) 99.2 (Debian 99.2-1)")
    monkeypatch.setattr(pg.shutil, "which", lambda name: fake)
    assert pg.pg_client("pg_dump", NO_SUCH_MAJOR) == fake


def test_without_a_known_server_major_nothing_is_compared(tmp_path, monkeypatch):
    fake = _fake_client(tmp_path, "pg_dump (PostgreSQL) 18.1")
    monkeypatch.setattr(pg.shutil, "which", lambda name: fake)
    assert pg.pg_client("pg_dump") == fake


def test_an_unreadable_version_is_not_a_reason_to_refuse(tmp_path, monkeypatch):
    fake = _fake_client(tmp_path, "something unexpected")
    monkeypatch.setattr(pg.shutil, "which", lambda name: fake)
    assert pg.pg_client("pg_dump", NO_SUCH_MAJOR) == fake


def test_a_missing_client_is_still_tool_missing(monkeypatch):
    monkeypatch.setattr(pg.shutil, "which", lambda name: None)
    with pytest.raises(BackupError) as err:
        pg.pg_client("pg_dump", NO_SUCH_MAJOR)
    assert err.value.code == "tool_missing"


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgresql://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgres://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
    ],
)
def test_alembic_always_gets_an_async_driver(given, expected):
    assert _async_url(given) == expected
