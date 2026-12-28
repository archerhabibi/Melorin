"""The restore drill (scripts/backup_restore_drill.sh, restore_drill_latest.sh, `verify --drill`): proves a backup restores, touches nothing live."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

import pytest
from _backup_env import Env, needs_pg

from melorin.backup import create, restore
from melorin.backup.errors import BackupError

pytestmark = [pytest.mark.integration, needs_pg]
ROOT = Path(__file__).resolve().parents[4]


async def _drill_dbs(env: Env) -> set[str]:
    import asyncpg

    from melorin.backup.pg import parse_database_url

    conn = await asyncpg.connect(**parse_database_url(env.admin_url).connect_kwargs())
    try:
        return {r["datname"] for r in await conn.fetch("select datname from pg_database where datname like 'melorin_restore_drill_%'")}
    finally:
        await conn.close()


async def test_drill_restores_into_a_scratch_database_and_cleans_up(env: Env):
    entry = (await create.create_backup(env.cfg)).entry
    res = await restore.drill(env.cfg, entry.name, env.identity)
    assert res["rows"] == 11 and res["tables"] == 12 and res["alembic"] == "0001_initial_baseline"
    assert await _drill_dbs(env) == set()


async def test_drill_leaves_the_live_database_untouched(env: Env):
    entry = (await create.create_backup(env.cfg)).entry
    await restore.drill(env.cfg, entry.name, env.identity)
    assert restore.pending_state(env.cfg) is None
    assert (env.cfg.storage_dir / "aa" / "one").read_bytes() == env.storage_files["aa/one"]


async def test_drill_refuses_a_stale_backup(env: Env):
    old = (await create.create_backup(env.cfg, now=dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3))).entry
    with pytest.raises(BackupError) as exc:
        await restore.drill(env.cfg, old.name, env.identity, max_age_hours=24)
    assert exc.value.code == "backup_stale"


async def test_drill_refuses_a_corrupted_bundle(env: Env):
    entry = (await create.create_backup(env.cfg)).entry
    with entry.path.open("ab") as fh:
        fh.write(b"tampered")
    with pytest.raises(BackupError) as exc:
        await restore.drill(env.cfg, entry.name, env.identity)
    assert exc.value.code == "checksum_mismatch"
    assert await _drill_dbs(env) == set()


def test_shell_wrappers_run_the_engine(env: Env):
    import asyncio

    entry = asyncio.run(create.create_backup(env.cfg)).entry
    environ = {
        **os.environ,
        "MELORIN_PYTHON": sys.executable,
        "PYTHONPATH": str(ROOT / "apps" / "api"),
        "BACKUP_ARCHIVE": str(entry.path),
        "BACKUP_IDENTITY_FILE": str(env.identity),
        "MELORIN_DATABASE_URL": env.cfg.database_url,
    }
    verify = subprocess.run(
        ["bash", str(ROOT / "scripts" / "backup_restore_verify.sh")], capture_output=True, text=True, env=environ, check=False
    )
    assert verify.returncode == 0, verify.stderr
    drill = subprocess.run(
        ["bash", str(ROOT / "scripts" / "backup_restore_drill.sh")], capture_output=True, text=True, env=environ, check=False
    )
    assert drill.returncode == 0, drill.stderr
    assert "restore drill passed" in drill.stdout


def test_latest_drill_script_picks_the_newest_bundle_from_a_directory(env: Env, tmp_path):
    import asyncio

    asyncio.run(create.create_backup(env.cfg, now=dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=5)))
    newest = asyncio.run(create.create_backup(env.cfg)).entry
    environ = {
        **os.environ,
        "MELORIN_PYTHON": sys.executable,
        "BACKUP_SOURCE": str(env.cfg.backup_dir),
        "BACKUP_IDENTITY_FILE": str(env.identity),
        "MELORIN_DATABASE_URL": env.cfg.database_url,
        "MELORIN_RPO_HOURS": "24",
        "RESTORE_DRILL_LOG": str(tmp_path / "drill.log"),
    }
    out = subprocess.run(
        ["bash", str(ROOT / "scripts" / "restore_drill_latest.sh")], capture_output=True, text=True, env=environ, check=False
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "RESTORE DRILL OK" in (tmp_path / "drill.log").read_text() and newest.name in out.stdout


async def test_drill_removes_scratch_databases_that_a_killed_drill_left_behind(env: Env):
    """A drill killed with SIGKILL never reaches its ``finally``: its scratch database, a full copy of the data, used to stay forever."""
    from _backup_env import _admin_exec

    now = dt.datetime.now(dt.timezone.utc)
    stale = f"melorin_restore_drill_{now - dt.timedelta(days=3):%Y%m%dT%H%M%SZ}_aaaaaaaaaaaa"
    running = f"melorin_restore_drill_{now - dt.timedelta(minutes=5):%Y%m%dT%H%M%SZ}_bbbbbbbbbbbb"  # another drill, still working
    by_hand = "melorin_restore_drill_made_by_hand"  # not ours to judge
    names = (stale, running, by_hand)
    try:
        for name in names:
            await _admin_exec(env.admin_url, f'create database "{name}"')
        entry = (await create.create_backup(env.cfg)).entry
        await restore.drill(env.cfg, entry.name, env.identity)
        assert await _drill_dbs(env) == {running, by_hand}
    finally:
        for name in names:
            await _admin_exec(env.admin_url, f'drop database if exists "{name}" with (force)')
