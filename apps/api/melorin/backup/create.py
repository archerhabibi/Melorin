"""Create one complete backup bundle.

Consistency: the database is dumped with ``pg_dump --snapshot`` of a REPEATABLE READ transaction that stays open while the dump runs, and
the per-table row counts in the manifest are read from that very snapshot, so ``restore`` can later prove it got back exactly what was
saved. Uploaded files are hard-linked (copied across filesystems) into a work directory first, so a file deleted during the backup is
still captured and the tar stage can detect a file that changed under it.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import errno
import hashlib
import json
import os
import secrets
import shutil
import stat
import subprocess  # noqa: S404 - fixed argv lists only, never a shell
import tarfile
import tempfile
import typing
from dataclasses import dataclass, field
from pathlib import Path

import asyncpg

from melorin._version import __version__
from melorin.backup import catalog, lock, signing
from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError
from melorin.backup.manifest import (
    DUMP_NAME,
    KEYS_NAME,
    KINDS,
    MANIFEST_NAME,
    STORAGE_PREFIX,
    Manifest,
    key_fingerprint,
    public_meta,
    storage_digest,
)
from melorin.backup.bundle import safe_relative
from melorin.backup.pg import DbTarget, parse_database_url, pg_client, pg_environment, require_tool

_FREE_MARGIN = 64 * 1024 * 1024


@dataclass
class CreateResult:
    entry: catalog.BackupEntry
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DbFacts:
    server_version: str
    server_major: int
    alembic_revision: str
    row_counts: dict[str, int]
    size_bytes: int


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


async def read_facts(conn: asyncpg.Connection) -> DbFacts:
    version = str(await conn.fetchval("show server_version"))
    major = int(await conn.fetchval("show server_version_num")) // 10000
    try:
        revision = await conn.fetchval("select version_num from alembic_version limit 1")
    except asyncpg.UndefinedTableError as exc:
        raise BackupError("this database has no alembic_version table: it is not a Melorin database", code="not_melorin_db") from exc
    if not revision:
        raise BackupError("alembic_version is empty: the database schema was never migrated", code="not_melorin_db")
    tables = [r["tablename"] for r in await conn.fetch("select tablename from pg_catalog.pg_tables where schemaname = 'public' order by 1")]
    counts: dict[str, int] = {}
    for table in tables:
        counts[table] = int(await conn.fetchval(f"select count(*) from public.{_quote_ident(table)}"))  # noqa: S608 - identifier quoted
    size = int(await conn.fetchval("select pg_database_size(current_database())"))
    return DbFacts(version, major, str(revision), counts, size)


def _snapshot_storage(src: Path, dst: Path, warnings: list[str]) -> list[tuple[str, int, str]]:
    """Hard-link (or copy) every regular file under ``src`` into ``dst`` and hash it there: a frozen view of the upload tree."""
    entries: list[tuple[str, int, str]] = []
    if not src.is_dir():
        return entries
    for root, _dirs, files in os.walk(src, followlinks=False):
        for fname in sorted(files):
            path = Path(root) / fname
            try:
                if not stat.S_ISREG(path.lstat().st_mode):
                    continue
                rel = safe_relative(path.relative_to(src).as_posix())
            except FileNotFoundError:
                continue  # deleted while walking: it is simply not part of this backup
            except BackupError:
                warnings.append(f"skipped a file with an unsafe name: {path.name!r}")
                continue
            target = dst / rel
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(path, target)
                except OSError:  # other filesystem, or links not permitted: fall back to a real copy
                    shutil.copy2(path, target)
                entries.append((rel, target.stat().st_size, catalog.sha256_file(target)))
            except FileNotFoundError:
                target.unlink(missing_ok=True)
            except OSError as exc:
                if exc.errno in (errno.ENOSPC, errno.EDQUOT):  # a traceback is no answer to "why did the backup stop"
                    raise BackupError(
                        "the disk is full while the uploaded files were being copied; free some space and run the backup again",
                        code="disk_full",
                    ) from exc
                raise
    return entries


class _HashingReader:
    def __init__(self, fh) -> None:  # noqa: ANN001
        self._fh = fh
        self.sha = hashlib.sha256()

    def read(self, n: int = -1) -> bytes:
        data = self._fh.read(n)
        self.sha.update(data)
        return data


def _tar_bytes(tar: tarfile.TarFile, name: str, data: bytes, mtime: float) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.mtime = len(data), 0o600, mtime
    tar.addfile(info, _bytes_reader(data))


def _bytes_reader(data: bytes):  # noqa: ANN202
    import io

    return io.BytesIO(data)


def _tar_file(tar: tarfile.TarFile, name: str, path: Path, expected_sha: str, mtime: float) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.mtime = path.stat().st_size, 0o600, mtime
    with path.open("rb") as fh:
        reader = _HashingReader(fh)
        tar.addfile(info, reader)
    if reader.sha.hexdigest() != expected_sha:
        raise BackupError(f"{name} changed while the backup was being written; run the backup again", code="source_changed")


def _age_stderr(err: typing.IO[bytes]) -> str:
    err.seek(0)
    return err.read().decode(errors="replace")[-1500:].strip() or "(no message)"


def _failure_code(tool_output: str, default: str) -> str:
    """A tool that dies on a full disk says so in its own words (age: Go's fixed text, pg_dump: strerror). Report it like every other full-disk
    path of the engine, not as a key or dump problem: another process can fill the disk right after the free-space check has passed."""
    return "disk_full" if "no space left on device" in tool_output.lower() else default


def _write_bundle(
    part: Path,
    recipients: Path,
    manifest_bytes: bytes,
    signature: bytes,
    dump: Path,
    dump_sha: str,
    storage_root: Path,
    entries: list[tuple[str, int, str]],
    keys_bytes: bytes | None,
    mtime: float,
) -> None:
    age = require_tool("age")
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(  # noqa: S603
            [age, "--encrypt", "--recipients-file", str(recipients), "--output", str(part)], stdin=subprocess.PIPE, stderr=err
        )
        try:
            with tarfile.open(fileobj=proc.stdin, mode="w|", format=tarfile.PAX_FORMAT) as tar:
                _tar_bytes(tar, MANIFEST_NAME, manifest_bytes, mtime)
                _tar_bytes(tar, signing.SIG_NAME, signature, mtime)  # second: a reader judges it before anything else
                _tar_file(tar, DUMP_NAME, dump, dump_sha, mtime)
                for rel, _size, sha in sorted(entries):
                    _tar_file(tar, STORAGE_PREFIX + rel, storage_root / rel, sha, mtime)
                if keys_bytes is not None:
                    _tar_bytes(tar, KEYS_NAME, keys_bytes, mtime)
        except BrokenPipeError:
            # age ended before we were done writing: its own stderr says why (unreadable recipients file, bad key...), not the broken pipe
            try:
                code = proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                code = proc.wait()
            said = _age_stderr(err)
            raise BackupError(
                f"age stopped before the bundle was complete (exit {code}): {said}", code=_failure_code(said, "encrypt_failed")
            ) from None
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        finally:
            if proc.stdin and not proc.stdin.closed:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
        if proc.wait() != 0:
            said = _age_stderr(err)
            raise BackupError(f"age failed to encrypt the bundle: {said}", code=_failure_code(said, "encrypt_failed"))


async def _dump(target: DbTarget, snapshot: str, server_major: int, out: Path) -> None:
    pg_dump = pg_client("pg_dump", server_major)
    with pg_environment(target) as env:
        proc = await asyncio.create_subprocess_exec(
            pg_dump, "--format=custom", "--no-owner", f"--snapshot={snapshot}", f"--file={out}", env=env, stderr=asyncio.subprocess.PIPE
        )
        _, stderr = await proc.communicate()
    if proc.returncode != 0:
        said = stderr.decode(errors="replace")[-1500:]
        raise BackupError(f"pg_dump failed (exit {proc.returncode}): {said}", code=_failure_code(said, "dump_failed"))


def _keys_payload(cfg: BackupConfig) -> tuple[bytes | None, list[str]]:
    """The secrets without which the restored data is unusable: the Fernet keys (encrypted columns) and the application signing secret
    (reseller domain-proof tokens are derived from it)."""
    keys = [k for k in (cfg.encryption_key, *cfg.encryption_key_previous) if k]
    prints = [key_fingerprint(k) for k in keys]
    if not keys or not cfg.include_keys:
        return None, prints
    body = {"format_version": 1, "current": keys[0], "previous": keys[1:], "fingerprints": prints}
    if cfg.jwt_secret:
        body["jwt_secret"] = cfg.jwt_secret
    return (json.dumps(body, sort_keys=True, indent=2) + "\n").encode(), prints


def _unique_name(backup_dir: Path, stamp: str) -> str:
    base = f"melorin-{stamp}"
    name, n = base + catalog.BUNDLE_SUFFIX, 1
    while (backup_dir / name).exists() or (backup_dir / (name + catalog.META_SUFFIX)).exists():
        n += 1
        name = f"{base}-{n}{catalog.BUNDLE_SUFFIX}"
    return name


async def create_backup(
    cfg: BackupConfig, *, kind: str = "manual", note: str | None = None, now: dt.datetime | None = None
) -> CreateResult:
    """One bundle at a time per backup folder (a second caller waits for the first to finish)."""
    async with lock.hold(cfg.backup_dir, "create"):
        return await _create_backup(cfg, kind=kind, note=note, now=now)


async def _create_backup(cfg: BackupConfig, *, kind: str, note: str | None, now: dt.datetime | None) -> CreateResult:
    if kind not in KINDS:
        raise BackupError(f"unknown backup kind {kind!r}", code="bad_kind")
    recipients = cfg.require_recipients()
    signing_key = signing.load_signing_key(cfg.signing_key_file)  # before anything is dumped: a missing key fails the backup at once
    require_tool("age")
    target = parse_database_url(cfg.database_url)
    cfg.backup_dir.mkdir(parents=True, exist_ok=True)
    catalog.sweep_leftovers(cfg.backup_dir)
    created = (now or dt.datetime.now(dt.timezone.utc)).replace(microsecond=0)
    work = cfg.backup_dir / f".work-{created:%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"
    work.mkdir(mode=0o700)
    warnings: list[str] = []
    made: list[Path] = []  # files this run created in the backup folder; all of them go again unless the sidecar made the backup visible
    published = False
    try:
        try:
            conn = await asyncpg.connect(**target.connect_kwargs(), timeout=15)
        except (OSError, asyncpg.PostgresError) as exc:
            raise BackupError(f"cannot connect to the database: {exc}", code="db_unreachable") from exc
        try:
            tx = conn.transaction(isolation="repeatable_read", readonly=True)
            await tx.start()
            snapshot = str(await conn.fetchval("select pg_export_snapshot()"))
            facts = await read_facts(conn)
            storage_entries = await asyncio.to_thread(_snapshot_storage, cfg.storage_dir, work / "storage", warnings)
            storage_bytes = sum(s for _, s, _ in storage_entries)
            if catalog.free_bytes(cfg.backup_dir) < facts.size_bytes + storage_bytes + _FREE_MARGIN:
                raise BackupError("not enough free disk space in the backup folder for this backup", code="disk_full")
            dump = work / "melorin.dump"
            await _dump(target, snapshot, facts.server_major, dump)
            await tx.rollback()  # read-only: nothing to commit; the snapshot is no longer needed
        finally:
            await conn.close()
        dump_sha = await asyncio.to_thread(catalog.sha256_file, dump)
        keys_bytes, prints = _keys_payload(cfg)
        if cfg.include_keys and keys_bytes is None:
            warnings.append("no encryption key is configured, so none could be stored in the bundle")
        manifest = Manifest(
            created_at=created.isoformat(),
            kind=kind,
            app_version=__version__,
            alembic_revision=facts.alembic_revision,
            pg_server_version=facts.server_version,
            dump_sha256=dump_sha,
            dump_size=dump.stat().st_size,
            row_counts=facts.row_counts,
            storage_files=len(storage_entries),
            storage_bytes=storage_bytes,
            storage_digest=storage_digest(storage_entries),
            db_bytes=facts.size_bytes,
            keys_sha256=hashlib.sha256(keys_bytes).hexdigest() if keys_bytes is not None else "",
            keys_included=keys_bytes is not None,
            key_fingerprints=prints,
            host=cfg.host(),
            note=note,
        )
        name = _unique_name(cfg.backup_dir, f"{created:%Y%m%dT%H%M%SZ}")
        part = cfg.backup_dir / (name + ".part")
        final = cfg.backup_dir / name
        sum_path = final.with_name(name + catalog.SUM_SUFFIX)
        made += [
            part,
            final,
            sum_path,
            final.with_name(name + catalog.META_SUFFIX + ".part"),
        ]  # the last one: ``write_json_atomic``'s temp file
        manifest_bytes = manifest.to_json()
        await asyncio.to_thread(
            _write_bundle,
            part,
            recipients,
            manifest_bytes,
            signing.sign_manifest(signing_key, manifest_bytes),
            dump,
            dump_sha,
            work / "storage",
            storage_entries,
            keys_bytes,
            created.timestamp(),
        )
        part.chmod(0o600)
        part.replace(final)
        bundle_sha = await asyncio.to_thread(catalog.sha256_file, final)
        sum_path.write_text(f"{bundle_sha}  {name}\n", encoding="utf-8")
        meta = public_meta(manifest, file_name=name, bundle_sha256=bundle_sha, bundle_size=final.stat().st_size)
        catalog.write_json_atomic(final.with_name(name + catalog.META_SUFFIX), meta)  # LAST: its existence makes the backup visible
        published = True
        entry = catalog.BackupEntry(name=name, path=final, meta=meta, bundle_present=True)
        return CreateResult(entry=entry, warnings=warnings)
    finally:
        if not published:
            # A half bundle (age had already started its output when the run failed) or a complete bundle without its sidecar is invisible
            # to the catalog and to retention, yet holds the space: the retry would count it as used and fail on a nearly full disk.
            for leftover in made:
                leftover.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)


def offsite_copy(entry: catalog.BackupEntry, uri: str) -> None:
    """Copy bundle + sidecars with rclone. Raises BackupError (code ``offsite_failed``); the local backup is already complete."""
    rclone = require_tool("rclone")
    meta_path, sum_path = entry.sidecars()
    for path in (entry.path, sum_path, meta_path):  # bundle first: a half-uploaded set never shows a sidecar without its bundle
        proc = subprocess.run([rclone, "copy", str(path), uri], capture_output=True, check=False)  # noqa: S603
        if proc.returncode != 0:
            raise BackupError(
                f"rclone copy of {path.name} failed (exit {proc.returncode}): {proc.stderr.decode(errors='replace')[-800:]}",
                code="offsite_failed",
            )
