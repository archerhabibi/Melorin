"""A full disk is a full disk: it must not be reported as a damaged backup, nor as a traceback."""

from __future__ import annotations

import errno
import shutil

import pytest

from melorin.backup import bundle, create
from melorin.backup.errors import BackupError


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EDQUOT])
def test_a_full_disk_while_unpacking_is_not_reported_as_a_damaged_backup(tmp_path, monkeypatch, number):
    """Review finding: every OSError while unpacking became "bundle is damaged or truncated", which sends the operator off to doubt a
    perfectly good backup when the real problem is the disk."""
    monkeypatch.setattr(
        bundle, "require_tool", lambda _name: shutil.which("cat") or "/bin/cat"
    )  # a process that exits at once; age is not needed

    def full(*_args, **_kwargs):
        raise OSError(number, "No space left on device")

    monkeypatch.setattr(bundle, "_consume", full)
    identity = tmp_path / "identity.txt"
    identity.write_text("AGE-SECRET-KEY-1TEST\n")

    with pytest.raises(BackupError) as exc:
        bundle.read_bundle(tmp_path / "melorin-x.mbk.age", identity, tmp_path / "dest")

    assert exc.value.code == "disk_full"


def test_a_full_disk_while_copying_the_uploads_is_a_disk_full_refusal(tmp_path, monkeypatch):
    src = tmp_path / "storage"
    (src / "aa").mkdir(parents=True)
    (src / "aa" / "one").write_bytes(b"1")

    def cross_device(*_args, **_kwargs):
        raise OSError(errno.EXDEV, "Invalid cross-device link")  # the backup folder is another mount: links are not possible

    def full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(create.os, "link", cross_device)
    monkeypatch.setattr(create.shutil, "copy2", full)

    with pytest.raises(BackupError) as exc:
        create._snapshot_storage(src, tmp_path / "work", [])

    assert exc.value.code == "disk_full"


def test_other_errors_while_copying_the_uploads_are_not_disguised(tmp_path, monkeypatch):
    src = tmp_path / "storage"
    src.mkdir()
    (src / "one").write_bytes(b"1")

    def denied(*_args, **_kwargs):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(create.os, "link", denied)
    monkeypatch.setattr(create.shutil, "copy2", denied)

    with pytest.raises(PermissionError):
        create._snapshot_storage(src, tmp_path / "work", [])
