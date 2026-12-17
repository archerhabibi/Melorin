"""The backup folder as a catalog: list from the unencrypted sidecars, checksum, pin, and retention.

A backup exists for the catalog only when its ``.meta.json`` exists: ``create`` writes that file LAST, so a crash mid-backup leaves
no half entry (stray ``.part`` files and ``.work-*`` directories are swept by ``sweep_leftovers``).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError
from melorin.backup.manifest import FORMAT

BUNDLE_SUFFIX = ".mbk.age"
META_SUFFIX = ".meta.json"
SUM_SUFFIX = ".sha256"
_USER_KINDS = ("scheduled", "manual")
_SAFETY_KINDS = ("pre-restore", "pre-update")
_CREATE_WORK_RE = re.compile(r"\.work-\d{8}T\d{6}Z-")
_LEFTOVER_AGE = dt.timedelta(hours=24)


def _utc(value: dt.datetime) -> dt.datetime:
    """A sidecar written by hand or by another tool may carry no offset; ``create`` always writes UTC, so that is what it means. Mixing
    naive and aware values made the sort of the whole listing raise TypeError and hid every backup."""
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.timezone.utc)


@dataclass(frozen=True)
class BackupEntry:
    name: str  # bundle file name
    path: Path
    meta: dict[str, Any]
    bundle_present: bool

    @property
    def created_at(self) -> dt.datetime:
        return _utc(dt.datetime.fromisoformat(str(self.meta["created_at"])))

    @property
    def kind(self) -> str:
        return str(self.meta.get("kind", "manual"))

    @property
    def pinned(self) -> bool:
        return bool(self.meta.get("pinned", False))

    @property
    def size(self) -> int:
        return int(self.meta.get("bundle_size", 0))

    def sidecars(self) -> tuple[Path, Path]:
        return self.path.with_name(self.name + META_SUFFIX), self.path.with_name(self.name + SUM_SUFFIX)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


def list_backups(backup_dir: Path) -> list[BackupEntry]:
    """Newest first. Unreadable or foreign sidecars are skipped, never fatal: one bad file must not hide the other backups."""
    entries: list[BackupEntry] = []
    if not backup_dir.is_dir():
        return entries
    for meta_path in backup_dir.glob("melorin-*" + BUNDLE_SUFFIX + META_SUFFIX):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta, dict) or meta.get("format") != FORMAT:
                continue
            dt.datetime.fromisoformat(str(meta["created_at"]))
        except (OSError, ValueError, KeyError, RecursionError):  # RecursionError: a sidecar of 1000 nested brackets must not hide the rest
            continue
        name = meta_path.name[: -len(META_SUFFIX)]
        bundle = backup_dir / name
        entries.append(BackupEntry(name=name, path=bundle, meta=meta, bundle_present=bundle.is_file()))
    entries.sort(key=lambda e: e.created_at, reverse=True)
    return entries


def resolve(backup_dir: Path, ref: str | None) -> BackupEntry:
    """``None``/``latest`` = newest complete backup; otherwise the name of a bundle in ``backup_dir`` (with or without the suffix). Only the
    last path component is used: a bundle that is not in the folder has to be added with ``import`` first, so that it gets its sidecars."""
    entries = [e for e in list_backups(backup_dir) if e.bundle_present]
    if not entries:
        raise BackupError(f"no backups found in {backup_dir}", code="no_backups")
    if ref in (None, "", "latest"):
        # a pre-restore safety copy is an undo point, not "the newest backup": restoring `latest` twice must not flip back
        return next((e for e in entries if e.kind != "pre-restore"), entries[0])
    wanted = Path(str(ref)).name
    if not wanted.endswith(BUNDLE_SUFFIX):
        wanted += BUNDLE_SUFFIX
    for entry in entries:
        if entry.name == wanted:
            return entry
    raise BackupError(f"backup '{ref}' not found in {backup_dir}", code="backup_not_found")


def verify_checksum(entry: BackupEntry) -> None:
    """Level-1 verification (no age identity needed): the bundle matches both its ``.sha256`` file and its sidecar."""
    if not entry.bundle_present:
        raise BackupError(f"{entry.name}: bundle file is missing", code="bundle_missing")
    actual = sha256_file(entry.path)
    if actual != entry.meta.get("bundle_sha256"):
        raise BackupError(f"{entry.name}: checksum does not match its metadata (file damaged or replaced)", code="checksum_mismatch")
    if entry.path.stat().st_size != entry.size:
        raise BackupError(f"{entry.name}: size does not match its metadata", code="checksum_mismatch")
    _, sum_path = entry.sidecars()
    if sum_path.is_file():
        recorded = sum_path.read_text(encoding="utf-8").split()
        if not recorded or recorded[0] != actual:
            raise BackupError(f"{entry.name}: checksum does not match its .sha256 file", code="checksum_mismatch")


def set_pinned(entry: BackupEntry, pinned: bool) -> None:
    meta_path, _ = entry.sidecars()
    write_json_atomic(meta_path, {**entry.meta, "pinned": pinned})


def delete_backup(entry: BackupEntry) -> None:
    """Remove a backup (bundle first, sidecar last, so a crash never leaves a catalog entry pointing at nothing it can't explain)."""
    meta_path, sum_path = entry.sidecars()
    for p in (entry.path, sum_path, meta_path):
        with contextlib.suppress(FileNotFoundError):
            p.unlink()


def _expired(entries: list[BackupEntry], *, days: int, keep_min: int, now: dt.datetime) -> list[BackupEntry]:
    """Oldest-first expiry among ``entries`` (already newest-first): never touch pinned ones or the newest ``keep_min`` backups.

    Only an entry whose bundle still exists is a backup: a sidecar left without its file must not take one of the ``keep_min`` places
    and so let retention remove the last real copies."""
    cutoff = now - dt.timedelta(days=days)
    protected = {e.name for e in [e for e in entries if e.bundle_present][:keep_min]}
    return [e for e in entries if e.name not in protected and not e.pinned and e.created_at < cutoff]


def plan_prune(cfg: BackupConfig, now: dt.datetime | None = None) -> list[BackupEntry]:
    now = now or dt.datetime.now(dt.timezone.utc)
    entries = list_backups(cfg.backup_dir)
    users = [e for e in entries if e.kind in _USER_KINDS]
    safety = [e for e in entries if e.kind in _SAFETY_KINDS]
    return _expired(users, days=cfg.retention_days, keep_min=cfg.keep_min, now=now) + _expired(
        safety, days=cfg.safety_retention_days, keep_min=cfg.safety_keep_min, now=now
    )


def prune(cfg: BackupConfig, *, dry_run: bool = False, now: dt.datetime | None = None) -> list[BackupEntry]:
    doomed = plan_prune(cfg, now)
    if not dry_run:
        for entry in doomed:
            delete_backup(entry)
    return doomed


def sweep_leftovers(backup_dir: Path, now: float | None = None) -> int:
    """Delete what a killed run left behind. The caller MUST hold the ``create`` lock.

    ``melorin-*.part`` files and ``.work-<stamp>`` directories are only ever written under that lock (by ``create`` and ``import``), so
    whoever holds it knows their owner is dead: they go at once (a work directory holds an unencrypted copy of the whole database).
    A ``.work-drill-*`` directory belongs to a restore drill, which does not take the lock: it goes after a day.
    """
    if not backup_dir.is_dir():
        return 0
    limit = (now if now is not None else time.time()) - _LEFTOVER_AGE.total_seconds()
    removed = 0
    for p in backup_dir.iterdir():
        owned = (p.name.startswith("melorin-") and p.name.endswith(".part")) or _CREATE_WORK_RE.match(p.name) is not None
        aged = p.name.startswith(".work-") or p.name.endswith(".part")
        try:
            if owned or (aged and p.stat().st_mtime < limit):
                shutil.rmtree(p) if p.is_dir() else p.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def _existing(path: Path) -> Path:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe


def free_bytes(path: Path) -> int:
    st = os.statvfs(_existing(path))
    return st.f_bavail * st.f_frsize


def same_filesystem(a: Path, b: Path) -> bool:
    """True when both folders live on one filesystem, i.e. they draw on the same free space."""
    try:
        return os.stat(_existing(a)).st_dev == os.stat(_existing(b)).st_dev
    except OSError:
        return False
