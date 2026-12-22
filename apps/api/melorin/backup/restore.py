"""Restore a bundle onto this installation, safely (design D4/D5).

Nothing live is touched until the new data has been proven good:

1. checksum, decrypt, verify every component (``bundle.read_bundle``) and refuse an incompatible backup (schema, keys, disk);
2. a ``pre-restore`` safety backup of what is running now (unless disabled);
3. ``pg_restore`` into a NEW scratch database, then compare every table's row count with the manifest, then run ``alembic upgrade head``
   on it when the backup is older than the code, still without touching the live database;
4. only then swap: live database -> ``<db>_pre_restore_<ts>``, scratch database -> live name; uploads directory the same way; Redis is
   flushed (queues and locks describe a future the restored database never had; PostgreSQL is the source of truth).

The old database and uploads stay in place until ``commit``; ``rollback`` swaps them back. The caller (``melorin.sh``) stops the writers
before ``apply`` and starts them after; this module never touches Docker. Exit protocol of the CLI is documented in ``cli.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import asyncpg

from melorin.backup import catalog, create, lock
from melorin.backup.bundle import BundleContents, read_bundle
from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError
from melorin.backup.host import HOST_KEYS, plan_hosts
from melorin.backup.manifest import Manifest, key_fingerprint
from melorin.backup.pg import DbTarget, parse_database_url, pg_client, pg_environment, run_checked

STATE_NAME = ".restore-state.json"
_FREE_MARGIN = 128 * 1024 * 1024
_LEFTOVER_RE = re.compile(r"_(pre_restore|restore_failed|restore_tmp)_\d{8}T\d{6}Z$")
_DRILL_DB_RE = re.compile(r"^melorin_restore_drill_(\d{8}T\d{6}Z)_[0-9a-f]{12}$")  # the stamp says when the drill started
_DRILL_DB_STALE = dt.timedelta(hours=24)  # same as the ``.work-drill-*`` folders (catalog.sweep_leftovers): no drill takes that long
_OLD_DB_RE = re.compile(r"_pre_restore_\d{8}T\d{6}Z$")
_SCRATCH_DB_RE = re.compile(r"_restore_tmp_\d{8}T\d{6}Z$")
_STAGE_RE = re.compile(r"\.restore-\d{8}T\d{6}Z")  # the staging folder of one apply, named after ``_stamp()``


@dataclass
class RestoreOptions:
    safety_backup: bool = True
    allow_key_mismatch: bool = False
    domain: str = "keep"  # keep | backup: which domains the system uses once the backup's differ from this server's (backup.host)


@dataclass
class Plan:
    backup: str
    created_at: str
    kind: str
    app_version: str
    alembic_revision: str
    revision_state: str  # current | upgradable
    rows_total: int
    storage_files: int
    keys_included: bool
    key_action: str  # none | add_previous | unreadable
    env_updates: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    live_rows_total: int | None = None
    age_hours: float | None = None
    domain_action: str = "unknown"  # unknown | same | keep | backup (backup.host.HostPlan)
    host_backup: dict[str, str] = field(default_factory=dict)
    host_server: dict[str, str] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d["env_updates"] = sorted(self.env_updates)  # key NAMES only: values are secrets and never printed by `plan`
        # one flat scalar per name: melorin.sh reads the plan with sed, which cannot tell two nested ``domain`` members apart
        for side, hosts in (("backup", d.pop("host_backup")), ("server", d.pop("host_server"))):
            for key in HOST_KEYS:
                d[f"{side}_{key}"] = hosts.get(key, "")
        return d


@dataclass
class ApplyResult:
    backup: str
    old_database: str
    old_storage: str | None
    safety_backup: str | None
    env_updates: dict[str, str]
    warnings: list[str]


class RestoreFailed(BackupError):
    """Raised after a change was attempted. ``rolled_back`` tells the caller whether the old state is back in place."""

    def __init__(self, message: str, *, rolled_back: bool, code: str = "restore_failed") -> None:
        super().__init__(message, code=code)
        self.rolled_back = rolled_back


# ---------------------------------------------------------------- helpers
def _stamp(now: dt.datetime | None = None) -> str:
    return (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def with_database(url: str, dbname: str) -> str:
    u = urlparse(url)
    return urlunparse(u._replace(path="/" + dbname))


def _async_url(url: str) -> str:
    """The URL for alembic: ``alembic/env.py`` builds an async engine, so a plain ``postgresql://`` URL (valid for this engine, which
    talks to PostgreSQL through asyncpg and libpq clients) would make it look for psycopg2."""
    for plain in ("postgresql://", "postgres://"):
        if url.startswith(plain):
            return "postgresql+asyncpg://" + url[len(plain) :]
    return url


def _root(cfg: BackupConfig) -> Path:
    return cfg.project_root or Path(__file__).resolve().parents[2]


def _clear_stale_staging(parent: Path) -> None:
    """A killed run leaves its staging folder behind; the restore lock proves nobody is using it. Only folders named exactly like ours go:
    the parent of the uploads folder is not the restore's alone, and a link is never followed."""
    for stale in parent.glob(".restore-*"):
        if _STAGE_RE.fullmatch(stale.name) and stale.is_dir() and not stale.is_symlink():
            shutil.rmtree(stale, ignore_errors=True)


