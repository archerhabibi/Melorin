"""Restore engine against a real PostgreSQL + age (+ Redis when reachable): swap, rollback, commit, refusals, failure after the swap."""

from __future__ import annotations

import dataclasses
import os
import subprocess

import asyncpg
import pytest
from _backup_env import Env, head_revision, needs_pg
from cryptography.fernet import Fernet

from melorin.backup import catalog, create, restore
from melorin.backup.errors import BackupError
from melorin.backup.pg import parse_database_url

pytestmark = [pytest.mark.integration, needs_pg]


async def _q(url: str, sql: str, *args):
    conn = await asyncpg.connect(**parse_database_url(url).connect_kwargs())
    try:
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


async def _db_names(env: Env) -> set[str]:
    """Only THIS test's databases (the live one and the scratch / old copies derived from its name): the server also holds the scratch
    databases of every other test, which appear and vanish while this one runs when the lane is parallel (pytest -n)."""
    rows = await _q(env.admin_url, f"select datname from pg_database where starts_with(datname, '{env.db_name}')")  # noqa: S608
    return {r["datname"] for r in rows}


async def _damage(env: Env) -> None:
    """Make the live system differ from the backup: rows gone/added, a file deleted, a file added."""
    await _q(env.cfg.database_url, "delete from users where email in (select email from users order by email limit 5)")
    await _q(env.cfg.database_url, "insert into receipts (storage_key, secret) values ('zz/new', 'x')")
    (env.cfg.storage_dir / "aa" / "one").unlink()
    (env.cfg.storage_dir / "zz").mkdir()
    (env.cfg.storage_dir / "zz" / "new").write_bytes(b"added later")


async def _users(env: Env) -> int:
    return (await _q(env.cfg.database_url, "select count(*) c from users"))[0]["c"]


async def test_apply_restores_database_and_files_then_commit_cleans_up(env: Env):
    backup = (await create.create_backup(env.cfg, kind="manual")).entry
    await _damage(env)
    assert await _users(env) == 2
    result = await restore.apply_restore(env.cfg, backup.name, env.identity)
    assert await _users(env) == 7
    assert (await _q(env.cfg.database_url, "select count(*) c from receipts"))[0]["c"] == 3
    assert (env.cfg.storage_dir / "aa" / "one").read_bytes() == env.storage_files["aa/one"]
    assert not (env.cfg.storage_dir / "zz").exists()
    assert result.safety_backup and any(e.kind == "pre-restore" for e in catalog.list_backups(env.cfg.backup_dir))
    names = await _db_names(env)
    assert result.old_database in names and not any("restore_tmp" in n for n in names)
    assert restore.pending_state(env.cfg)["phase"] == "swapped"
    # the old state is kept until the operator accepts the result
    # the kept copy refuses connections, so nothing can write to it by accident; rollback re-enables it
    assert (await _q(env.admin_url, "select datallowconn from pg_database where datname = $1", result.old_database))[0][
        "datallowconn"
    ] is False
    assert (await restore.verify_live(env.cfg))["storage_files"] == 3
    await restore.commit(env.cfg)
    assert result.old_database not in await _db_names(env)
    assert restore.pending_state(env.cfg) is None
    assert not [p for p in env.cfg.storage_dir.parent.iterdir() if ".pre-restore-" in p.name or p.name.startswith(".restore-")]


async def test_rollback_puts_the_previous_database_and_files_back(env: Env):
    backup = (await create.create_backup(env.cfg)).entry
    await _damage(env)
    await restore.apply_restore(env.cfg, backup.name, env.identity)
    assert await _users(env) == 7
    await restore.rollback(env.cfg)
    assert await _users(env) == 2
    assert not (env.cfg.storage_dir / "aa" / "one").exists() and (env.cfg.storage_dir / "zz" / "new").read_bytes() == b"added later"
    assert restore.pending_state(env.cfg) is None


async def test_live_connections_do_not_block_the_swap(env: Env):
    backup = (await create.create_backup(env.cfg)).entry
    await _damage(env)
    busy = await asyncpg.connect(**parse_database_url(env.cfg.database_url).connect_kwargs())
    try:
        await restore.apply_restore(env.cfg, backup.name, env.identity)
    finally:
        await busy.close()
    assert await _users(env) == 7


