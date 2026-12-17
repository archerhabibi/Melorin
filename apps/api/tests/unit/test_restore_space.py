"""The disk check of ``restore`` must count what a restore really writes, not just the compressed dump.

Review finding: only ``dump_size + storage + 128 MiB`` was measured. On the reviewed server the restored database took 13 MB against a
286 KB dump, and the safety backup of the current system was not counted at all; a disk that fills up during ``pg_restore`` can stop the
PostgreSQL that the live system shares.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from melorin.backup import catalog, restore
from melorin.backup.errors import BackupError
from melorin.backup.manifest import Manifest

MIB = 1024 * 1024
GIB = 1024 * MIB


def _manifest(**over) -> Manifest:
    base = dict(
        created_at="2026-12-14T00:00:00+00:00",
        kind="manual",
        app_version="t",
        alembic_revision="x",
        pg_server_version="16",
        dump_sha256="0" * 64,
        dump_size=286 * 1024,
        row_counts={"users": 1},
        storage_files=1,
        storage_bytes=10 * MIB,
        storage_digest="d",
        keys_included=False,
        db_bytes=13 * MIB,
    )
    base.update(over)
    return Manifest(**base)


def test_the_scratch_database_is_counted_not_the_dump():
    data, backups = restore.space_needed(_manifest(), staged=False, safety_bytes=0)
    assert backups == 0
    # database + its WAL + margin + the staged dump and uploads
    assert data == 13 * MIB + 13 * MIB + 128 * MIB + 286 * 1024 + 10 * MIB


def test_already_staged_files_are_not_counted_twice():
    full, _ = restore.space_needed(_manifest(), staged=False, safety_bytes=0)
    staged, _ = restore.space_needed(_manifest(), staged=True, safety_bytes=0)
    assert full - staged == 286 * 1024 + 10 * MIB


def test_wal_headroom_is_capped_at_a_gibibyte():
    data, _ = restore.space_needed(_manifest(db_bytes=50 * GIB), staged=True, safety_bytes=0)
    assert data == 50 * GIB + GIB + 128 * MIB


def test_a_bundle_without_db_bytes_falls_back_to_a_multiple_of_the_dump():
    data, _ = restore.space_needed(_manifest(db_bytes=0, dump_size=1 * MIB), staged=True, safety_bytes=0)
    assert data == 10 * MIB + 10 * MIB + 128 * MIB


def test_the_safety_backup_is_a_need_of_the_backup_folder():
    _, backups = restore.space_needed(_manifest(), staged=True, safety_bytes=300 * MIB)
    assert backups == 300 * MIB + 128 * MIB


class _Conn:
    def __init__(self, size: int):
        self.size = size

    async def fetchval(self, sql: str, *args):
        assert "pg_database_size" in sql
        return self.size


def _cfg(tmp_path: Path):
    from melorin.backup.config import BackupConfig

    storage = tmp_path / "var" / "storage"
    storage.mkdir(parents=True)
    (storage / "f").write_bytes(b"x" * 1000)
    return BackupConfig(database_url="postgresql://u:p@h:5432/melorin", storage_dir=storage, backup_dir=tmp_path / "var" / "backups")


async def test_refused_with_the_numbers_when_the_disk_is_too_small(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "free_bytes", lambda path: 100 * MIB)
    with pytest.raises(BackupError) as err:
        await restore._check_space(_cfg(tmp_path), _Conn(13 * MIB), _manifest(), staged=False, safety=True)
    assert err.value.code == "disk_full" and "needs about" in str(err.value) and "has 100 MiB" in str(err.value)


async def test_a_big_enough_disk_passes(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "free_bytes", lambda path: 10 * GIB)
    await restore._check_space(_cfg(tmp_path), _Conn(13 * MIB), _manifest(), staged=False, safety=True)


async def test_the_safety_backup_counts_the_live_database_and_uploads(tmp_path, monkeypatch):
    """Both folders on one disk: the scratch copy and the safety backup draw on the same free space, so the needs add up."""
    needs: list[tuple[Path, int]] = []
    monkeypatch.setattr(catalog, "free_bytes", lambda path: needs.append((path, 0)) or 10**15)
    monkeypatch.setattr(catalog, "same_filesystem", lambda a, b: True)
    cfg = _cfg(tmp_path)
    await restore._check_space(cfg, _Conn(200 * MIB), _manifest(), staged=True, safety=True)
    assert len(needs) == 1  # one disk, one comparison
    monkeypatch.setattr(catalog, "free_bytes", lambda path: 300 * MIB)  # the scratch copy alone fits; with the safety backup it does not
    with pytest.raises(BackupError):
        await restore._check_space(cfg, _Conn(200 * MIB), _manifest(), staged=True, safety=True)
    await restore._check_space(cfg, _Conn(200 * MIB), _manifest(), staged=True, safety=False)  # --no-safety-backup: nothing to reserve


async def test_two_disks_are_checked_separately(tmp_path, monkeypatch):
    seen: list[Path] = []
    monkeypatch.setattr(catalog, "same_filesystem", lambda a, b: False)
    monkeypatch.setattr(catalog, "free_bytes", lambda path: seen.append(path) or 10 * GIB)
    cfg = _cfg(tmp_path)
    await restore._check_space(cfg, _Conn(MIB), _manifest(), staged=True, safety=True)
    assert seen == [cfg.storage_dir.parent, cfg.backup_dir]


def test_a_manifest_round_trips_db_bytes_and_old_bundles_read_as_zero():
    m = _manifest()
    assert Manifest.from_json(m.to_json()).db_bytes == 13 * MIB
    import json

    legacy = json.loads(m.to_json())
    del legacy["db_bytes"]
    assert Manifest.from_json(json.dumps(legacy).encode()).db_bytes == 0
