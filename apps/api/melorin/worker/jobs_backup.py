"""Backup jobs: encrypted local backup (+S3) and the per-panel backup.

Both jobs run a shell script under one exit-code protocol (stdout's last line is the artifact path; exit 0 = ok, 3 = local ok but the
off-site copy failed, anything else = failed) and record the outcome as a ``BackupRun``. ``_run_backup_script`` owns that protocol so the
two jobs cannot drift apart.
"""

import asyncio
import datetime as dt
import logging
import os
import signal
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

from melorin.core import backup_policy, integrations
from melorin.core.db import session_factory, utcnow
from melorin.kernel.models.system import BackupRun
from melorin.modules.eventcenter import rules as event_center_rules
from melorin.worker.wrap import tracked_job

log = logging.getLogger("melorin.jobs")

_SCRIPT_TIMEOUT = 900  # seconds; ``lock_ttl`` of both jobs is this plus a margin
_EXIT_OK, _EXIT_OFFSITE_FAILED = 0, 3


def _regular_file_size(location: str) -> int | None:
    """Blocking: size of the artifact, or ``None`` when it is not a readable regular file (size is informational only)."""
    try:
        info = Path(location).stat()
    except (OSError, ValueError):  # missing, permission denied, name too long, embedded NUL ...
        return None
    return info.st_size if stat.S_ISREG(info.st_mode) else None


async def _artifact_size(location: str) -> int | None:
    """Artifact size read off the event loop. Never raises: a successful backup must not turn into a failed run over its metadata."""
    return await asyncio.to_thread(_regular_file_size, location)


async def _kill_process_group(proc: asyncio.subprocess.Process) -> None:
    """Kill the script and everything it spawned (rclone, gpg ...); the script runs in its own session so the group is ours."""
    if proc.returncode is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await proc.wait()


@dataclass(frozen=True)
class _BackupSpec:
    script: str
    target: str  # ``BackupRun.target``
    label: str  # log wording; unchanged from the pre-refactor messages so log-based alerts keep matching
    ok_note: str
    partial_note: str  # prefix of the details of an exit-3 run (the stderr tail is appended)


_MAIN = _BackupSpec(
    script="backup_secure.sh",
    target="melorin",
    label="backup",
    ok_note="encrypted artifact and checksum verification completed",
    partial_note="local backup OK but S3 upload failed: ",
)
_PANEL = _BackupSpec(
    script="backup_panel.sh",
    target="panel",
    label="panel backup",
    ok_note="panel backup encrypted and verified",
    partial_note="local panel backup OK but S3 upload failed: ",
)


@dataclass(frozen=True)
class _Request:
    """Why a run happens. ``run_id`` is the queued row of a "back up now" click that this run fulfils."""

    kind: str = "scheduled"
    note: str | None = None
    run_id: uuid.UUID | None = None


class Outcome(str):
    """The status of one run (``succeeded`` | ``partial`` | ``failed``) that also carries what the script reported.

    It compares equal to the plain status string, so existing callers do not change. ``melorin backup now`` / ``melorin update`` print
    ``location`` and ``details`` from it instead of reading them back from the history table, which may not be able to hold them.
    """

    location: str | None
    details: str | None
    recorded: bool  # False when the run could not be written to ``backup_runs`` (see ``_history_ready``)

    def __new__(cls, status: str, location: str | None = None, details: str | None = None, recorded: bool = True) -> "Outcome":
        obj = super().__new__(cls, status)
        obj.location, obj.details, obj.recorded = location, details, recorded
        return obj


_HISTORY_COLUMNS = frozenset({"kind", "file_name", "note", "requested_by", "finished_at"})


async def _history_ready() -> bool:
    """Can this database hold a run of the current code? False only before migration ``0002_backup_runs_history``.

    ``melorin update`` takes its pre-update backup with the NEW code on the OLD database (a backup must exist before anything is migrated), so
    the history table may lack the newest columns. The backup itself needs none of them, so it still runs; only its history row is skipped.
    A database that cannot answer is treated as ready: the failure then surfaces exactly where it always did.
    """
    try:
        async with session_factory()() as session:
            conn = await session.connection()
            columns = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns(BackupRun.__tablename__)})
    except (SQLAlchemyError, OSError):  # the database cannot answer (down, no such table): see the docstring
        return True
    return _HISTORY_COLUMNS <= columns


async def _open_run(spec: _BackupSpec, request: _Request, started: dt.datetime) -> uuid.UUID:
    """Record the run as ``running`` before the script starts, so the panel shows it and a crash leaves a trace."""
    async with session_factory()() as session:
        run = await session.get(BackupRun, request.run_id) if request.run_id else None
        if run is None:
            run = BackupRun(target=spec.target, kind=request.kind, note=request.note)
            session.add(run)
        run.status, run.created_at = "running", started
        await session.commit()
        return run.id


