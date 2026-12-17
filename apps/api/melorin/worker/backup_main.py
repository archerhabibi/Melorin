"""Dedicated backup scheduler: the ``backup`` container's entrypoint (T-R14).

The ARQ Worker used to run the backup jobs, which meant the process that serves business jobs also needed rclone, age and pg_dump, a
writable home directory and a 15-minute runtime. They run here, in their own container, so a stuck dump can never delay expiry,
reconciliation or panel polling.

Every few seconds the loop does at most one thing:

1. a "back up now" request from the admin panel (a ``backup_runs`` row with status ``queued``);
2. otherwise the scheduled backup, when the newest slot of the policy (admin panel, UTC) has no scheduled run yet - so a slot missed
   while the container was down is caught up once - or when that run failed and no backup has succeeded since (retried after 15 min,
   then less and less often, see ``domain.backup_policy.retry_delay``);
3. the PasarGuard panel backup keeps its fixed daily slot (02:40 UTC).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import signal
from collections.abc import Awaitable, Callable
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError

from melorin.core import backup_policy
from melorin.core.config import get_settings
from melorin.core.db import session_factory
from melorin.domain.backup_policy import is_due
from melorin.domain.timeutil import aware
from melorin.kernel.models.system import BackupRun
from melorin.worker import jobs

log = logging.getLogger("melorin.backup")

POLL_SECONDS = 10.0
HEARTBEAT_FILE = ".scheduler-heartbeat"
PANEL_SLOT = (2, 40)  # UTC
QUEUE_EXPIRY = dt.timedelta(hours=1)
_RECENT_ATTEMPTS = 32  # more than the retries one slot can collect before the next one
INTERRUPTED = "no final result was recorded (the backup service stopped, or this row came back with a restored database)"
# a failed run must not stop the schedule
_RECOVERABLE = (OSError, RuntimeError, ValueError, LookupError, SQLAlchemyError)


def next_run(now: dt.datetime, hour: int, minute: int) -> dt.datetime:
    """Next UTC occurrence of ``hour:minute`` strictly after ``now``."""
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += dt.timedelta(days=1)
    return candidate


async def recover(now: dt.datetime) -> None:
    """Close what a previous process left open: ``running`` rows never finish, and an old ``queued`` request is no longer wanted."""
    async with session_factory()() as session:
        await session.execute(update(BackupRun).where(BackupRun.status == "running").values(status="failed", details=INTERRUPTED))
        await session.execute(
            update(BackupRun)
            .where(BackupRun.status == "queued", BackupRun.created_at < now - QUEUE_EXPIRY)
            .values(status="failed", details="the request expired before the backup service could run it")
        )
        await session.commit()


async def run_queued() -> bool:
    """Fulfil the oldest "back up now" request. True when there was one."""
    async with session_factory()() as session:
        run = await session.scalar(
            select(BackupRun).where(BackupRun.status == "queued", BackupRun.target == "melorin").order_by(BackupRun.created_at).limit(1)
        )
        if run is None:
            return False
        run_id, note = run.id, run.note
    result = await jobs.backup_job(kind="manual", note=note, run_id=run_id)
    log.info("requested backup finished: %s", result or "postponed (another backup is running)")
    return True


async def run_scheduled(now: dt.datetime) -> bool:
    async with session_factory()() as session:
        policy = await backup_policy.load(session)
        recent = await session.execute(
            select(BackupRun.created_at, BackupRun.finished_at)
            .where(BackupRun.target == "melorin", BackupRun.kind == "scheduled")
            .order_by(BackupRun.created_at.desc())
            .limit(_RECENT_ATTEMPTS)
        )
        scheduled = [(aware(started), aware(finished)) for started, finished in recent]
        last_success = await session.scalar(
            select(func.max(BackupRun.created_at)).where(BackupRun.target == "melorin", BackupRun.status.in_(("succeeded", "partial")))
        )
    backup_policy.mirror(policy)
    if not is_due(now, policy, scheduled, aware(last_success)):
        return False
    log.info("scheduled backup finished: %s", await jobs.backup_job(kind="scheduled"))
    return True


def heartbeat() -> None:
    """The admin panel shows "backup service not running" when this file goes stale."""
    try:
        folder = Path(get_settings().backup_dir)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / HEARTBEAT_FILE).touch()
    except OSError as exc:
        log.warning("could not write the heartbeat: %s", exc)


async def tick(now: dt.datetime) -> None:
    heartbeat()
    if not await run_queued():
        await run_scheduled(now)


async def _guarded(what: str, step: Callable[[], Awaitable[object]]) -> None:
    try:
        await step()
    except _RECOVERABLE:
        log.exception("%s crashed", what)


async def run_forever(stop: asyncio.Event, clock: Callable[[], dt.datetime] | None = None) -> None:
    now_fn = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    await _guarded("recovery", lambda: recover(now_fn()))
    panel_at = next_run(now_fn(), *PANEL_SLOT)
    while not stop.is_set():
        await _guarded("backup", lambda: tick(now_fn()))
        if now_fn() >= panel_at:
            panel_at = next_run(now_fn(), *PANEL_SLOT)
            await _guarded("panel_backup", jobs.panel_backup_job)
        try:
            await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
        except asyncio.TimeoutError:
            pass


async def run_with_metrics(stop: asyncio.Event, clock: Callable[[], dt.datetime] | None = None) -> None:
    """Expose this dedicated process's job counters while its scheduler is alive."""
    from melorin.worker.metrics_server import start_metrics_server, stop_metrics_server

    ctx: dict[str, object] = {}
    await start_metrics_server(ctx)
    try:
        await run_forever(stop, clock)
    finally:
        await stop_metrics_server(ctx)


async def main() -> None:
    get_settings()  # fail fast on bad configuration, like the API and Worker
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await run_with_metrics(stop)


if __name__ == "__main__":
    asyncio.run(main())