def _state_path(cfg: BackupConfig) -> Path:
    return cfg.backup_dir / STATE_NAME


def _alembic_state(cfg: BackupConfig, revision: str) -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from alembic.util.exc import CommandError

    root = _root(cfg)
    acfg = Config(str(root / "alembic.ini"))
    acfg.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(acfg)
    head = script.get_current_head()
    if revision == head:
        return "current"
    try:
        known = script.get_revision(revision) is not None
    except CommandError:
        known = False
    if not known:
        raise BackupError(
            f"the backup's database schema ({revision}) is unknown to this Melorin version (head {head}); "
            "restore it with the Melorin version that made it, or update Melorin first",
            code="schema_unknown",
        )
    return "upgradable"


_ENV_TOKEN = re.compile(
    r"[A-Za-z0-9_+/=.~-]{1,512}"
)  # what hex secrets, base64 and Fernet keys are made of; the CLI re-checks the same set


def _env_value(value: object, what: str) -> str:
    """Key material that comes out of a bundle ends up on a line of ``.env`` through the CLI's ``ENV KEY=VALUE`` stdout protocol.

    A bundle is input. A line break could smuggle in a second ``ENV`` line (any ``.env`` key), a comma would silently split
    ``MELORIN_ENCRYPTION_KEY_PREVIOUS`` into two, and ``$``, ``#``, quotes or a backslash change what docker compose reads from the file. Real
    values (hex secrets, Fernet keys) only use the characters above, so the check is an allowlist: anything else is refused, not cleaned.
    """
    if not isinstance(value, str) or _ENV_TOKEN.fullmatch(value) is None:
        raise BackupError(
            f"the backup's {what} is not a plain token (it must be 1-512 characters from A-Z a-z 0-9 _ + / = . ~ -); refusing to write it into .env",
            code="bad_keys",
        )
    return value


def _key_plan(
    cfg: BackupConfig, manifest: Manifest, keys: dict[str, object] | None, allow_mismatch: bool
) -> tuple[str, dict[str, str], list[str]]:
    if keys is not None and not isinstance(keys, dict):
        raise BackupError("keys/encryption.json has an unexpected structure", code="bad_keys")
    host_keys = [k for k in (cfg.encryption_key, *cfg.encryption_key_previous) if k]
    host_prints = {key_fingerprint(k) for k in host_keys}
    jwt_env: dict[str, str] = {}
    jwt_warnings: list[str] = []
    bundle_jwt = (keys or {}).get("jwt_secret")  # as stored: a number or a list must be refused, not turned into text by str()
    if bundle_jwt not in (None, "") and cfg.jwt_secret and bundle_jwt != cfg.jwt_secret:
        jwt_env = {"MELORIN_JWT_SECRET": _env_value(bundle_jwt, "signing secret")}
        jwt_warnings = ["MELORIN_JWT_SECRET will be set to the backup's value: people have to sign in again"]
    needed = manifest.key_fingerprints
    if not needed or all(p in host_prints for p in needed):
        return "none", jwt_env, jwt_warnings
    if keys is None:
        if allow_mismatch:
            return (
                "unreadable",
                {},
                [
                    "the backup has no encryption keys and this server uses different ones: encrypted values (bot tokens, S3 keys) will be unreadable"
                ],
            )
        raise BackupError(
            "this server's MELORIN_ENCRYPTION_KEY differs from the backup's and the backup does not carry the key. Restoring would leave bot tokens "
            "and other secrets unreadable. Put the old key in MELORIN_ENCRYPTION_KEY_PREVIOUS, or pass --allow-key-mismatch to accept that.",
            code="key_missing",
        )
    older = keys.get("previous", [])
    if not isinstance(older, list):
        raise BackupError("keys/encryption.json has an unexpected structure", code="bad_keys")
    bundle_keys = [_env_value(k, "encryption key") for k in (keys.get("current"), *older)]
    previous = list(cfg.encryption_key_previous)
    for k in bundle_keys:
        if k not in previous and k != cfg.encryption_key:
            previous.append(k)
    return (
        "add_previous",
        {"MELORIN_ENCRYPTION_KEY_PREVIOUS": ",".join(previous), **jwt_env},
        [
            "the backup's encryption key(s) will be added to MELORIN_ENCRYPTION_KEY_PREVIOUS; run `rotate-encryption-key` later to re-encrypt under the current key",
            *jwt_warnings,
        ],
    )


