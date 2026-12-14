"""A rename that PostgreSQL carried out but whose answer never reached us must not strand the live database under its ``_pre_restore_`` name.

Real PostgreSQL + age, like ``test_restore_engine_postgres``: the first ``_rename`` (live -> pre-restore) is executed for real and then the
caller sees an error, once with the connection still open and once with it dead.
"""

from __future__ import annotations

import asyncpg
import pytest
from _backup_env import Env, needs_pg

from melorin.backup import create, restore
from melorin.backup.errors import BackupError
from melorin.backup.pg import parse_database_url

pytestmark = [pytest.mark.integration, needs_pg]


async def _q(url: str, sql: str):
    conn = await asyncpg.connect(**parse_database_url(url).connect_kwargs())
    try:
        return await conn.fetch(sql)
    finally:
        await conn.close()


async def _own_databases(env: Env) -> set[str]:
    rows = await _q(env.admin_url, "select datname from pg_database")
    return {r["datname"] for r in rows if r["datname"].startswith(env.db_name)}


async def _damage(env: Env) -> None:
    await _q(env.cfg.database_url, "delete from users where id <= 5")


async def _users(env: Env) -> int:
    return (await _q(env.cfg.database_url, "select count(*) c from users"))[0]["c"]


@pytest.mark.parametrize("connection_dies", [False, True])
async def test_lost_answer_of_the_first_rename_is_rolled_back(env: Env, monkeypatch, connection_dies: bool):
    backup = (await create.create_backup(env.cfg)).entry
    await _damage(env)
    real = restore._rename
    calls = {"n": 0}

    async def rename_then_lose_the_answer(conn, old, new):
        calls["n"] += 1
        await real(conn, old, new)
        if calls["n"] == 1:
            if connection_dies:
                conn.terminate()
            raise ConnectionResetError("simulated: the answer of the rename was lost")

    monkeypatch.setattr(restore, "_rename", rename_then_lose_the_answer)
    with pytest.raises(restore.RestoreFailed) as exc:
        await restore.apply_restore(env.cfg, backup.name, env.identity)
    assert exc.value.rolled_back is True
    assert await _users(env) == 2  # the pre-restore state is live again under its own name
    assert restore.pending_state(env.cfg) is None
    assert await _own_databases(env) == {env.db_name}  # no scratch, no pre-restore copy left behind


async def test_tampered_state_file_cannot_make_commit_or_rollback_touch_other_things(env: Env):
    import json

    backup = (await create.create_backup(env.cfg)).entry
    await restore.apply_restore(env.cfg, backup.name, env.identity)
    state_file = env.cfg.backup_dir / restore.STATE_NAME
    good = json.loads(state_file.read_text())
    for field, bad in (("old_db", "postgres"), ("live_db", "postgres"), ("old_storage", "/etc"), ("storage", "/var/lib")):
        state_file.write_text(json.dumps({**good, field: bad}))
        for action in (restore.commit, restore.rollback):
            with pytest.raises(BackupError) as exc:
                await action(env.cfg)
            assert exc.value.code == "bad_state", (field, action.__name__)
    assert "postgres" in {r["datname"] for r in await _q(env.admin_url, "select datname from pg_database")}
    state_file.write_text(json.dumps(good))
    await restore.rollback(env.cfg)  # the untouched state still works
    assert await _own_databases(env) == {env.db_name}