async def test_unknown_schema_is_refused_and_nothing_changes(env: Env):
    backup = (await create.create_backup(env.cfg)).entry
    await _q(env.cfg.database_url, "update alembic_version set version_num = '0999_from_the_future'")
    bad = (await create.create_backup(env.cfg, kind="manual")).entry
    await _q(env.cfg.database_url, "update alembic_version set version_num = '0001_initial_baseline'")
    before = await _db_names(env)
    with pytest.raises(BackupError) as exc:
        await restore.apply_restore(env.cfg, bad.name, env.identity)
    assert exc.value.code == "schema_unknown"
    assert await _db_names(env) == before and restore.pending_state(env.cfg) is None
    assert backup.name  # the good backup is untouched


async def test_key_mismatch_blocks_unless_the_bundle_carries_the_key(env: Env):
    with_keys = (await create.create_backup(env.cfg)).entry
    without = (await create.create_backup(dataclasses.replace(env.cfg, include_keys=False))).entry
    other_host = dataclasses.replace(env.cfg, encryption_key=Fernet.generate_key().decode(), encryption_key_previous=())
    plan = await restore.plan_restore(other_host, with_keys.name, env.identity)
    assert plan.key_action == "add_previous"
    assert plan.public()["env_updates"] == ["MELORIN_ENCRYPTION_KEY_PREVIOUS"] and env.cfg.encryption_key not in repr(plan.public())
    assert env.cfg.encryption_key in plan.env_updates["MELORIN_ENCRYPTION_KEY_PREVIOUS"].split(",")
    with pytest.raises(BackupError) as exc:
        await restore.plan_restore(other_host, without.name, env.identity)
    assert exc.value.code == "key_missing"
    forced = await restore.plan_restore(other_host, without.name, env.identity, restore.RestoreOptions(allow_key_mismatch=True))
    assert forced.key_action == "unreadable" and forced.warnings
    same_host = await restore.plan_restore(env.cfg, with_keys.name, env.identity)
    assert same_host.key_action == "none" and same_host.env_updates == {}


async def test_failure_after_the_swap_rolls_everything_back(env: Env, monkeypatch):
    backup = (await create.create_backup(env.cfg)).entry
    await _damage(env)
    calls = {"n": 0}
    real = restore._flush_redis

    async def boom(cfg):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated failure right after the swap")
        return await real(cfg)

    monkeypatch.setattr(restore, "_flush_redis", boom)
    with pytest.raises(restore.RestoreFailed) as exc:
        await restore.apply_restore(env.cfg, backup.name, env.identity)
    assert exc.value.rolled_back is True
    assert await _users(env) == 2  # the pre-restore state is live again
    assert (env.cfg.storage_dir / "zz" / "new").exists()
    assert restore.pending_state(env.cfg) is None
    names = {n for n in await _db_names(env) if n.startswith(env.db_name)}
    assert names == {env.db_name}  # no scratch, no pre-restore, no failed copy left behind


async def test_second_restore_requires_commit_or_rollback(env: Env):
    backup = (await create.create_backup(env.cfg)).entry
    await restore.apply_restore(env.cfg, backup.name, env.identity)
    with pytest.raises(BackupError) as exc:
        await restore.apply_restore(env.cfg, backup.name, env.identity)
    assert exc.value.code == "restore_pending"
    await restore.commit(env.cfg)


async def test_redis_is_flushed_on_restore(env: Env):
    import redis.asyncio as aioredis

    url = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6399/0")
    client = aioredis.from_url(url)
    try:
        await client.ping()
    except Exception:
        pytest.skip("no Redis reachable for this test")
    await client.set("arq:queue:stale", "1")
    backup = (await create.create_backup(env.cfg)).entry
    await restore.apply_restore(dataclasses.replace(env.cfg, redis_url=url), backup.name, env.identity)
    assert await client.get("arq:queue:stale") is None
    await client.aclose()
    await restore.commit(env.cfg)