async def _run_backup_script(spec: _BackupSpec, request: _Request | None = None) -> Outcome:
    request = request or _Request()
    root = Path(os.getenv("MELORIN_PROJECT_ROOT", "/app"))
    history = await _history_ready()
    run_id = await _open_run(spec, request, utcnow()) if history else None
    status, location, details, size = "failed", None, None, None
    s3_refused: str | None = None
    env = {**os.environ, "MELORIN_BACKUP_KIND": request.kind}
    try:
        async with session_factory()() as session:
            s3 = await integrations.get_backup_s3(session)
            if spec is _MAIN:
                backup_policy.mirror(await backup_policy.load(session))  # the engine prunes with the panel's retention
        if integrations.backup_s3_ready(s3):
            s3_refused = await integrations.s3_endpoint_problem(s3.get("endpoint", ""))  # R-10: same outbound policy at every use
            if s3_refused is None:
                env.update(integrations.rclone_env(s3))
                env["MELORIN_BACKUP_OFFSITE_URI"] = integrations.rclone_uri(s3)
        proc = await asyncio.create_subprocess_exec(
            str(root / "scripts" / spec.script),
            *(["--note", request.note] if request.note and spec is _MAIN else []),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(root),
            env=env,
            start_new_session=True,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=_SCRIPT_TIMEOUT)
        except BaseException:  # timeout, or the job was cancelled: never leave the script running unattended
            await _kill_process_group(proc)
            raise
        lines = stdout.decode(errors="replace").strip().splitlines()
        if proc.returncode in (_EXIT_OK, _EXIT_OFFSITE_FAILED) and lines:
            location = lines[-1]
            size = await _artifact_size(location)
            if proc.returncode == _EXIT_OK and s3_refused:  # the local backup is fine; the off-site copy was not even attempted
                status = "partial"
                details = f"{spec.ok_note}; S3 copy skipped: {s3_refused}"
            elif proc.returncode == _EXIT_OK:
                status = "succeeded"
                details = spec.ok_note + ("; copied to S3" if env.get("MELORIN_BACKUP_OFFSITE_URI") else "; local only")
            else:  # exit 3: local backup is fine, the off-site copy failed
                status = "partial"
                details = spec.partial_note + stderr.decode(errors="replace")[-1500:]
        else:
            details = stderr.decode(errors="replace")[-2000:]
    except TimeoutError:
        details = f"backup script timed out after {_SCRIPT_TIMEOUT}s and was killed"
    except Exception as exc:
        details = (str(exc) or type(exc).__name__)[:2000]
    if run_id is not None:
        async with session_factory()() as session:
            run = await session.get(BackupRun, run_id)
            if run is None:  # the database was replaced under us (a restore): still record the outcome
                run = BackupRun(id=run_id, target=spec.target, kind=request.kind)
                session.add(run)
            run.status, run.location, run.size, run.details, run.finished_at = status, location, size, details, utcnow()
            run.file_name = Path(location).name[:120] if location else None
            await session.flush()  # the run id is the dedup key of its Event Center notice
            await event_center_rules.notify_backup(session, run)
            await session.commit()
    else:
        log.warning("%s %s was not written to the history: backup_runs is behind this version (migrate the database)", spec.label, status)
    if status != "succeeded":
        log.error("%s %s: %s", spec.label, status, details)
    return Outcome(status, location, details, recorded=run_id is not None)


@tracked_job(lock_ttl=910)
async def backup_job(ctx=None, *, kind: str | None = None, note: str | None = None, run_id: uuid.UUID | None = None):
    """Always write an encrypted LOCAL backup; also copy it to S3 when enabled in the Admin panel."""
    kind = kind or os.getenv("MELORIN_BACKUP_KIND") or "scheduled"
    return await _run_backup_script(_MAIN, _Request(kind=kind, note=note, run_id=run_id))


@tracked_job(lock_ttl=910)
async def panel_backup_job(ctx=None):
    """Daily: encrypted backup of the PasarGuard panel (its database and data directory), recorded as ``BackupRun(target="panel")`` (PG-16).

    Does nothing (no run, no alert) until ``MELORIN_PANEL_BACKUP_DATABASE_URL`` and/or ``MELORIN_PANEL_BACKUP_PATHS`` is set: a panel that is
    not backed up by Melorin is "not in use", not "stale". Same exit-code protocol as ``backup_job`` (0 ok, 3 local ok but off-site failed)."""
    if not (os.getenv("MELORIN_PANEL_BACKUP_DATABASE_URL") or os.getenv("MELORIN_PANEL_BACKUP_PATHS")):
        return "not_configured"
    return await _run_backup_script(_PANEL)
