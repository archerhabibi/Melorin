"""Admin API - Melorin's own backups (owner only: the ``system`` permission area).

The API container shares the volume of the backup folder, so it lists, checksums, pins, deletes and serves the encrypted bundles
itself. It never creates one (that is the ``backup`` service: "back up now" only queues a request) and never restores one (a restore
stops this very application: ``melorin restore`` on the server). Taking a copy out, destroying one, unpinning one, or changing the
policy so that less is kept asks for the password again.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from redis.exceptions import RedisError
from sqlalchemy import func, select

from melorin.backup import catalog
from melorin.backup.errors import BackupError
from melorin.core import audit, backup_policy, integrations
from melorin.core.config import get_settings
from melorin.core.db import utcnow
from melorin.core.deps import AdminUser, Session, require_admin
from melorin.core.errors import AppError, DependencyUnavailable
from melorin.core.ratelimit import RateLimit, hit
from melorin.core.redis import get_redis
from melorin.core.security import verify_password
from melorin.domain import admin_access
from melorin.domain.backup_policy import BackupPolicy, keeps_less, next_slot, normalise_times
from melorin.domain.timeutil import aware
from melorin.kernel.models.identity import User
from melorin.kernel.models.system import BackupRun
from melorin.modules.admin.backup_schemas import (
    BackupDownloadLinkOut,
    BackupItemOut,
    BackupNoteIn,
    BackupOverviewOut,
    BackupPasswordIn,
    BackupPinIn,
    BackupPolicyIn,
    BackupPolicyOut,
    BackupRunOut,
    BackupVerifyOut,
)

router = APIRouter(prefix="/admin", tags=["admin"])
download_router = APIRouter(prefix="/downloads", tags=["downloads"], dependencies=[Depends(RateLimit("backup-download", 20, 60))])

_NAME = re.compile(r"melorin-\d{8}T\d{6}Z(-\d+)?\.mbk\.age")  # used with fullmatch (``$`` accepts a trailing newline)
_PENDING = ("queued", "running")
_RUN_NOW_LOCK = "melorin:backup:run-now"  # PostgreSQL advisory lock name, see run_now
_STALE_PENDING = dt.timedelta(hours=1)
_HEARTBEAT_MAX = 90.0  # seconds without a scheduler tick before the panel says the backup service is not running
_TICKET_TTL = 60
HEARTBEAT_FILE = ".scheduler-heartbeat"  # written by worker/backup_main (a module never imports the worker)
RUNS_SHOWN = 30


def _folder() -> Path:
    return Path(get_settings().backup_dir)


def _entry(name: str) -> catalog.BackupEntry:
    """A catalog entry by its exact file name (never a path, never ``latest``)."""
    if _NAME.fullmatch(name):
        for entry in catalog.list_backups(_folder()):
            if entry.name == name:
                return entry
    raise AppError("BACKUP_NOT_FOUND", "این فایل پشتیبان پیدا نشد.", 404)


def _item(entry: catalog.BackupEntry) -> BackupItemOut:
    meta = entry.meta
    return BackupItemOut(
        name=entry.name,
        created_at=entry.created_at,
        kind=entry.kind,
        size=entry.size,
        app_version=str(meta.get("app_version", "")),
        alembic_revision=str(meta.get("alembic_revision", "")),
        rows_total=int(meta.get("rows_total", 0)),
        storage_files=int(meta.get("storage_files", 0)),
        keys_included=bool(meta.get("keys_included", False)),
        pinned=entry.pinned,
        note=meta.get("note"),
        present=entry.bundle_present,
    )


def _run(row: BackupRun) -> BackupRunOut:
    return BackupRunOut(
        id=row.id,
        status=row.status,
        kind=row.kind,
        size=row.size,
        file_name=row.file_name,
        note=row.note,
        details=row.details,
        created_at=aware(row.created_at),
        finished_at=aware(row.finished_at),
    )


def _policy_out(policy: BackupPolicy) -> BackupPolicyOut:
    return BackupPolicyOut(enabled=policy.enabled, times=list(policy.times), retention_days=policy.retention_days, keep_min=policy.keep_min)


def _disk() -> tuple[list[catalog.BackupEntry], int, bool, float | None]:
    """Blocking file work of the overview: catalog, free space, pending restore, age of the scheduler's heartbeat."""
    folder = _folder()
    try:
        beat: float | None = time.time() - (folder / HEARTBEAT_FILE).stat().st_mtime
    except OSError:
        beat = None
    return catalog.list_backups(folder), catalog.free_bytes(folder), (folder / ".restore-state.json").is_file(), beat