async def _live_rows(cfg: BackupConfig) -> int | None:
    try:
        conn = await asyncpg.connect(**parse_database_url(cfg.database_url).connect_kwargs(), timeout=10)
    except (OSError, asyncpg.PostgresError):
        return None
    try:
        return sum((await create.read_facts(conn)).row_counts.values())
    except (BackupError, asyncpg.PostgresError):
        return None
    finally:
        await conn.close()


# ---------------------------------------------------------------- disk space
_GIB = 1024**3
_LEGACY_DB_FACTOR = (
    10  # a bundle whose manifest has no db_bytes: a live database is many times its compressed dump (13 MB against 286 KB was seen)
)


def _mib(n: int) -> str:
    return f"{n / (1024 * 1024):,.0f} MiB"


def _tree_bytes(root: Path) -> int:
    """Total size of the regular files under ``root`` (0 when it does not exist). Blocking."""
    total = 0
    for base, _dirs, files in os.walk(root, followlinks=False):
        for name in files:
            try:
                info = (Path(base) / name).lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def space_needed(m: Manifest, *, staged: bool, safety_bytes: int) -> tuple[int, int]:
    """``(bytes the data volume needs, bytes the backup folder needs)`` for restoring ``m``.

    The data volume holds the SCRATCH database, a complete second copy that ``pg_restore`` writes next to the live one (plus the WAL that
    writing generates, at most about a GiB), and, until the swap, the decrypted dump and the extracted uploads (``staged``: they are already
    on disk, so they are no longer an additional need). The backup folder receives the ``pre-restore`` safety backup of the CURRENT system
    (``safety_bytes``, an upper bound: the same one ``create`` itself insists on). The old database and uploads are renamed, not copied.

    The dump alone is NOT the measure: it is compressed and carries no indexes, so it was 1/45 of the database it restored into.
    """
    db = m.db_bytes or m.dump_size * _LEGACY_DB_FACTOR
    data = db + min(db, _GIB) + _FREE_MARGIN
    if not staged:
        data += m.dump_size + m.storage_bytes
    return data, (safety_bytes + _FREE_MARGIN if safety_bytes else 0)


async def _check_space(cfg: BackupConfig, conn: asyncpg.Connection, m: Manifest, *, staged: bool, safety: bool) -> None:
    """Refuse, before anything is changed, a restore the disk cannot hold: PostgreSQL shares that disk with the live database, so running
    out mid-``pg_restore`` can take the running system down with it. (Best effort for a PostgreSQL volume that is not the one holding the
    uploads: the check measures the filesystem of the uploads folder, which in this stack is the same host disk.)"""
    safety_bytes = 0
    if safety:
        live = parse_database_url(cfg.database_url).dbname
        try:
            live_db = int(await conn.fetchval("select pg_database_size($1::name)", live))
        except asyncpg.PostgresError:
            live_db = 0
        safety_bytes = live_db + await asyncio.to_thread(_tree_bytes, cfg.storage_dir)
    data, backups = space_needed(m, staged=staged, safety_bytes=safety_bytes)
    where = [(cfg.storage_dir.parent, data, "the data volume")]
    if backups:
        where.append((cfg.backup_dir, backups, "the backup folder"))
    if len(where) == 2 and catalog.same_filesystem(where[0][0], where[1][0]):
        where = [(where[0][0], data + backups, "the disk")]
    for path, need, label in where:
        free = catalog.free_bytes(path)
        if free < need:
            raise BackupError(
                f"not enough free disk space to restore this backup: {label} ({path}) needs about {_mib(need)} and has {_mib(free)}. "
                "Free some space, or restore on a bigger disk",
                code="disk_full",
            )


# ---------------------------------------------------------------- plan (read only)
async def plan_restore(cfg: BackupConfig, ref: str | None, identity: Path, opts: RestoreOptions | None = None) -> Plan:
    opts = opts or RestoreOptions()
    entry = catalog.resolve(cfg.backup_dir, ref)
    catalog.verify_checksum(entry)
    contents = await asyncio.to_thread(read_bundle, entry.path, identity, None, extract_storage=False, verify_key=cfg.verify_key_bytes())
    plan = await _build_plan(cfg, entry, contents, opts)
    try:
        conn = await _admin(cfg)
    except BackupError:  # an unreachable database fails the apply itself; the plan stays a read-only report
        return plan
    try:
        await _check_space(cfg, conn, contents.manifest, staged=False, safety=opts.safety_backup)
    finally:
        await conn.close()
    return plan


