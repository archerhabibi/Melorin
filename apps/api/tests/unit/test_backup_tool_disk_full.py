"""When age or pg_dump die because the disk is full, the failure is reported as ``disk_full`` (like every other full-disk path of the engine).

Seen live on a 190 MB tmpfs filled by another process right after the free-space check had passed: the run failed cleanly and removed all
its own files, but the code was ``encrypt_failed``, which sends the operator looking at keys and recipients instead of at the disk.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import stat
from pathlib import Path

import pytest

from melorin.backup import create
from melorin.backup.errors import BackupError
from melorin.backup.pg import DbTarget


def _fake_tool(tmp_path: Path, name: str, message: str) -> Path:
    script = tmp_path / name
    script.write_text(f"#!/bin/sh\necho '{message}' >&2\nexit 1\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def _bundle(tmp_path: Path, size: int) -> BackupError:
    dump = tmp_path / "dump"
    dump.write_bytes(os.urandom(size))
    sha = hashlib.sha256(dump.read_bytes()).hexdigest()
    with pytest.raises(BackupError) as exc:
        create._write_bundle(tmp_path / "out.part", tmp_path / "recipients.txt", b"{}", b"{}", dump, sha, tmp_path, [], None, 0.0)
    return exc.value


_AGE_FULL = "age: error: failed to write header: write /backups/melorin-x.mbk.age.part: no space left on device"


@pytest.mark.parametrize("size", [2_000_000, 100], ids=["age gone while the tar is still writing", "age fails after the tar is done"])
def test_age_on_a_full_disk_is_disk_full(size: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(create, "require_tool", lambda name: str(_fake_tool(tmp_path, "age", _AGE_FULL)))
    error = _bundle(tmp_path, size)
    assert error.code == "disk_full"
    assert "no space left on device" in str(error)  # age's own words stay in the message


def test_any_other_age_failure_is_still_an_encryption_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        create, "require_tool", lambda name: str(_fake_tool(tmp_path, "age", "age: error: no identity matched any of the recipients"))
    )
    assert _bundle(tmp_path, 100).code == "encrypt_failed"


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("pg_dump: error: could not write to output file: No space left on device", "disk_full"),
        ("pg_dump: error: connection to server failed: Connection refused", "dump_failed"),
    ],
)
def test_pg_dump_failures_are_classified(message: str, code: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(create, "pg_client", lambda name, major=None: str(_fake_tool(tmp_path, name, message)))
    target = DbTarget("127.0.0.1", 5432, "u", "p", "db")
    with pytest.raises(BackupError) as exc:
        asyncio.run(create._dump(target, "00000003-00000002-1", 16, tmp_path / "out.dump"))
    assert exc.value.code == code