@router.get("/backups", response_model=BackupOverviewOut)
async def overview(_: AdminUser, session: Session):
    entries, free, restore_pending, beat = await asyncio.to_thread(_disk)
    policy = await backup_policy.load(session)
    runs = (
        await session.scalars(
            select(BackupRun).where(BackupRun.target == "melorin").order_by(BackupRun.created_at.desc()).limit(RUNS_SHOWN)
        )
    ).all()
    now = utcnow()
    busy = any(r.status == "running" and now - aware(r.created_at) < _STALE_PENDING for r in runs)
    s3 = await integrations.get_backup_s3(session)
    return BackupOverviewOut(
        items=[_item(e) for e in entries],
        policy=_policy_out(policy),
        next_run_at=next_slot(now, policy.times) if policy.enabled else None,
        runs=[_run(r) for r in runs],
        service_alive=busy or (beat is not None and beat < _HEARTBEAT_MAX),
        restore_pending=restore_pending,
        free_bytes=free,
        used_bytes=sum(e.size for e in entries if e.bundle_present),
        offsite_enabled=integrations.backup_s3_ready(s3),
    )


@router.put("/backups/policy", response_model=BackupPolicyOut)
async def update_policy(body: BackupPolicyIn, admin: AdminUser, session: Session):
    try:
        times = normalise_times(body.times)
    except ValueError as exc:
        raise AppError("BACKUP_TIMES_INVALID", "بین ۱ تا ۴ ساعت معتبر (HH:MM) انتخاب کنید.", 422) from exc
    wanted = BackupPolicy(enabled=body.enabled, times=times, retention_days=body.retention_days, keep_min=body.keep_min)
    if keeps_less(await backup_policy.load(session), wanted):
        await _confirm_password(session, admin, body.password)
    policy = await backup_policy.save(session, wanted)
    audit.record(
        session,
        "backup.policy_updated",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="backup",
        entity_id="policy",
        data=_policy_out(policy).model_dump(),
    )
    await session.commit()
    backup_policy.mirror(policy)
    return _policy_out(policy)


@router.post("/backups/run", status_code=202, response_model=BackupRunOut)
async def run_now(body: BackupNoteIn, admin: AdminUser, session: Session):
    # "Is one already waiting?" and the insert must be one step, or two clicks both see nothing and both queue. Only this route
    # creates ``queued`` rows, so nothing else takes the lock; it is released by the commit (or the rollback of the 409).
    if session.get_bind().dialect.name == "postgresql":  # SQLite (the default test lane) has no advisory locks
        await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(_RUN_NOW_LOCK))))
    waiting = await session.scalar(
        select(BackupRun)
        .where(BackupRun.target == "melorin", BackupRun.status.in_(_PENDING), BackupRun.created_at > utcnow() - _STALE_PENDING)
        .limit(1)
    )
    if waiting is not None:
        raise AppError("BACKUP_ALREADY_PENDING", "یک پشتیبان‌گیری در صف یا در حال اجراست.", 409)
    note = (body.note or "").strip() or None
    run = BackupRun(status="queued", kind="manual", target="melorin", note=note, requested_by=admin.id, created_at=utcnow())
    session.add(run)
    await session.flush()
    audit.record(session, "backup.requested", actor_id=admin.id, actor_type="admin", entity_type="backup", entity_id=run.id)
    await session.commit()
    return _run(run)


@router.post("/backups/{name}/verify", response_model=BackupVerifyOut)
async def verify(name: str, admin: AdminUser, session: Session):
    """Level 1: the file still matches its recorded checksum. Proving it decrypts needs the private key: ``melorin backup verify``."""
    entry = await asyncio.to_thread(_entry, name)
    ok, error = True, None
    try:
        await asyncio.to_thread(catalog.verify_checksum, entry)
    except BackupError as exc:
        ok, error = False, exc.code
    audit.record(
        session, "backup.verified", actor_id=admin.id, actor_type="admin", entity_type="backup", entity_id=entry.name, data={"ok": ok}
    )
    await session.commit()
    return BackupVerifyOut(ok=ok, error=error)


@router.post("/backups/{name}/pin", response_model=BackupItemOut)
async def pin(name: str, body: BackupPinIn, admin: AdminUser, session: Session):
    entry = await asyncio.to_thread(_entry, name)
    if entry.pinned and not body.pinned:  # releasing a protected copy is the first half of destroying it
        await _confirm_password(session, admin, body.password)
    await asyncio.to_thread(catalog.set_pinned, entry, body.pinned)
    audit.record(
        session,
        "backup.pinned" if body.pinned else "backup.unpinned",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="backup",
        entity_id=entry.name,
    )
    await session.commit()
    return _item(await asyncio.to_thread(_entry, name))