async def _build_plan(cfg: BackupConfig, entry: catalog.BackupEntry, contents: BundleContents, opts: RestoreOptions) -> Plan:
    m = contents.manifest
    state = _alembic_state(cfg, m.alembic_revision)
    action, env_updates, warnings = _key_plan(cfg, m, contents.keys, opts.allow_key_mismatch)
    hosts = plan_hosts(m.host, cfg.host(), opts.domain)
    if hosts.env_updates:
        warnings = [*warnings, "the store/admin domain in .env will be set to the backup's: " + ", ".join(sorted(hosts.env_updates))]
    created = dt.datetime.fromisoformat(m.created_at)
    return Plan(
        backup=entry.name,
        created_at=m.created_at,
        kind=m.kind,
        app_version=m.app_version,
        alembic_revision=m.alembic_revision,
        revision_state=state,
        rows_total=m.rows_total,
        storage_files=m.storage_files,
        keys_included=m.keys_included,
        key_action=action,
        env_updates={**env_updates, **hosts.env_updates},
        warnings=warnings,
        live_rows_total=await _live_rows(cfg),
        age_hours=round((dt.datetime.now(dt.timezone.utc) - created).total_seconds() / 3600, 1),
        domain_action=hosts.action,
        host_backup=hosts.backup,
        host_server=hosts.server,
    )


# ---------------------------------------------------------------- admin database operations
async def _admin(cfg: BackupConfig) -> asyncpg.Connection:
    target = parse_database_url(cfg.database_url).with_db("postgres")
    try:
        return await asyncpg.connect(**target.connect_kwargs(), timeout=15)
    except (OSError, asyncpg.PostgresError) as exc:
        raise BackupError(f"cannot connect to the PostgreSQL maintenance database: {exc}", code="db_unreachable") from exc


async def _kick(conn: asyncpg.Connection, dbname: str) -> None:
    await conn.execute("select pg_terminate_backend(pid) from pg_stat_activity where datname = $1 and pid <> pg_backend_pid()", dbname)


async def _create_scratch(conn: asyncpg.Connection, live: str, scratch: str, *, strict: bool = True) -> None:
    ddl = await conn.fetchval(
        "select format('create database %I template template0 encoding %L lc_collate %L lc_ctype %L', $2::text,"
        " pg_encoding_to_char(encoding), datcollate, datctype) from pg_database where datname = $1",
        live,
        scratch,
    )
    if not ddl:
        if strict:
            raise BackupError(f"live database {live!r} not found on this PostgreSQL server", code="db_unreachable")
        ddl = f"create database {_quote(scratch)} template template0 encoding 'UTF8'"  # a drill machine has no live database to copy from
    await conn.execute(ddl)


async def _drop(conn: asyncpg.Connection, dbname: str) -> None:
    await conn.execute(f"drop database if exists {_quote(dbname)} with (force)")  # noqa: S608 - identifier quoted


async def _rename(conn: asyncpg.Connection, old: str, new: str) -> None:
    await _kick(conn, old)
    await conn.execute(f"alter database {_quote(old)} rename to {_quote(new)}")  # noqa: S608 - identifiers quoted


async def _purge_leftovers(conn: asyncpg.Connection, live: str) -> list[str]:
    dropped = []
    for row in await conn.fetch("select datname from pg_database where datname like $1", live.replace("_", r"\_") + r"\_%"):
        name = row["datname"]
        if _LEFTOVER_RE.search(name):
            await _drop(conn, name)
            dropped.append(name)
    return dropped


async def _sweep_old_drill_databases(conn: asyncpg.Connection, now: dt.datetime) -> list[str]:
    """Drop scratch databases of drills that died without cleaning up (SIGKILL, OOM, power cut): each is a full copy of the data.

    Only names this module generates are judged, and only when their own start stamp is a day old, so a drill that is running right now,
    or a database somebody made by hand under a similar name, is never touched."""
    dropped = []
    for row in await conn.fetch("select datname from pg_database where datname like $1", r"melorin\_restore\_drill\_%"):
        match = _DRILL_DB_RE.match(row["datname"])
        if match is None:
            continue
        started = dt.datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        if now - started > _DRILL_DB_STALE:
            await _drop(conn, row["datname"])
            dropped.append(row["datname"])
    return dropped


async def _pg_restore(cfg: BackupConfig, scratch: str, dump: Path, server_major: int) -> None:
    target = parse_database_url(cfg.database_url)
    client = pg_client("pg_restore", server_major)
    with pg_environment(target, dbname=scratch) as env:
        await asyncio.to_thread(
            run_checked,
            [client, "--no-owner", "--exit-on-error", f"--dbname={scratch}", str(dump)],
            env=env,
            what="pg_restore into the scratch database",
        )


