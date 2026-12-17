"""When ``age`` cannot encrypt, the operator must see AGE's reason, not a BrokenPipeError out of the tar writer (found on a real stack:
the recipients file was 0600 root, the backup user could not read it, and the traceback said "Broken pipe")."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from melorin.backup import create
from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError


def _fake_age(tmp_path: Path, message: str, code: int = 1) -> Path:
    script = tmp_path / "age"
    script.write_text(f"#!/bin/sh\necho '{message}' >&2\nexit {code}\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def test_broken_pipe_reports_what_age_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        create, "require_tool", lambda name: str(_fake_age(tmp_path, "age: error: open recipients.txt: permission denied", 1))
    )
    dump = tmp_path / "dump"
    dump.write_bytes(os.urandom(2_000_000))  # big enough that the pipe is certainly written to after age is gone
    sha = create.hashlib.sha256(dump.read_bytes()).hexdigest()
    with pytest.raises(BackupError) as exc:
        create._write_bundle(tmp_path / "out.part", tmp_path / "recipients.txt", b"{}", b"{}", dump, sha, tmp_path, [], None, 0.0)
    assert exc.value.code == "encrypt_failed"
    assert "permission denied" in str(exc.value)
    assert "Broken pipe" not in str(exc.value)


def test_unreadable_recipient_file_is_named_before_any_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    recipients = tmp_path / "recipients.txt"
    recipients.write_text("age1examplepublickey\n")
    cfg = BackupConfig(database_url="postgresql://u:p@h/db", storage_dir=tmp_path, backup_dir=tmp_path, recipient_file=recipients)
    assert cfg.require_recipients() == recipients
    monkeypatch.setattr(os, "access", lambda *_a, **_k: False)
    with pytest.raises(BackupError) as exc:
        cfg.require_recipients()
    assert exc.value.code == "no_recipients"
    assert "cannot read" in str(exc.value)
