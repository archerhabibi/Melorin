"""Retention must never be able to delete the last backups: ``0`` (or less) is refused, not read as "no limit" or "keep nothing".

The panel validates ``keep_min``/``retention_days`` (1..365, 1..3650), but the engine reads its own environment (disaster recovery must not
depend on the application Settings), and there a value of 0 used to go straight into ``catalog.prune`` and empty the folder.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from melorin.backup import catalog
from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError
from melorin.backup.manifest import FORMAT


def _seed(folder: Path, count: int, age_days: int = 100) -> None:
    newest = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=age_days)
    for i in range(count):
        taken = newest - dt.timedelta(days=i)
        name = f"melorin-{taken:%Y%m%dT%H%M%SZ}.mbk.age"
        (folder / name).write_bytes(b"x" * 10)
        meta = {"format": FORMAT, "created_at": taken.isoformat(), "kind": "scheduled", "bundle_size": 10, "bundle_sha256": "0"}
        (folder / (name + catalog.META_SUFFIX)).write_text(json.dumps(meta), encoding="utf-8")


def _present(folder: Path) -> int:
    return len([e for e in catalog.list_backups(folder) if e.bundle_present])


@pytest.mark.parametrize("name", ["BACKUP_KEEP_MIN", "BACKUP_RETENTION_DAYS"])
@pytest.mark.parametrize("value", ["0", "-1", "-30"])
def test_the_environment_cannot_ask_retention_for_less_than_one(name: str, value: str, tmp_path: Path) -> None:
    _seed(tmp_path, 3)
    with pytest.raises(BackupError) as exc:
        BackupConfig.from_env({"MELORIN_BACKUP_DIR": str(tmp_path), "MELORIN_" + name: value})
    assert exc.value.code == "bad_config"
    assert name in str(exc.value)  # the operator must see WHICH variable to fix
    assert _present(tmp_path) == 3


@pytest.mark.parametrize("field", ["keep_min", "retention_days"])
@pytest.mark.parametrize("value", [0, -1])
def test_a_config_built_by_hand_cannot_either(field: str, value: int, tmp_path: Path) -> None:
    with pytest.raises(BackupError) as exc:
        BackupConfig(database_url="", storage_dir=tmp_path / "s", backup_dir=tmp_path, **{field: value})
    assert exc.value.code == "bad_config"


def test_the_smallest_legal_policy_still_prunes_and_still_keeps_the_newest(tmp_path: Path) -> None:
    _seed(tmp_path, 3)
    cfg = BackupConfig(database_url="", storage_dir=tmp_path / "s", backup_dir=tmp_path, retention_days=1, keep_min=1)
    assert len(catalog.prune(cfg)) == 2
    assert _present(tmp_path) == 1


def test_a_stalled_scheduler_never_empties_the_folder(tmp_path: Path) -> None:
    """Every backup is older than the retention, yet the newest ``keep_min`` survive: that is what ``keep_min`` is for."""
    _seed(tmp_path, 9, age_days=400)
    cfg = BackupConfig.from_env(
        {"MELORIN_BACKUP_DIR": str(tmp_path), "MELORIN_BACKUP_RETENTION_DAYS": "30", "MELORIN_BACKUP_KEEP_MIN": "7"}
    )
    catalog.prune(cfg)
    assert _present(tmp_path) == 7
