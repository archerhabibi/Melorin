"""A real ``python -m melorin.backup create`` killed with SIGKILL (OOM killer, ``docker kill``, power cut) while the unencrypted dump is on disk.

The unit tests plant leftovers by hand. This one makes the real process leave them, so a rename in ``create`` that ``catalog.sweep_leftovers``
does not know about would show up here. ``age`` is replaced by a shim that stops the run at the moment that matters: the whole database is
in ``.work-*/melorin.dump`` in plain text and nothing has been encrypted yet.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from _backup_env import Env, needs_pg

from melorin.backup import catalog, create
from melorin.backup.bundle import read_bundle

pytestmark = [pytest.mark.integration, needs_pg]

API_ROOT = Path(__file__).resolve().parents[2]


def _child_env(env: Env, shim_dir: Path) -> dict[str, str]:
    cfg = env.cfg
    assert cfg.recipient_file and cfg.signing_key_file
    return {
        **os.environ,
        "PATH": f"{shim_dir}{os.pathsep}{os.environ['PATH']}",
        "MELORIN_DATABASE_URL": cfg.database_url,
        "MELORIN_STORAGE_DIR": str(cfg.storage_dir),
        "MELORIN_BACKUP_DIR": str(cfg.backup_dir),
        "MELORIN_BACKUP_RECIPIENT_FILE": str(cfg.recipient_file),
        "MELORIN_BACKUP_SIGNING_KEY_FILE": str(cfg.signing_key_file),
        "MELORIN_ENCRYPTION_KEY": cfg.encryption_key,
    }


async def _wait_for(path: Path, proc: subprocess.Popen[bytes], log: Path, seconds: float = 90) -> None:
    deadline = time.monotonic() + seconds
    while not path.exists():
        if proc.poll() is not None:
            pytest.fail(
                f"the backup process ended (exit {proc.returncode}) before it reached age:\n{log.read_text(errors='replace')[-1500:]}"
            )
        if time.monotonic() > deadline:
            os.killpg(proc.pid, signal.SIGKILL)
            pytest.fail("the backup process never reached age")
        await asyncio.sleep(0.05)


async def test_a_backup_killed_with_its_plaintext_dump_on_disk_is_swept_by_the_next_run(env: Env, tmp_path: Path) -> None:
    real_age = shutil.which("age")
    assert real_age
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    reached = tmp_path / "age.reached"
    shim = shim_dir / "age"
    shim.write_text(f"#!/bin/sh\ntouch '{reached}'\nsleep 300\nexec '{real_age}' \"$@\"\n", encoding="utf-8")
    shim.chmod(0o755)

    log = tmp_path / "create.log"
    with log.open("wb") as sink:
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, test only
            [sys.executable, "-m", "melorin.backup", "create", "--no-prune"],
            cwd=API_ROOT,
            env=_child_env(env, shim_dir),
            stdin=subprocess.DEVNULL,
            stdout=sink,
            stderr=sink,
            start_new_session=True,  # one process group: the python process, the shim and its sleep all die together, like a container
        )
        await _wait_for(reached, proc, log)
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=15)

    # the scenario is real: the whole database is lying around unencrypted, and no backup exists
    work = list(env.cfg.backup_dir.glob(".work-*"))
    assert len(work) == 1
    assert (work[0] / "melorin.dump").read_bytes()[:5] == b"PGDMP"
    assert catalog.list_backups(env.cfg.backup_dir) == []

    # the kernel released the create lock with the process, so the next run starts at once (a stuck lock would wait 10 minutes)
    result = await asyncio.wait_for(create.create_backup(env.cfg, kind="manual"), timeout=90)

    names = sorted(p.name for p in env.cfg.backup_dir.iterdir() if not p.name.endswith(".lock"))
    assert names == sorted(
        [result.entry.name, *(s.name for s in result.entry.sidecars())]
    )  # the plaintext dump and every temp file are gone
    assert [e.name for e in catalog.list_backups(env.cfg.backup_dir)] == [result.entry.name]
    contents = read_bundle(result.entry.path, env.identity, dest=None, extract_storage=False, verify_key=env.public_key)
    assert contents.manifest.storage_files == len(env.storage_files)
