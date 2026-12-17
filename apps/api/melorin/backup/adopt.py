"""Bring a bundle that arrived without its sidecars into the catalog (a file copied from off-site storage onto a NEW server).

The bundle is fully decrypted and verified first; the sidecars are then rebuilt from its own manifest, so a bundle that cannot be
decrypted or does not match its manifest is never adopted.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import errno
import shutil
from pathlib import Path

from melorin.backup import catalog, lock
from melorin.backup.bundle import read_bundle
from melorin.backup.config import BackupConfig
from melorin.backup.create import _unique_name
from melorin.backup.errors import BackupError
from melorin.backup.manifest import public_meta


async def adopt_locked(cfg: BackupConfig, source: Path, identity: Path) -> catalog.BackupEntry:
    """``adopt_bundle`` under the ``create`` lock: its ``.part`` file must not be swept as the leftover of a dead run."""
    async with lock.hold(cfg.backup_dir, "create"):
        return await asyncio.to_thread(adopt_bundle, cfg, source, identity)


def adopt_bundle(cfg: BackupConfig, source: Path, identity: Path) -> catalog.BackupEntry:
    if not source.is_file():
        raise BackupError(f"bundle file not found: {source}", code="backup_not_found")
    contents = read_bundle(
        source, identity, dest=None, extract_storage=False, verify_key=cfg.verify_key_bytes()
    )  # raises on damage, wrong key, forgery
    manifest = contents.manifest
    sha = catalog.sha256_file(source)
    for entry in catalog.list_backups(cfg.backup_dir):
        if entry.meta.get("bundle_sha256") == sha and entry.bundle_present:
            return entry  # already in the catalog: importing twice is a no-op
    cfg.backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{dt.datetime.fromisoformat(manifest.created_at):%Y%m%dT%H%M%SZ}"
    name = _unique_name(cfg.backup_dir, stamp)
    part = cfg.backup_dir / (name + ".part")
    final = cfg.backup_dir / name
    sum_path = cfg.backup_dir / (name + catalog.SUM_SUFFIX)
    meta_path = cfg.backup_dir / (name + catalog.META_SUFFIX)
    meta = public_meta(manifest, file_name=name, bundle_sha256=sha, bundle_size=source.stat().st_size)
    published = False
    try:
        shutil.copyfile(source, part)
        part.chmod(0o600)
        part.replace(final)
        sum_path.write_text(f"{sha}  {name}\n", encoding="utf-8")
        catalog.write_json_atomic(meta_path, meta)  # LAST, as in ``create``: its existence makes the backup visible
        published = True
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise BackupError(
                "the disk is full while the bundle was being imported; free some space and run it again", code="disk_full"
            ) from exc
        raise
    finally:
        if not published:  # without its sidecar it is invisible to the catalog and to retention, yet holds the space
            for leftover in (part, final, sum_path, meta_path.with_name(meta_path.name + ".part")):
                leftover.unlink(missing_ok=True)
    return catalog.BackupEntry(name=name, path=final, meta=meta, bundle_present=True)
