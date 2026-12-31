"""ARQ + Redis worker entrypoint.

The DB outbox remains the source of truth. ARQ provides distributed scheduling,
retry isolation and horizontal workers; each claimed outbox/delivery row remains
idempotent, so a crash is safe.
"""

import asyncio
import time

from arq import cron
from arq.connections import RedisSettings

from melorin.core.config import get_settings
from melorin.core.db import session_factory
from melorin.worker.runner import claim_batch, claim_webhook_batch, process_event, process_webhook
from melorin.worker.jobs import (
    bank_sms_reconcile_job,
    receipt_grace_job,
    refund_recovery_job,
    account_return_recovery_job,
    payment_inquiry_reconcile_job,
    ledger_audit_job,
    daily_report_job,
    expiry_job,
    near_expiry_job,
    panel_event_job,
    bulk_operation_job,
    store_governance_job,
    panel_event_purge_job,
    panel_health_job,
    store_digest_job,
    panel_metrics_job,
    panel_settings_drift_job,
    panel_admin_sync_job,
    privacy_retention_job,
    reconciliation_job,
    telegram_login_gc_job,
    identity_auto_link_job,
    reseller_auto_verify_job,
    reseller_identity_recheck_job,
)
from melorin.core.metrics import set_gauge
from melorin.worker.wrap import assert_lock_backend_configured, tracked_job

TICK_CONCURRENCY = 8


async def _heartbeat(ctx):
    now = time.time()
    await ctx["redis"].set("melorin:worker:last_tick", str(now), ex=15)
    set_gauge("melorin_worker_last_tick", now)


@tracked_job(lock=False)  # each worker uses its own overlap guard; other workers can still process rows in parallel
async def poll_tick(ctx):
    guard = ctx["poll_tick_lock"]
    if guard.locked():
        # A slow batch must not make the live worker fail its heartbeat check.
        await _heartbeat(ctx)
        return {"events": 0, "deliveries": 0, "skipped": True}
    # No await separates the locked check from acquiring this uncontended lock.
    async with guard:
        async with session_factory()() as session:
            events = await claim_batch(session)
            deliveries = await claim_webhook_batch(session)
        if events or deliveries:
            gate = asyncio.Semaphore(TICK_CONCURRENCY)

            async def _bounded(process, row):
                async with gate:
                    # Construct the row coroutine only after acquiring a slot.
                    return await process(row)

            results = await asyncio.gather(
                *(_bounded(process_event, event) for event in events),
                *(_bounded(process_webhook, delivery) for delivery in deliveries),
                return_exceptions=True,
            )
            # Keep the guard until every sibling has finished, then report the failure.
            for result in results:
                if isinstance(result, BaseException):
                    raise result
        await _heartbeat(ctx)
        return {"events": len(events), "deliveries": len(deliveries)}


async def startup(ctx):
    # Polling is scheduled by ARQ cron below. Do not enqueue a chained job
    # from inside the running job: a fixed job id can stall the chain.
    from melorin.core.logging import quiet_worker_heartbeat

    ctx["poll_tick_lock"] = asyncio.Lock()  # ARQ copies this context for jobs, preserving the shared lock
    assert_lock_backend_configured()  # fail-closed locks: without a Redis URL every guarded job would be refused
    quiet_worker_heartbeat()  # arq (re)configures its loggers before startup(), so the filter is attached here (audit V-026)
    from melorin.worker.metrics_server import start_metrics_server

    await start_metrics_server(ctx)
    return None


async def shutdown(ctx):
    from melorin.channels.telegram.bot_api import close_shared_clients
    from melorin.worker.metrics_server import stop_metrics_server

    await stop_metrics_server(ctx)
    await close_shared_clients()


class WorkerSettings:
    functions = [
        poll_tick,
        daily_report_job,
        store_digest_job,
        panel_health_job,
        panel_metrics_job,
        panel_settings_drift_job,
        panel_admin_sync_job,
        panel_event_job,
        bulk_operation_job,
        store_governance_job,
        panel_event_purge_job,
        expiry_job,
        near_expiry_job,
        reconciliation_job,
        privacy_retention_job,
        bank_sms_reconcile_job,
        receipt_grace_job,
        refund_recovery_job,
        account_return_recovery_job,
        payment_inquiry_reconcile_job,
        ledger_audit_job,
        identity_auto_link_job,
        reseller_auto_verify_job,
        reseller_identity_recheck_job,
        telegram_login_gc_job,
    ]
    cron_jobs = [
        cron(poll_tick, second=set(range(0, 60, 2)), unique=True),
        # 20:30 UTC = 00:00 Tehran: the nightly Event Center report of the day that just ended.
        cron(daily_report_job, hour=20, minute=30, unique=True),
        # 20:50 UTC = 00:20 Tehran: read-only ledger audit (PRE-007); an error log means money does not add up.
        cron(ledger_audit_job, hour=20, minute=50, unique=True),
        cron(store_digest_job, hour=17, minute=0, unique=True),
        cron(panel_health_job, minute=set(range(0, 60, 2)), unique=True),
        cron(panel_settings_drift_job, minute=25, unique=True),
        cron(panel_admin_sync_job, minute={0, 15, 30, 45}, unique=True),
        cron(panel_event_job, second=set(range(3, 60, 10)), unique=True),
        cron(bulk_operation_job, second={7, 22, 37, 52}, unique=True),
        cron(store_governance_job, minute={4, 19, 34, 49}, unique=True),
        cron(panel_event_purge_job, hour=3, minute=20, unique=True),
        cron(expiry_job, minute=set(range(0, 60, 5)), unique=True),
        cron(near_expiry_job, minute=set(range(0, 60, 15)), unique=True),
        cron(reconciliation_job, minute=10, unique=True),
        cron(privacy_retention_job, hour=3, minute=0, unique=True),
        cron(telegram_login_gc_job, minute=set(range(5, 60, 30)), unique=True),
        cron(identity_auto_link_job, minute=set(range(2, 60, 10)), unique=True),
        cron(reseller_auto_verify_job, minute=set(range(0, 60, 2)), unique=True),
        cron(reseller_identity_recheck_job, minute=set(range(7, 60, 30)), unique=True),
        cron(bank_sms_reconcile_job, second={30}, unique=True),
        cron(receipt_grace_job, second={10}, unique=True),
        cron(refund_recovery_job, minute={2, 12, 22, 32, 42, 52}, second={20}, unique=True),
        cron(account_return_recovery_job, minute={6, 16, 26, 36, 46, 56}, second={40}, unique=True),
        cron(payment_inquiry_reconcile_job, minute={4, 19, 34, 49}, second={30}, unique=True),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url or "redis://localhost:6379/0")
    max_jobs = 20
    # Keep the default short: the long-running backups moved to the dedicated backup container
    # (melorin.worker.backup_main, T-R14), so no job here needs more than this.
    job_timeout = 120
    max_tries = 1
