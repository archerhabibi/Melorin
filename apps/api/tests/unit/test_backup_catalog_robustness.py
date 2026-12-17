"""The catalog must survive sidecars that are not exactly what ``create`` writes: one odd file never hides the other backups."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from melorin.backup import catalog
from melorin.backup.config import BackupConfig


def _sidecar(folder: Path, stamp: str, created_at: str, *, kind: str = "manual") -> str:
    name = f"melorin-{stamp}.mbk.age"
    (folder / name).write_bytes(b"x")
    meta = {
        "format": "melorin-backup",
        "created_at": created_at,
        "kind": kind,
        "bundle_sha256": "0" * 64,
        "bundle_size": 1,
        "alembic_revision": "0002_backup_runs_history",
    }
    (folder / (name + catalog.META_SUFFIX)).write_text(json.dumps(meta), encoding="utf-8")
    return name


def test_a_sidecar_without_a_timezone_does_not_hide_the_other_backups(tmp_path):
    """Review finding: sorting a naive and an aware timestamp raised TypeError, so ``list``, ``prune`` and the admin overview all failed."""
    older = _sidecar(tmp_path, "20261201T000000Z", "2026-12-01T00:00:00+00:00")
    newer = _sidecar(tmp_path, "20261202T000000Z", "2026-12-02T00:00:00")  # written by hand / another tool: no offset

    entries = catalog.list_backups(tmp_path)

    assert [e.name for e in entries] == [newer, older]
    assert all(e.created_at.tzinfo is not None for e in entries)
    assert entries[0].created_at == dt.datetime(2026, 12, 2, tzinfo=dt.timezone.utc)  # no offset means UTC, which is what create writes


def test_retention_still_works_with_a_sidecar_without_a_timezone(tmp_path):
    older = _sidecar(tmp_path, "20261201T000000Z", "2026-12-01T00:00:00+00:00")
    _sidecar(tmp_path, "20261202T000000Z", "2026-12-02T00:00:00")
    cfg = BackupConfig(database_url="", storage_dir=tmp_path / "storage", backup_dir=tmp_path, retention_days=1, keep_min=1)

    doomed = catalog.plan_prune(cfg, now=dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc))

    assert [e.name for e in doomed] == [older]  # the newest is kept by keep_min, the older one is past retention


def test_a_sidecar_with_an_unreadable_timestamp_is_skipped_not_fatal(tmp_path):
    good = _sidecar(tmp_path, "20261201T000000Z", "2026-12-01T00:00:00+00:00")
    _sidecar(tmp_path, "20261202T000000Z", "last tuesday")

    assert [e.name for e in catalog.list_backups(tmp_path)] == [good]


def test_a_deeply_nested_sidecar_is_skipped_not_fatal(tmp_path):
    """``json.loads`` raises RecursionError (not ValueError) on a few hundred nested brackets: it escaped and hid every backup."""
    good = _sidecar(tmp_path, "20261201T000000Z", "2026-12-01T00:00:00+00:00")
    (tmp_path / ("melorin-20261202T000000Z.mbk.age" + catalog.META_SUFFIX)).write_bytes(b"[" * 100_000 + b"]" * 100_000)

    assert [e.name for e in catalog.list_backups(tmp_path)] == [good]


def test_a_deeply_nested_policy_file_is_ignored(tmp_path):
    from melorin.backup import config

    (tmp_path / config.POLICY_FILE).write_bytes(b"[" * 100_000 + b"]" * 100_000)

    assert config._read_policy_file(tmp_path) == {}


def test_keep_min_counts_only_backups_whose_file_still_exists(tmp_path):
    """A sidecar whose bundle is gone (deleted by hand, a half-finished copy) is not a copy: counting it let retention remove the
    only real backups while "keeping" entries that can restore nothing."""
    real = _sidecar(tmp_path, "20260101T000000Z", "2026-01-01T00:00:00+00:00")
    (tmp_path / real).write_bytes(b"bundle")
    ghost = _sidecar(tmp_path, "20260201T000000Z", "2026-02-01T00:00:00+00:00")
    (tmp_path / ghost).unlink(missing_ok=True)
    cfg = BackupConfig(database_url="", storage_dir=tmp_path, backup_dir=tmp_path, retention_days=1, keep_min=1)

    doomed = [e.name for e in catalog.plan_prune(cfg, now=dt.datetime(2026, 6, 1, tzinfo=dt.timezone.utc))]

    assert doomed == [ghost]
