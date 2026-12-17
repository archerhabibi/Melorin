"""A signed bundle is still input: members that are not plain files, or that name a place outside the work directory, never reach the disk.

``test_backup_manifest_bundle`` judges ``safe_relative`` on names alone and builds tars of regular members only. These drive the real reader
(``bundle._consume``) with every other kind of tar member, written into a real work directory, and look at what ended up on disk.
"""

from __future__ import annotations

import hashlib
import io
import os
import stat
import tarfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from melorin.backup import signing
from melorin.backup.bundle import _consume
from melorin.backup.errors import BackupError
from melorin.backup.manifest import Manifest, storage_digest

KEY = Ed25519PrivateKey.generate()
VERIFY = signing.public_bytes(KEY)
DUMP = b"dump"


def _manifest(storage: list[tuple[str, bytes]]) -> Manifest:
    entries = [(name, len(data), hashlib.sha256(data).hexdigest()) for name, data in storage]
    return Manifest(
        created_at="2026-12-02T02:00:00+00:00",
        kind="scheduled",
        app_version="0.1.0",
        alembic_revision="0001",
        pg_server_version="16.4",
        dump_sha256=hashlib.sha256(DUMP).hexdigest(),
        dump_size=len(DUMP),
        row_counts={"users": 1},
        storage_files=len(entries),
        storage_bytes=sum(size for _, size, _ in entries),
        storage_digest=storage_digest(entries),
        keys_included=False,
        keys_sha256="",
        key_fingerprints=["abc"],
    )


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


def _stream(manifest: Manifest, extra: list[tuple[tarfile.TarInfo, bytes | None]]) -> io.BytesIO:
    """The honest manifest, its signature and the dump, then whatever ``extra`` adds: the shape ``_consume`` reads from age's stdout."""
    raw = manifest.to_json()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        _add(tar, "manifest.json", raw)
        _add(tar, "manifest.sig", signing.sign_manifest(KEY, raw))
        _add(tar, "db/melorin.dump", DUMP)
        for info, data in extra:
            tar.addfile(info, io.BytesIO(data) if data is not None else None)
    buf.seek(0)
    return buf


def _regular(name: str, size: int = 1, mode: int = 0o644) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.size = size
    info.mode = mode
    return info


_NOT_A_FILE = {
    "symlink": (tarfile.SYMTYPE, "/etc/passwd"),
    "hardlink": (tarfile.LNKTYPE, "db/melorin.dump"),
    "directory": (tarfile.DIRTYPE, ""),
    "fifo": (tarfile.FIFOTYPE, ""),
    "char-device": (tarfile.CHRTYPE, ""),
    "block-device": (tarfile.BLKTYPE, ""),
}


@pytest.mark.parametrize("kind", list(_NOT_A_FILE))
def test_a_member_that_is_not_a_plain_file_is_refused(kind: str, tmp_path: Path) -> None:
    type_, linkname = _NOT_A_FILE[kind]
    info = tarfile.TarInfo("storage/thing")
    info.type = type_
    info.linkname = linkname
    with pytest.raises(BackupError) as exc:
        _consume(_stream(_manifest([]), [(info, None)]), tmp_path / "work", True, (VERIFY,))
    assert exc.value.code == "unsafe_bundle"
    assert not (tmp_path / "work" / "storage" / "thing").exists()


def test_a_symlink_cannot_redirect_a_later_file_out_of_the_work_directory(tmp_path: Path) -> None:
    """The classic: a link to a directory outside, then a regular file written 'through' it."""
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tarfile.TarInfo("storage/evil")
    link.type = tarfile.SYMTYPE
    link.linkname = str(outside)
    through = _regular("storage/evil/pwned", size=4)
    with pytest.raises(BackupError) as exc:
        _consume(_stream(_manifest([("evil/pwned", b"pwnd")]), [(link, None), (through, b"pwnd")]), tmp_path / "work", True, (VERIFY,))
    assert exc.value.code == "unsafe_bundle"
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("name", ["../escape", "a/../../escape", "/escape", "./escape", "a//escape", "a\\escape"])
def test_an_uploaded_file_name_that_leaves_the_work_directory_is_refused_before_anything_is_written(name: str, tmp_path: Path) -> None:
    work = tmp_path / "work"
    with pytest.raises(BackupError) as exc:
        _consume(_stream(_manifest([]), [(_regular("storage/" + name), b"x")]), work, True, (VERIFY,))
    assert exc.value.code == "unsafe_bundle"
    assert not (tmp_path / "escape").exists()
    assert not (work / "storage").exists()


@pytest.mark.parametrize("name", ["evil.txt", "/etc/cron.d/evil", "db/other.dump", "keys/other.json", "storagex/a"])
def test_a_member_outside_the_bundle_layout_is_refused(name: str, tmp_path: Path) -> None:
    with pytest.raises(BackupError) as exc:
        _consume(_stream(_manifest([]), [(_regular(name), b"x")]), tmp_path / "work", True, (VERIFY,))
    assert exc.value.code == "unsafe_bundle"


def test_a_second_database_dump_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BackupError) as exc:
        _consume(_stream(_manifest([]), [(_regular("db/melorin.dump", size=len(DUMP)), DUMP)]), tmp_path / "work", True, (VERIFY,))
    assert exc.value.code == "unsafe_bundle"


@pytest.fixture
def open_umask():
    """Without it the machine's own umask (0077 on a hardened server) would hide a missing chmod."""
    old = os.umask(0o000)
    yield
    os.umask(old)


@pytest.mark.usefixtures("open_umask")
def test_extracted_uploads_never_keep_the_mode_the_bundle_gave_them(tmp_path: Path) -> None:
    """A setuid, group- or world-writable bit in the tar header must not survive onto the restored uploads."""
    data = b"payload"
    info = _regular("storage/aa/file", size=len(data), mode=0o4777)
    out = _consume(_stream(_manifest([("aa/file", data)]), [(info, data)]), tmp_path / "work", True, (VERIFY,))
    assert out.storage_dir is not None
    path = out.storage_dir / "aa" / "file"
    assert path.read_bytes() == data
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
