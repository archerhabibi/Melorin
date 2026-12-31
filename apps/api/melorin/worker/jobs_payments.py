"""Payment jobs: bank-SMS reconcile and receipt grace."""

import functools
import logging

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from melorin.core.db import session_factory
from melorin.core.errors import AppError
from melorin.modules.panel_integrations.adapters.lifecycle import close_adapter
from melorin.worker.wrap import item_failed, tracked_job

_close_strict = functools.partial(close_adapter, strict=True)  # worker jobs keep raising on close failure
log = logging.getLogger("melorin.jobs")


@tracked_job
async def bank_sms_reconcile_job(ctx=None):
    """Safety net for card-to-card auto verification: pair open deposit SMS with receipts uploaded later or whose
    inline match failed. Idempotent; the wallet credit is protected by the ledger idempotency key."""
    from melorin.kernel.models.payments import BankSmsSource
    from melorin.kernel.models.stores import Store
    from melorin.modules.payments import bank_sms

    total = 0
    async with session_factory()() as s:
        ids = (
            await s.scalars(select(BankSmsSource.store_id).where(BankSmsSource.is_enabled.is_(True), BankSmsSource.auto_verify.is_(True)))
        ).all()
        for store_id in ids:
            try:
                store = await s.get(Store, store_id)
                if store:
                    total += (await bank_sms.reconcile_store(s, store))["matched"]
            except Exception:
                await s.rollback()
                item_failed("bank_sms_reconcile_job")
                log.warning("bank sms reconcile failed store=%s", store_id, exc_info=True)
    return total


@tracked_job
async def receipt_grace_job(ctx=None):
    """Time-boxed manual review: credit provisionally (and flag for fast review) every card-to-card receipt that
    waited longer than the store's grace minutes. Runs every minute; idempotent."""
    from melorin.modules.payments import provisional

    async with session_factory()() as s:
        try:
            n = await provisional.sweep(s)
        except Exception:
            await s.rollback()
            item_failed("receipt_grace_job")
            log.warning("receipt grace sweep failed", exc_info=True)
            return 0
        if n:
            log.info("receipt grace: provisional credits=%s", n)
        return n


@tracked_job
async def refund_recovery_job(ctx=None):
    """Finish refunds whose gateway call succeeded but whose ledger step never committed (crash between the two), and
    park refunds with an unknown gateway outcome in manual_review. Idempotent; never calls the gateway."""
    from melorin.modules.payments import service

    async with session_factory()() as s:
        try:
            out = await service.recover_refunds(s)
        except (SQLAlchemyError, AppError):
            await s.rollback()
            item_failed("refund_recovery_job")
            log.warning("refund recovery failed", exc_info=True)
            return 0
        if out["finalized"] or out["manual_review"]:
            log.warning("refund recovery: %s", out)
        return out["finalized"] + out["manual_review"]


@tracked_job
async def account_return_recovery_job(ctx=None):
    """Restore accounts whose return stopped mid-way with no money moved. Idempotent."""
    from melorin.modules.orders.service.account_return import recover_stranded_returns

    async with session_factory()() as s:
        try:
            recovered = await recover_stranded_returns(s)
        except (SQLAlchemyError, AppError):
            await s.rollback()
            item_failed("account_return_recovery_job")
            log.warning("account return recovery failed", exc_info=True)
            return 0
        if recovered:
            log.warning("account return recovery: queued %s stranded returns", recovered)
        return recovered


@tracked_job
async def payment_inquiry_reconcile_job(ctx=None):
    """Ask the gateway about old pending payments whose callback never arrived. Inquiry is read-only; only the shared
    verify path can credit (idempotent). Ambiguous or stale cases are flagged ``needs_review``. Never raises."""
    from melorin.modules.payments import service

    async with session_factory()() as s:
        try:
            from melorin.core.metrics import set_alert, set_gauge

            out = await service.reconcile_pending_gateway_payments(s)
            backlog = await service.reconciliation_backlog(s)
            set_gauge("melorin_payment_reconciliation_needs_review", float(backlog["needs_review"]))
            set_gauge("melorin_payment_reconciliation_stale_pending", float(backlog["stale_pending"]))
            set_alert(
                "MelorinPaymentReconciliationNeedsReview",
                backlog["needs_review"] > 0,
                summary="Gateway payments require manual reconciliation",
                severity="critical",
                details=str(backlog["needs_review"]),
            )
            set_alert(
                "MelorinPaymentReconciliationStalePending",
                backlog["stale_pending"] > 0,
                summary="Gateway payments remain pending beyond 24 hours",
                severity="warning",
                details=str(backlog["stale_pending"]),
            )
        except (SQLAlchemyError, AppError):
            await s.rollback()
            item_failed("payment_inquiry_reconcile_job")
            log.warning("payment inquiry reconcile failed", exc_info=True)
            return 0
        if out["verified"] or out["failed"] or out["needs_review"]:
            log.warning("payment inquiry reconcile: %s", out)
        return out["verified"] + out["failed"] + out["needs_review"]


@tracked_job
async def ledger_audit_job(ctx=None):
    """Daily read-only ledger check: unbalanced transactions, wallet balance drift, reversal mismatches. Logs an error
    (alert on it) and returns the number of findings; never writes and never raises."""
    from melorin.modules.wallet import service as wallet

    async with session_factory()() as s:
        try:
            from melorin.core.metrics import set_alert, set_gauge

            page_size = 100
            offset = 0
            totals = {"unbalanced_transactions": 0, "wallet_drift": 0, "reversal_mismatch": 0}
            while True:
                out = await wallet.ledger_audit(s, limit=page_size, offset=offset)
                page = {key: len(out[key]) for key in totals}
                for key, count in page.items():
                    totals[key] += count
                if all(count < page_size for count in page.values()):
                    break
                offset += page_size
            findings = sum(totals.values())
            set_gauge("melorin_ledger_audit_findings", float(findings))
            set_gauge("melorin_ledger_unbalanced_transactions", float(totals["unbalanced_transactions"]))
            set_gauge("melorin_ledger_wallet_drift", float(totals["wallet_drift"]))
            set_gauge("melorin_ledger_reversal_mismatch", float(totals["reversal_mismatch"]))
            set_alert(
                "MelorinFinancialAuditFailed",
                findings > 0,
                summary="Financial reconciliation found inconsistent records",
                severity="critical",
                details=str(totals),
            )
        except (SQLAlchemyError, AppError):
            await s.rollback()
            item_failed("ledger_audit_job")
            log.warning("ledger audit failed", exc_info=True)
            return 0
        if findings:
            log.error("LEDGER AUDIT FAILED: %s", totals)
        return findings
