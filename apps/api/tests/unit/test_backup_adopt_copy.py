"""``adopt_bundle``: the imported copy is private from its first byte, must equal the bundle that was verified, and is named in UTC.

``read_bundle`` is replaced (the real one needs age and is covered by ``tests/postgres``); everything after it is the real code.
"""

import os
import shutil
from types import SimpleNamespace

import pytest

from melorin.backup import adopt, catalog
from melorin.backup.errors import BackupError

from tests.unit.test_backup_manifest_bundle import _manifest


def _setup(monkeypatch, tmp_path, created_at="2026-12-17T10:00:00+00:00"):
    source = tmp_path / "from-offsite.age"
    source.write_bytes(b"pretend this is an age-encrypted bundle " * 5000)
    cfg = SimpleNamespace(backup_dir=tmp_path / "backups", verify_key_bytes=lambda: ())
    monkeypatch.setattr(adopt, "read_bundle", lambda *_a, **_k: SimpleNamespace(manifest=_manifest(created_at=created_at)))
    return cfg, source


def test_a_copy_that_differs_from_the_verified_bundle_is_refused_and_leaves_nothing(monkeypatch, tmp_path):  # F-009
    cfg, source = _setup(monkeypatch, tmp_path)
    real = shutil.copyfileobj

    def copy_then_damage(src, dst, *args):
        real(src, dst, *args)
        dst.write(b"\x00")  # the source changed after it was verified, or the disk flipped a bit

    monkeypatch.setattr(shutil, "copyfileobj", copy_then_damage)
    with pytest.raises(BackupError) as exc:
        adopt.adopt_bundle(cfg, source, tmp_path / "identity")
    assert exc.value.code == "bundle_damaged"
    assert list(cfg.backup_dir.iterdir()) == []


def test_the_imported_copy_is_private_before_the_first_byte_is_written(monkeypatch, tmp_path):  # F-009
    cfg, source = _setup(monkeypatch, tmp_path)
    real = shutil.copyfileobj
    seen: list[int] = []

    def spy(src, dst, *args):
        seen.append(os.fstat(dst.fileno()).st_mode & 0o777)
        real(src, dst, *args)

    monkeypatch.setattr(shutil, "copyfileobj", spy)
    old = os.umask(0o022)  # the common umask: a plain copy would be world-readable (0644) until the chmod
    try:
        entry = adopt.adopt_bundle(cfg, source, tmp_path / "identity")
    finally:
        os.umask(old)
    assert seen == [0o600]
    assert (entry.path.stat().st_mode & 0o777) == 0o600
    assert entry.path.read_bytes() == source.read_bytes()


def test_the_file_name_uses_the_utc_time_of_created_at(monkeypatch, tmp_path):  # F-010
    cfg, source = _setup(monkeypatch, tmp_path, created_at="2026-12-17T10:30:00+03:30")
    entry = adopt.adopt_bundle(cfg, source, tmp_path / "identity")
    assert entry.name == "melorin-20261217T070000Z" + catalog.BUNDLE_SUFFIX
    assert entry.meta["created_at"] == "2026-12-17T10:30:00+03:30"  # the sidecar keeps the manifest's own value


def test_a_utc_bundle_is_named_as_before_and_importing_twice_is_a_no_op(monkeypatch, tmp_path):
    cfg, source = _setup(monkeypatch, tmp_path)
    first = adopt.adopt_bundle(cfg, source, tmp_path / "identity")
    assert first.name == "melorin-20261217T100000Z" + catalog.BUNDLE_SUFFIX
    assert adopt.adopt_bundle(cfg, source, tmp_path / "identity").name == first.name
    assert len(catalog.list_backups(cfg.backup_dir)) == 1