async def _verify_scratch(cfg: BackupConfig, scratch: str, manifest: Manifest) -> None:
    conn = await asyncpg.connect(**parse_database_url(cfg.database_url).with_db(scratch).connect_kwargs(), timeout=15)
    try:
        facts = await create.read_facts(conn)
    finally:
        await conn.close()
    if facts.alembic_revision != manifest.alembic_revision:
        raise BackupError("restored schema revision differs from the manifest", code="verify_failed")
    if facts.row_counts != manifest.row_counts:
        diff = sorted(t for t in set(facts.row_counts) | set(manifest.row_counts) if facts.row_counts.get(t) != manifest.row_counts.get(t))
        raise BackupError(f"restored row counts differ from the backup in: {', '.join(diff[:8])}", code="verify_failed")


async def _upgrade_scratch(cfg: BackupConfig, scratch: str) -> None:
    env = {**os.environ, "MELORIN_DATABASE_URL": _async_url(with_database(cfg.database_url, scratch))}
    root = _root(cfg)
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "alembic",
        "upgrade",
        "head",
        cwd=str(root),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await proc.communicate()
    if proc.returncode != 0:
        raise BackupError(f"alembic upgrade of the restored copy failed: {out.decode(errors='replace')[-1500:]}", code="migrate_failed")


async def _flush_redis(cfg: BackupConfig) -> str | None:
    if not cfg.redis_url:
        return None
    try:
        import redis.asyncio as aioredis

        client = aioredis.from_url(cfg.redis_url)
        try:
            await client.flushdb()
        finally:
            await client.aclose()
    except Exception as exc:  # noqa: BLE001 - Redis down must not undo a good restore; the caller is told
        return f"could not flush Redis ({type(exc).__name__}); flush it before starting the services"
    return None


# ---------------------------------------------------------------- state file
def _write_state(cfg: BackupConfig, state: dict[str, Any]) -> None:
    catalog.write_json_atomic(_state_path(cfg), state)


def _read_state(cfg: BackupConfig) -> dict[str, Any]:
    path = _state_path(cfg)
    if not path.is_file():
        raise BackupError("no restore is pending (nothing to roll back or commit)", code="no_restore_state")
    return json.loads(path.read_text(encoding="utf-8"))


def _checked_state(cfg: BackupConfig, state: dict[str, Any]) -> dict[str, Any]:
    """``commit`` drops a database and a directory and ``rollback`` renames them, both by NAMES read from this file. Only names this
    installation's own ``apply`` could have written are acted on: a damaged or tampered state file must not name another database or path."""
    try:
        live = parse_database_url(cfg.database_url).dbname
        scratch = state.get("scratch_db")
        old_storage = Path(state["old_storage"])
        ok = (
            state["live_db"] == live
            and str(state["old_db"]).startswith(live + "_")
            and _OLD_DB_RE.search(state["old_db"]) is not None
            and (scratch is None or (str(scratch).startswith(live + "_") and _SCRATCH_DB_RE.search(str(scratch)) is not None))
            and Path(state["storage"]) == cfg.storage_dir
            and old_storage.parent == cfg.storage_dir.parent
            and old_storage.name.startswith(cfg.storage_dir.name + ".pre-restore-")
        )
    except (KeyError, TypeError, AttributeError, ValueError):
        ok = False
    if not ok:
        raise BackupError(
            "the pending-restore state file does not match this installation; refusing to rename or drop anything it names. "
            "Inspect it by hand: " + str(_state_path(cfg)),
            code="bad_state",
        )
    return state


# ---------------------------------------------------------------- apply
async def apply_restore(
    cfg: BackupConfig, ref: str | None, identity: Path, opts: RestoreOptions | None = None, now: dt.datetime | None = None
) -> ApplyResult:
    async with lock.hold(cfg.backup_dir, "restore", wait=0):
        return await _apply_restore(cfg, ref, identity, opts, now)


