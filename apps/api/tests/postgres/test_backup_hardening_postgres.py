"""Regressions found in review: the import command, identity on stdin, latest vs. safety copy, crash recovery, signing secret, locks."""

from __future__ import annotations

import asyncio
import dataclasses
import io
import shutil
import sys

import pytest
from _backup_env import Env, needs_pg
from test_restore_engine_postgres import _db_names, _q, _users

from melorin.backup import catalog, cli, create, lock, restore
from melorin.backup.errors import BackupError

pytestmark = [pytest.mark.integration, needs_pg]


def test_every_subcommand_has_a_handler():
    sub = next(a for a in cli.build_parser()._actions if a.dest == "command")
    assert set(sub.choices) == set(cli._COMMANDS)


async def test_import_with_identity_on_stdin(env: Env, tmp_path, monkeypatch, capsys):
    made = (await create.create_backup(env.cfg, kind="manual")).entry
    outside = tmp_path / "offsite.age"
    shutil.copy2(made.path, outside)
    catalog.delete_backup(made)
    monkeypatch.setattr(cli.BackupConfig, "from_env", classmethod(lambda cls: env.cfg))
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(env.identity.read_bytes())))
    # cli.main() runs its own asyncio.run(): from inside this test's running loop it needs a thread of its own
    assert await asyncio.to_thread(cli.main, ["import", str(outside), "--identity", "-"]) == cli.EXIT_OK
    assert capsys.readouterr().out.strip() == catalog.list_backups(env.cfg.backup_dir)[0].name


def test_stdin_without_a_key_is_refused(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"")))
    assert cli.main(["import", "nothing.age", "--identity", "-"]) == cli.EXIT_FAILED
    assert "identity_missing" in capsys.readouterr().err


async def test_latest_is_not_the_undo_copy_of_the_previous_restore(env: Env):
    first = (await create.create_backup(env.cfg, kind="manual")).entry
    await restore.apply_restore(env.cfg, "latest", env.identity)
    await restore.commit(env.cfg)
    assert {e.kind for e in catalog.list_backups(env.cfg.backup_dir)} == {"manual", "pre-restore"}
    assert catalog.resolve(env.cfg.backup_dir, "latest").name == first.name


async def test_rollback_after_dying_before_the_first_rename(env: Env):
    await create.create_backup(env.cfg, kind="manual")
    live = env.db_name
    old_storage = env.cfg.storage_dir.with_name("storage.pre-restore-x")
    await _q(env.admin_url, f'alter database "{live}" allow_connections false')
    restore._write_state(
        env.cfg,
        {
            "phase": "swapping",
            "ts": "20260101T000000Z",
            "live_db": live,
            "old_db": f"{live}_pre_restore_20260101T000000Z",
            "scratch_db": f"{live}_restore_tmp_20260101T000000Z",
            "storage": str(env.cfg.storage_dir),
            "old_storage": str(old_storage),
        },
    )
    with pytest.raises(BackupError, match="did not finish"):
        await restore.commit(env.cfg)
    await restore.rollback(env.cfg)
    assert await _users(env) == 7 and restore.pending_state(env.cfg) is None
    assert live in await _db_names(env)


async def test_signing_secret_travels_with_the_keys(env: Env):
    source = dataclasses.replace(env.cfg, jwt_secret="the-original-signing-secret")  # pragma: allowlist secret
    await create.create_backup(source, kind="manual")
    target = dataclasses.replace(env.cfg, jwt_secret="a-brand-new-server-secret")  # pragma: allowlist secret
    plan = await restore.plan_restore(target, "latest", env.identity)
    assert plan.env_updates == {"MELORIN_JWT_SECRET": "the-original-signing-secret"}
    assert "the-original-signing-secret" not in str(plan.public())
    assert (await restore.plan_restore(source, "latest", env.identity)).env_updates == {}


async def test_a_second_restore_operation_is_refused_while_one_runs(env: Env):
    await create.create_backup(env.cfg, kind="manual")
    async with lock.hold(env.cfg.backup_dir, "restore"):
        with pytest.raises(BackupError) as caught:
            await restore.apply_restore(env.cfg, "latest", env.identity)
    assert caught.value.code == "busy"
    assert await _users(env) == 7


async def test_drill_works_in_the_backup_folder_and_leaves_nothing(env: Env):
    await create.create_backup(env.cfg, kind="manual")
    await restore.drill(env.cfg, "latest", env.identity)
    assert not list(env.cfg.backup_dir.glob(".work-*"))