async def _confirm_password(session, admin: User, password: str | None) -> None:
    """403, not 401: the web client treats 401 as an expired session and would silently send the password twice."""
    if not password:  # not a guess, so it does not count against the attempt limit
        raise AppError("BACKUP_PASSWORD_REQUIRED", "برای این کار رمز عبور خود را دوباره وارد کنید.", 403)
    if not await hit(f"backup-reauth:{admin.id}", 5, 300):
        raise AppError("RATE_LIMITED", "تلاش‌های زیاد. چند دقیقه دیگر دوباره امتحان کنید.", 429)
    if not await verify_password(password, admin.password_hash):
        audit.security_event(session, "admin.backup_reauth_failed", admin.id)
        await session.commit()
        raise AppError("INVALID_CURRENT_PASSWORD", "رمز عبور نادرست است.", 403)


@router.post("/backups/{name}/delete", status_code=204)
async def delete(name: str, body: BackupPasswordIn, admin: AdminUser, session: Session) -> None:
    entry = await asyncio.to_thread(_entry, name)
    await _confirm_password(session, admin, body.password)
    if entry.pinned:
        raise AppError("BACKUP_PINNED", "این پشتیبان سنجاق شده است؛ اول سنجاق را بردارید.", 409)
    await asyncio.to_thread(catalog.delete_backup, entry)
    audit.record(session, "backup.deleted", actor_id=admin.id, actor_type="admin", entity_type="backup", entity_id=entry.name)
    await session.commit()


# ---------------------------------------------------------------- download: password -> one-time ticket -> streamed file
def _sign(payload: bytes) -> str:
    key = hmac.new(get_settings().jwt_secret.encode(), b"melorin:backup-download:v1", hashlib.sha256).digest()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def _ticket(name: str, admin_id: uuid.UUID) -> str:
    body = {"n": name, "a": str(admin_id), "e": int(time.time()) + _TICKET_TTL, "j": secrets.token_urlsafe(12)}
    payload = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode())
    return f"{payload.decode()}.{_sign(payload)}"


def _read_ticket(ticket: str) -> dict:
    refused = AppError("DOWNLOAD_LINK_INVALID", "این پیوند دانلود معتبر نیست یا منقضی شده است.", 403)
    payload, _, signature = ticket.partition(".")
    if not signature or not hmac.compare_digest(_sign(payload.encode()).encode(), signature.encode()):
        raise refused
    body = json.loads(base64.urlsafe_b64decode(payload.encode()))
    if body["e"] < time.time():
        raise refused
    return body


async def _use_once(jti: str) -> None:
    redis = get_redis()
    if redis is None:  # development only: staging/production refuse to start without Redis
        return
    try:
        first = await redis.set(f"melorin:backup:ticket:{jti}", "1", nx=True, ex=_TICKET_TTL * 2)
    except (RedisError, OSError, TimeoutError) as exc:  # a Redis that cannot answer must not allow a replay
        raise DependencyUnavailable("redis") from exc
    if not first:
        raise AppError("DOWNLOAD_LINK_INVALID", "این پیوند قبلاً استفاده شده است.", 403)


@router.post("/backups/{name}/download-link", response_model=BackupDownloadLinkOut)
async def download_link(name: str, body: BackupPasswordIn, admin: AdminUser, session: Session):
    entry = await asyncio.to_thread(_entry, name)
    await _confirm_password(session, admin, body.password)
    if not entry.bundle_present:
        raise AppError("BACKUP_NOT_FOUND", "این فایل پشتیبان پیدا نشد.", 404)
    audit.record(session, "backup.download_link_created", actor_id=admin.id, actor_type="admin", entity_type="backup", entity_id=entry.name)
    await session.commit()
    return BackupDownloadLinkOut(url=f"/api/v1/downloads/backup?ticket={_ticket(entry.name, admin.id)}", expires_in=_TICKET_TTL)


@download_router.get("/backup")
async def download(ticket: str, session: Session):
    """Public route on purpose (a browser download cannot send the bearer token); the signed, short-lived, one-time ticket is the
    credential, and the admin behind it is checked again."""
    body = _read_ticket(ticket)
    admin = await session.get(User, uuid.UUID(body["a"]))
    if admin is None or not admin.is_active or not admin_access.allows(admin.admin_roles, "system", write=True):
        raise AppError("ADMIN_ROLE_FORBIDDEN", "نقش شما اجازه‌ی این کار را ندارد.", 403)
    await require_admin(session, admin)
    await _use_once(body["j"])
    entry = await asyncio.to_thread(_entry, body["n"])
    if not entry.bundle_present:
        raise AppError("BACKUP_NOT_FOUND", "این فایل پشتیبان پیدا نشد.", 404)
    audit.record(session, "backup.downloaded", actor_id=admin.id, actor_type="admin", entity_type="backup", entity_id=entry.name)
    await session.commit()
    return FileResponse(entry.path, media_type="application/octet-stream", filename=entry.name)