async def _apply_restore(
    cfg: BackupConfig, ref: str | None, identity: Path, opts: RestoreOptions | None, now: dt.datetime | None
) -> ApplyResult:
    opts = opts or RestoreOptions()
    if _state_path(cfg).is_file():
        raise BackupError(
            "a previous restore is still pending: run `restore commit` (keep) or `restore rollback` first", code="restore_pending"
        )
    entry = catalog.resolve(cfg.backup_dir, ref)
    catalog.verify_checksum(entry)
    ts = _stamp(now)
    live_target = parse_database_url(cfg.database_url)
    live, scratch, old_db = live_target.dbname, f"{live_target.dbname}_restore_tmp_{ts}", f"{live_target.dbname}_pre_restore_{ts}"
    storage = cfg.storage_dir
    stage_root = storage.parent / f".restore-{ts}"
    old_storage = storage.with_name(f"{storage.name}.pre-restore-{ts}")
    warnings: list[str] = []
    _clear_stale_staging(storage.parent)
    stage_root.mkdir(parents=True, exist_ok=False, mode=0o700)
    conn: asyncpg.Connection | None = None
    swapped_db = swapped_storage = state_written = False
    safety_name: str | None = None
    try:
        contents = await asyncio.to_thread(
            read_bundle, entry.path, identity, stage_root, extract_storage=True, verify_key=cfg.verify_key_bytes()
        )
        plan = await _build_plan(cfg, entry, contents, opts)
        warnings += plan.warnings
        m = contents.manifest
        assert contents.dump_path is not None and contents.storage_dir is not None
        conn = await _admin(cfg)
        await _check_space(cfg, conn, m, staged=True, safety=opts.safety_backup)
        server_major = int(await conn.fetchval("show server_version_num")) // 10000
        if opts.safety_backup:
            try:
                safety = await create.create_backup(cfg, kind="pre-restore", note=f"before restoring {entry.name}")
                safety_name = safety.entry.name
            except BackupError as exc:
                raise BackupError(
                    f"the safety backup of the current system failed ({exc}); fix it or pass --no-safety-backup",
                    code="safety_backup_failed",
                ) from exc
        await _purge_leftovers(conn, live)
        # --- build and prove the new database without touching the live one
        await _create_scratch(conn, live, scratch)
        await _pg_restore(cfg, scratch, contents.dump_path, server_major)
        await _verify_scratch(cfg, scratch, m)
        if plan.revision_state == "upgradable":
            await _upgrade_scratch(cfg, scratch)
        # --- point of no return starts here: record it so a crash can be rolled back by hand
        _write_state(
            cfg,
            {
                "phase": "swapping",
                "ts": ts,
                "live_db": live,
                "old_db": old_db,
                "scratch_db": scratch,
                "storage": str(storage),
                "old_storage": str(old_storage),
                "had_storage": storage.exists(),  # without it a rollback cannot tell "nothing to put back" from "the previous folder is gone"
                "backup": entry.name,
                "safety_backup": safety_name,
                "manifest": {
                    "created_at": m.created_at,
                    "alembic_revision": m.alembic_revision,
                    "storage_files": m.storage_files,
                    "rows_total": m.rows_total,
                },
            },
        )
        state_written = True
        await conn.execute(f"alter database {_quote(live)} allow_connections false")  # noqa: S608
        await _rename(conn, live, old_db)
        swapped_db = True
        await _rename(conn, scratch, live)
        await conn.execute(f"alter database {_quote(live)} allow_connections true")  # noqa: S608
        if storage.exists():
            os.rename(storage, old_storage)
        swapped_storage = True
        os.rename(contents.storage_dir, storage)
        flush_warning = await _flush_redis(cfg)
        if flush_warning:
            warnings.append(flush_warning)
        state = _read_state(cfg)
        state["phase"] = "swapped"
        state["old_storage_present"] = old_storage.exists()
        _write_state(cfg, state)
        return ApplyResult(entry.name, old_db, str(old_storage) if old_storage.exists() else None, safety_name, plan.env_updates, warnings)
    except BaseException as exc:
        if state_written and not swapped_db:
            took_effect = await _rename_took_effect(cfg, old_db)
            if took_effect is None:
                # Nobody can tell whether the live database still has its name: the state file is the only map back, so it stays and
                # the caller is told the old state is NOT confirmed back (the shell layer stops the services and points at `rollback`).
                raise RestoreFailed(
                    f"restore failed while swapping the database and PostgreSQL could not be asked where the live data is: {exc}. "
                    f"The pending-restore state was kept; once PostgreSQL answers, run `restore rollback` ({_state_path(cfg)})",
                    rolled_back=False,
                    code="restore_outcome_unknown",
                ) from exc
            swapped_db = took_effect
        if swapped_db or swapped_storage:
            rolled = await _rollback_swap(cfg, conn, live, old_db, scratch, storage, old_storage, swapped_db, swapped_storage)
            raise RestoreFailed(
                f"restore failed after the swap and {'the previous state was put back' if rolled else 'ROLLBACK ALSO FAILED'}: {exc}",
                rolled_back=rolled,
            ) from exc
        with contextlib.suppress(Exception):
            if conn is not None:
                await conn.execute(f"alter database {_quote(live)} allow_connections true")  # noqa: S608
                await _drop(conn, scratch)
        with contextlib.suppress(OSError):
            _state_path(cfg).unlink()
        raise
    finally:
        if conn is not None:
            await conn.close()
        shutil.rmtree(stage_root, ignore_errors=True)