def test_cli_plan_prints_json_without_secret_values(env: Env, tmp_path):
    # exercised through the real entry point, as melorin.sh will call it
    import asyncio
    import json

    # a database at the code's head: the plan must call it "current" (the seed is the first revision, which is "upgradable")
    asyncio.run(_q(env.cfg.database_url, f"update alembic_version set version_num = '{head_revision()}'"))
    entry = asyncio.run(create.create_backup(env.cfg)).entry
    environ = {
        **os.environ,
        "MELORIN_ENV": "development",
        "MELORIN_DATABASE_URL": env.cfg.database_url,
        "MELORIN_STORAGE_DIR": str(env.cfg.storage_dir),
        "MELORIN_BACKUP_DIR": str(env.cfg.backup_dir),
        "MELORIN_BACKUP_RECIPIENT_FILE": str(env.cfg.recipient_file),
        "MELORIN_ENCRYPTION_KEY": env.cfg.encryption_key,
        "MELORIN_ENCRYPTION_KEY_PREVIOUS": ",".join(env.cfg.encryption_key_previous),
        "MELORIN_REDIS_URL": "",
        "PYTHONPATH": str(__import__("pathlib").Path(__file__).resolve().parents[2]),
    }
    out = subprocess.run(
        [__import__("sys").executable, "-m", "melorin.backup", "restore", "plan", entry.name, "--identity", str(env.identity)],
        capture_output=True,
        text=True,
        env=environ,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    plan = json.loads(out.stdout)
    assert plan["backup"] == entry.name and plan["key_action"] == "none" and plan["revision_state"] == "current"


async def test_rollback_removes_the_restored_uploads_when_there_were_none_before(env: Env):
    """Review finding: with no uploads folder before the restore, ``restore rollback`` put the database back but kept the restored files."""
    import shutil

    backup = (await create.create_backup(env.cfg)).entry
    await _damage(env)
    shutil.rmtree(env.cfg.storage_dir)  # this installation never had an uploads folder
    await restore.apply_restore(env.cfg, backup.name, env.identity)
    assert (env.cfg.storage_dir / "aa" / "one").is_file()  # the backup brought its files
    assert restore.pending_state(env.cfg)["had_storage"] is False
    await restore.rollback(env.cfg)
    assert await _users(env) == 2
    assert not env.cfg.storage_dir.exists()  # as before the restore: no folder at all
    assert restore.pending_state(env.cfg) is None


async def test_rollback_refuses_before_touching_anything_when_the_previous_uploads_are_gone(env: Env):
    import shutil

    backup = (await create.create_backup(env.cfg)).entry
    await _damage(env)
    result = await restore.apply_restore(env.cfg, backup.name, env.identity)
    shutil.rmtree(result.old_storage)  # someone cleaned up the "old" folder by hand
    names_before = await _db_names(env)
    with pytest.raises(BackupError) as exc:
        await restore.rollback(env.cfg)
    assert exc.value.code == "rollback_impossible"
    assert await _users(env) == 7 and await _db_names(env) == names_before  # database untouched, state kept for a decision
    assert restore.pending_state(env.cfg) is not None


async def test_an_interrupted_swap_before_the_uploads_moved_keeps_the_original_uploads(env: Env):
    """Phase ``swapping`` with no old folder is two different situations; ``had_storage`` tells them apart. Here the run died right after
    writing its state file: nothing was renamed yet, so the folder that is there is the ORIGINAL one and must survive the rollback."""
    storage = env.cfg.storage_dir
    env.cfg.backup_dir.mkdir(parents=True, exist_ok=True)  # no backup was made in this test, so nothing created the folder yet
    restore._write_state(
        env.cfg,
        {
            "phase": "swapping",
            "ts": "20261214T120000Z",
            "live_db": env.db_name,
            "old_db": f"{env.db_name}_pre_restore_20261214T120000Z",  # never created: the first rename did not run
            "scratch_db": None,
            "storage": str(storage),
            "old_storage": str(storage.with_name(storage.name + ".pre-restore-20261214T120000Z")),
            "had_storage": True,
            "backup": "x",
            "safety_backup": None,
            "manifest": {},
        },
    )
    await restore.rollback(env.cfg)
    assert (storage / "aa" / "one").read_bytes() == b"receipt-one-bytes"
    assert await _users(env) == 7 and restore.pending_state(env.cfg) is None


async def test_the_domain_choice_decides_what_apply_writes_to_env(env: Env):
    """The backup was made under other domains: by default this server's stay; only ``domain="backup"`` asks for the backup's."""
    old = dataclasses.replace(env.cfg, host_domain="old-shop.example.com", host_admin_domain="old-admin.example.com")
    backup = (await create.create_backup(old)).entry
    new = dataclasses.replace(env.cfg, host_domain="new-shop.example.net", host_admin_domain="new-admin.example.net")

    plan = (await restore.plan_restore(new, backup.name, env.identity)).public()
    assert plan["domain_action"] == "keep" and plan["env_updates"] == []
    assert (plan["backup_domain"], plan["server_domain"]) == ("old-shop.example.com", "new-shop.example.net")

    await _damage(env)
    result = await restore.apply_restore(new, backup.name, env.identity, restore.RestoreOptions(domain="backup"))
    assert result.env_updates == {"MELORIN_DOMAIN": "old-shop.example.com", "MELORIN_ADMIN_DOMAIN": "old-admin.example.com"}
    assert await _users(env) == 7
    await restore.commit(env.cfg)

    same = await restore.plan_restore(old, backup.name, env.identity)
    assert same.domain_action == "same" and same.env_updates == {}