async def _rename_took_effect(cfg: BackupConfig, old_db: str) -> bool | None:
    """PostgreSQL may carry out the first rename (live -> pre-restore) and the answer still never reach us (dropped connection, kill).

    Then the live name is gone and only ``old_db`` holds the data, so the failure handler must roll back, not report "nothing changed".
    A fresh connection answers it: the one that raised may be dead. ``None`` means even that could not be asked: the caller must neither
    assume "renamed" nor "not renamed" and must keep the state file for ``restore rollback``.
    """
    try:
        probe = await _admin(cfg)
    except BackupError:
        return None
    try:
        return bool(await probe.fetchval("select exists (select 1 from pg_database where datname = $1)", old_db))
    except (OSError, asyncpg.PostgresError):
        return None
    finally:
        await probe.close()


async def _rollback_swap(
    cfg: BackupConfig,
    conn: asyncpg.Connection | None,
    live: str,
    old_db: str,
    scratch: str,
    storage: Path,
    old_storage: Path,
    swapped_db: bool,
    swapped_storage: bool,
) -> bool:
    ok = True
    opened: asyncpg.Connection | None = None
    try:
        if swapped_storage:
            if storage.exists():
                shutil.rmtree(storage, ignore_errors=True)
            if old_storage.exists():
                os.rename(old_storage, storage)
        if conn is not None and conn.is_closed():  # the connection that failed may be dead: the way back needs a working one
            conn = opened = await _admin(cfg)
        if swapped_db and conn is not None:
            names = {r["datname"] for r in await conn.fetch("select datname from pg_database")}
            if old_db in names:
                if live in names:  # the restored copy already holds the live name: move it aside first, it is useless now
                    failed = f"{live}_restore_failed_{_stamp()}"
                    await _rename(conn, live, failed)
                    await _drop(conn, failed)
                await _rename(conn, old_db, live)
            if scratch in names:  # the second rename never ran: the proven copy still sits under its scratch name
                await _drop(conn, scratch)
        if conn is not None:
            await conn.execute(f"alter database {_quote(live)} allow_connections true")  # noqa: S608
        await _flush_redis(cfg)
    except Exception:  # noqa: BLE001
        ok = False
    finally:
        if opened is not None:
            await opened.close()
    if ok:
        with contextlib.suppress(OSError):
            _state_path(cfg).unlink()
    return ok


# ---------------------------------------------------------------- drill (nothing live is touched)
async def drill(cfg: BackupConfig, ref: str | None, identity: Path, *, max_age_hours: float | None = None) -> dict[str, Any]:
    """Prove a backup can really be restored: decrypt, verify, restore into a throw-away database, compare every row count, drop it."""
    entry = catalog.resolve(cfg.backup_dir, ref)
    catalog.verify_checksum(entry)
    age_h = (dt.datetime.now(dt.timezone.utc) - entry.created_at).total_seconds() / 3600
    if max_age_hours is not None and age_h > max_age_hours:
        raise BackupError(
            f"newest backup {entry.name} is {age_h:.0f}h old (limit {max_age_hours:.0f}h): are backups still running?", code="backup_stale"
        )
    # in the backup folder, not /tmp: the containers mount a small tmpfs there and a real dump would not fit
    cfg.backup_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".work-drill-", dir=cfg.backup_dir))
    started_at = dt.datetime.now(dt.timezone.utc)
    scratch = f"melorin_restore_drill_{started_at:%Y%m%dT%H%M%SZ}_{secrets.token_hex(6)}"
    conn: asyncpg.Connection | None = None
    try:
        contents = await asyncio.to_thread(
            read_bundle, entry.path, identity, work, extract_storage=False, verify_key=cfg.verify_key_bytes()
        )
        m = contents.manifest
        _alembic_state(cfg, m.alembic_revision)
        assert contents.dump_path is not None
        conn = await _admin(cfg)
        with contextlib.suppress(Exception):  # housekeeping must never fail the drill it precedes
            await _sweep_old_drill_databases(conn, started_at)
        major = int(await conn.fetchval("show server_version_num")) // 10000
        await _create_scratch(conn, parse_database_url(cfg.database_url).dbname, scratch, strict=False)
        await _pg_restore(cfg, scratch, contents.dump_path, major)
        await _verify_scratch(cfg, scratch, m)
        return {
            "backup": entry.name,
            "age_hours": round(age_h, 1),
            "tables": len(m.row_counts),
            "rows": m.rows_total,
            "alembic": m.alembic_revision,
        }
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                await _drop(conn, scratch)
            await conn.close()
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- after the services are back
async def verify_live(cfg: BackupConfig) -> dict[str, Any]:
    """Cheap post-start sanity check (the exact row-count proof ran on the scratch copy before the swap; running services change counts)."""
    state = _read_state(cfg)
    expected = state["manifest"]
    conn = await asyncpg.connect(**parse_database_url(cfg.database_url).connect_kwargs(), timeout=15)
    try:
        facts = await create.read_facts(conn)
    finally:
        await conn.close()
    problems = []
    if _alembic_state(cfg, facts.alembic_revision) != "current":
        problems.append(f"database revision {facts.alembic_revision} is not the code's head")
    if "users" not in facts.row_counts:
        problems.append("the users table is missing")
    storage_files = sum(1 for p in cfg.storage_dir.rglob("*") if p.is_file()) if cfg.storage_dir.is_dir() else 0
    if storage_files < int(expected["storage_files"]):
        problems.append(f"only {storage_files} uploaded files present, the backup had {expected['storage_files']}")
    if problems:
        raise BackupError("; ".join(problems), code="verify_failed")
    return {"alembic_revision": facts.alembic_revision, "rows_total": sum(facts.row_counts.values()), "storage_files": storage_files}


async def rollback(cfg: BackupConfig) -> None:
    """Put the previous database and uploads back. Safe at every point an ``apply`` can die, including before the first rename."""
    async with lock.hold(cfg.backup_dir, "restore", wait=0):
        state = _checked_state(cfg, _read_state(cfg))
        phase = state.get("phase")
        if phase not in {"swapped", "swapping"}:
            raise BackupError("the pending restore is not in a state that can be rolled back", code="bad_state")
        storage, old_storage = Path(state["storage"]), Path(state["old_storage"])
        if state.get("had_storage") is True and phase == "swapped" and not old_storage.exists():
            # decided BEFORE the database is touched: rolling the database back while the uploads stay the restored ones would leave a
            # system whose files do not belong to its rows
            raise BackupError(
                f"the previous uploads folder {old_storage} no longer exists, so the uploads cannot be put back; "
                "restore the pre-restore backup instead",
                code="rollback_impossible",
            )
        conn = await _admin(cfg)
        try:
            live, old_db = state["live_db"], state["old_db"]
            names = {r["datname"] for r in await conn.fetch("select datname from pg_database")}
            if old_db in names:
                if live in names:
                    failed = f"{live}_restore_failed_{state['ts']}"
                    await _rename(conn, live, failed)
                    await _drop(conn, failed)
                await _rename(conn, old_db, live)
            elif phase != "swapping" or live not in names:
                raise BackupError(
                    f"the previous database {old_db!r} no longer exists; restore the pre-restore backup instead", code="rollback_impossible"
                )
            # else: the run died before the first rename, so the live database is still the original one
            await conn.execute(f"alter database {_quote(live)} allow_connections true")  # noqa: S608
            if scratch := state.get("scratch_db"):
                await _drop(conn, scratch)
        finally:
            await conn.close()
        if old_storage.exists():
            if storage.exists():
                shutil.rmtree(storage, ignore_errors=True)
            os.rename(old_storage, storage)
        elif state.get("had_storage") is False and storage.exists():
            # there was no uploads folder before the restore, so whatever is there came with the backup: take it away again
            shutil.rmtree(storage, ignore_errors=True)
        await _flush_redis(cfg)
        _state_path(cfg).unlink()


async def commit(cfg: BackupConfig) -> None:
    """Accept the restore: drop the previous database and uploads that were kept for rollback."""
    async with lock.hold(cfg.backup_dir, "restore", wait=0):
        state = _checked_state(cfg, _read_state(cfg))
        if state.get("phase") != "swapped":  # a half-done swap must be rolled back: committing it would drop the only good database
            raise BackupError("the restore did not finish; run `restore rollback`", code="bad_state")
        conn = await _admin(cfg)
        try:
            await _drop(conn, state["old_db"])
            await _purge_leftovers(conn, state["live_db"])
        finally:
            await conn.close()
        shutil.rmtree(state["old_storage"], ignore_errors=True)
        _state_path(cfg).unlink()


def pending_state(cfg: BackupConfig) -> dict[str, Any] | None:
    path = _state_path(cfg)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


__all__ = [
    "ApplyResult",
    "DbTarget",
    "Plan",
    "RestoreFailed",
    "RestoreOptions",
    "apply_restore",
    "commit",
    "drill",
    "pending_state",
    "plan_restore",
    "rollback",
    "verify_live",
]
