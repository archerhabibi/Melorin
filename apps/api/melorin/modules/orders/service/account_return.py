"""Core customer-return saga: disable, re-read final usage, partial refund, then remove the account from its panel.

All customer channels call this service. A pre-refund failure restores the exact pre-request panel state; a post-refund
failure leaves the account disabled and retries final panel cleanup through the transactional outbox.
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import audit, events, settings_store, store_team
from melorin.core.db import utcnow
from melorin.core.errors import AppError, NotFound
from melorin.core.scope import StoreScope
from melorin.domain.order_state import InvalidTransition, OrderStatus, VpnSource, VpnStatus, set_vpn_status
from melorin.domain.timeutil import aware
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.stores import Store
from melorin.kernel.models.vpn import AccountReturn, Panel, VpnAccount
from melorin.modules.catalog import allocation, service as catalog
from melorin.modules.panel_integrations import capabilities as panel_caps
from melorin.modules.panel_integrations.adapters.base import PanelError, supports
from melorin.modules.panel_integrations.adapters.lifecycle import close_adapter
from melorin.modules.panel_integrations.adapters.registry import build_adapter, seed_adapter
from melorin.modules.vpn_accounts import returns as return_policy
from melorin.modules.wallet import service as wallet
from melorin.modules.orders.service.base import S, transition
from melorin.modules.orders.service.store_money import ensure_platform_store

REASONS = {"not_connecting", "slow_speed", "wrong_purchase", "other"}
PENDING_STATES = {"requested", "disabling", "pending_admin", "refunding", "restoring", "restore_failed"}
_TERMINAL_STATES = {"refunded", "rejected"}
# What a failing restore can realistically raise. Anything else is a bug: it propagates, and recover_stranded_returns
# picks the row up later.
_RESTORE_ERRORS = (AppError, PanelError, InvalidTransition, SQLAlchemyError, httpx.HTTPError, OSError, ValueError)
# A saga still between its commits after this long belongs to a process that is gone.
STRANDED_AFTER = dt.timedelta(minutes=15)
_PANEL_STATUS_TO_VPN = {
    "active": VpnStatus.ACTIVE,
    "disabled": VpnStatus.SUSPENDED,
    "expired": VpnStatus.EXPIRED,
    "limited": VpnStatus.LIMITED,
}


def _status_value(value) -> str:
    return str(getattr(value, "value", value))


def _parse_dt(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    parsed = dt.datetime.fromisoformat(value)
    return parsed.replace(tzinfo=dt.UTC) if parsed.tzinfo is None else parsed


def _snapshot_panel(remote) -> dict[str, Any]:
    return {
        "status": str(remote.status),
        "remote_status": remote.remote_status,
        "expire_at": remote.expire_at.isoformat() if remote.expire_at else None,
        "traffic_limit_bytes": int(remote.traffic_limit_bytes or 0),
        "traffic_used_bytes": int(remote.traffic_used_bytes or 0),
    }


def _snapshot_local(account: VpnAccount) -> dict[str, Any]:
    return {
        "status": _status_value(account.status),
        "sold_expires_at": account.sold_expires_at.isoformat() if account.sold_expires_at else None,
        "sold_traffic_bytes": int(account.sold_traffic_bytes or 0),
    }


def _policy_from_snapshot(snapshot: dict | None) -> return_policy.ReturnPolicy:
    values = snapshot or {}
    return return_policy.ReturnPolicy(
        max_days=int(values.get("max_days", return_policy.RETURN_MAX_DAYS)),
        max_usage_percent=int(values.get("max_usage_percent", return_policy.RETURN_MAX_USAGE_PERCENT)),
        free_mb=int(values.get("free_mb", return_policy.RETURN_FREE_MB)),
        auto_limit=int(values.get("auto_limit", return_policy.RETURN_AUTO_LIMIT)),
        window_days=int(values.get("window_days", return_policy.RETURN_WINDOW_DAYS)),
    )


async def _open_panel(session: AsyncSession, account: VpnAccount):
    panel = await session.get(Panel, account.panel_id) if account.panel_id else None
    if panel is None or not panel.is_enabled:
        raise AppError("RETURN_PANEL_UNAVAILABLE", "پنل مقصد در دسترس نیست؛ فعلاً امکان مرجوعی وجود ندارد.", 503)
    if not panel_caps.capabilities_of(panel).has("suspend"):
        raise AppError("RETURN_PANEL_CANNOT_DISABLE", "پنل مقصد از غیرفعال‌سازی موقت پشتیبانی نمی‌کند؛ مرجوعی خودکار امن نیست.", 409)
    adapter = build_adapter(panel)
    seed_adapter(adapter, panel)
    if not supports(adapter, "suspend"):
        await close_adapter(adapter)
        raise AppError("RETURN_PANEL_CANNOT_DISABLE", "اتصال پنل امکان غیرفعال‌سازی موقت اکانت را تأیید نمی‌کند.", 409)
    ready = False
    try:
        if not await adapter.health_check():
            raise AppError("RETURN_PANEL_UNAVAILABLE", "پنل مقصد پاسخ‌گو نیست؛ بعداً دوباره تلاش کنید.", 503)
        remote = await adapter.get_account(account.username)
        if remote is None:
            raise AppError("RETURN_PANEL_ACCOUNT_MISSING", "اکانت در پنل مقصد پیدا نشد؛ برای بررسی با پشتیبانی تماس بگیرید.", 409)
        if remote.status not in _PANEL_STATUS_TO_VPN:
            raise AppError("RETURN_PANEL_STATE_UNKNOWN", "وضعیت اکانت در پنل قابل تشخیص نیست؛ مرجوعی متوقف شد.", 409)
        ready = True
        return panel, adapter, remote
    finally:
        if not ready:
            await close_adapter(adapter)


async def _renewed(session: AsyncSession, account_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(
            select(Order.id)
            .where(
                Order.vpn_account_id == account_id,
                Order.kind == "renewal",
                Order.status.not_in((S.CANCELLED, S.REFUNDED, S.PAYMENT_FAILED)),
            )
            .limit(1)
        )
    )


async def _account_and_order(session: AsyncSession, scope: StoreScope, account_id: uuid.UUID, *, lock: bool = False):
    account = await scope.lock(session, VpnAccount, account_id) if lock else await scope.get(session, VpnAccount, account_id, "اکانت VPN")
    if account is None:
        raise NotFound("اکانت VPN")
    order = await session.get(Order, account.order_id, with_for_update=lock, populate_existing=lock)
    if order is None or not scope.owns(order):
        raise NotFound("سفارش")
    return account, order


async def preview_return(session: AsyncSession, scope: StoreScope, account_id: uuid.UUID) -> dict:
    """Approximate refund shown before the customer chooses a reason and confirms."""
    account, order = await _account_and_order(session, scope, account_id)
    policy = await return_policy.configured_policy(session)
    existing = await session.scalar(select(AccountReturn).where(AccountReturn.order_id == order.id))
    if existing and existing.status in PENDING_STATES | _TERMINAL_STATES:
        raise AppError("RETURN_ALREADY_REQUESTED", "برای این اکانت قبلاً درخواست مرجوعی ثبت شده است.", 409)
    _panel, adapter, remote = await _open_panel(session, account)
    try:
        if account.status != _PANEL_STATUS_TO_VPN[remote.status]:
            raise AppError("RETURN_PANEL_STATE_MISMATCH", "وضعیت اکانت با پنل مقصد همگام نیست؛ ابتدا همگام‌سازی لازم است.", 409)
        eligibility = return_policy.evaluate(
            account,
            order,
            renewed=await _renewed(session, account.id),
            used_bytes=int(remote.traffic_used_bytes or 0),
            policy=policy,
        )
        eligibility.raise_if_not_ok()
        used = int(remote.traffic_used_bytes or 0)
        limit = int(account.sold_traffic_bytes or 0)
        deduction, refund = return_policy.calculate_refund(
            paid_amount=int(order.total), used_bytes=used, limit_bytes=limit, free_bytes=policy.free_bytes
        )
        return {
            "eligible": True,
            "estimated": True,
            "estimated_refund": refund,
            "estimated_deduction": deduction,
            "currency": order.currency,
            "usage_bytes": used,
            "limit_bytes": limit,
            "free_mb": policy.free_mb,
            "max_usage_percent": policy.max_usage_percent,
            "max_days": policy.max_days,
            "notice": "مبلغ نهایی پس از غیرفعال‌سازی اکانت و خواندن مصرف نهایی محاسبه می‌شود.",
        }
    finally:
        await close_adapter(adapter)


async def _restore_remote(session: AsyncSession, row: AccountReturn, account: VpnAccount, adapter) -> str:
    """Restore the original panel state and original expiry/usage; never start a fresh service period."""
    snapshot = row.panel_snapshot or {}
    original = str(snapshot.get("status") or "")
    if original not in _PANEL_STATUS_TO_VPN:
        raise AppError("RETURN_RESTORE_SNAPSHOT_MISSING", "وضعیت اولیه پنل برای بازیابی موجود نیست.", 409)
    if original == "disabled":
        await adapter.suspend_account(account.username)
    else:
        await adapter.resume_account(account.username)
    restored = await adapter.get_account(account.username)
    if restored is None:
        raise AppError("RETURN_RESTORE_ACCOUNT_MISSING", "اکانت برای بازیابی در پنل پیدا نشد.", 409)

    expire_at = _parse_dt(snapshot.get("expire_at"))
    limit = int(snapshot.get("traffic_limit_bytes") or row.limit_bytes or 0)
    used = int(snapshot.get("traffic_used_bytes") or row.used_bytes or 0)
    expected = original
    if original != "disabled":
        # If time or usage naturally crossed a boundary during manager review, preserve the original values and let the
        # panel derive EXPIRED/LIMITED. The service is never extended from the review date.
        if expire_at is not None and expire_at <= utcnow():
            expected = "expired"
        elif limit > 0 and used >= limit:
            expected = "limited"
        if restored.status != expected and expire_at is not None and limit > 0:
            await adapter.extend_account(
                account.username,
                expire_at=expire_at,
                traffic_bytes=limit,
                operation_id=f"account-return-restore:{row.id}",
            )
            restored = await adapter.get_account(account.username)
            if restored is None:
                raise AppError("RETURN_RESTORE_ACCOUNT_MISSING", "اکانت پس از بازیابی در پنل پیدا نشد.", 409)
    if restored.status != expected:
        raise AppError("RETURN_RESTORE_STATE_MISMATCH", "پنل نتوانست وضعیت، تاریخ انقضا و مصرف قبلی اکانت را بازیابی کند.", 409)
    set_vpn_status(account, _PANEL_STATUS_TO_VPN[restored.status], source=VpnSource.RETURN)
    return restored.status


async def _restore_or_queue(session: AsyncSession, return_id: uuid.UUID, *, target_status: str, reason: str, adapter=None) -> AccountReturn:
    """Compensate before-money failures. If the panel remains unavailable, queue an idempotent restore retry."""
    await session.rollback()
    row = await session.get(AccountReturn, return_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise NotFound("درخواست مرجوعی")
    account = await session.get(VpnAccount, row.vpn_account_id, with_for_update=True, populate_existing=True)
    if account is None:
        raise NotFound("اکانت VPN")
    owned_adapter = adapter is None
    try:
        if adapter is None:
            _panel, adapter, _remote = await _open_panel(session, account)
        await _restore_remote(session, row, account, adapter)
        row.status = target_status
        row.restore_target_status = None
        row.error = reason[:1000]
        row.updated_at = utcnow()
        if target_status == "rejected":
            row.completed_at = utcnow()
        body = (
            "درخواست مرجوعی توسط مدیر رد شد؛ وضعیت قبلی اکانت، تاریخ انقضا و مصرف آن بازیابی شد و مبلغی جابه‌جا نشد."
            if target_status == "rejected"
            else "مرجوعی انجام نشد؛ اکانت با وضعیت قبلی بازیابی شد و مبلغی از کیف پول جابه‌جا نشد."
        )
        await events.emit_user_notice(
            session,
            row.user_id,
            row.store_id,
            "account_return",
            "نتیجه درخواست مرجوعی",
            body,
            dedup_key=f"notify:account-return-restored:{row.id}:{target_status}",
        )
        audit.record(
            session,
            "account_return.restored",
            actor_type="system",
            entity_type="account_return",
            entity_id=row.id,
            store_id=row.store_id,
            data={"target_status": target_status, "reason": reason[:300]},
        )
        await session.commit()
        return row
    except _RESTORE_ERRORS as exc:
        await session.rollback()
        row = await session.get(AccountReturn, return_id, with_for_update=True, populate_existing=True)
        if row is None:
            raise
        row.status = "restore_failed"
        row.restore_target_status = target_status
        row.error = f"{reason}; restore: {type(exc).__name__}: {str(exc)[:500]}"[:1000]
        row.updated_at = utcnow()
        await events.emit(
            session,
            events.ACCOUNT_RETURN_RESTORE,
            {"account_return_id": row.id},
            dedup_key=f"account-return-restore:{row.id}:{row.attempts}",
        )
        await events.emit_user_notice(
            session,
            row.user_id,
            row.store_id,
            "account_return",
            "بازیابی اکانت در حال پیگیری است",
            "به دلیل اختلال موقت پنل، بازیابی اکانت هنوز تأیید نشده است. هیچ مبلغی جابه‌جا نشده و سیستم تا بازیابی وضعیت قبلی به‌صورت خودکار تلاش می‌کند.",
            dedup_key=f"notify:account-return-restore-pending:{row.id}",
        )
        audit.record(
            session,
            "account_return.restore_retry_queued",
            actor_type="system",
            entity_type="account_return",
            entity_id=row.id,
            store_id=row.store_id,
            data={"target_status": target_status, "error": type(exc).__name__},
        )
        await session.commit()
        return row
    finally:
        if owned_adapter and adapter is not None:
            await close_adapter(adapter)


async def _tell_resellers(session: AsyncSession, row: AccountReturn, body: str) -> None:
    """A reseller store's waiting return is its reseller's to decide: every account that runs the store hears of it in the
    store bot, with the button that opens the queue."""
    store = await session.get(Store, row.store_id)
    if store is None or store.kind != "reseller":
        return
    button = None
    if not await settings_store.bot_management_on(session):
        body = f"{body}\n\n{settings_store.WEB_PANEL_HINT}"
    elif store.bot_token_enc:
        button = {"inline_keyboard": [[{"text": "↩️ بررسی مرجوعی‌ها", "callback_data": "mg:returns"}]]}
    for user_id in await store_team.reseller_user_ids(session, store):
        await events.emit_user_notice(
            session,
            user_id,
            store.id,
            "account_return",
            "🕒 درخواست مرجوعی منتظر تصمیم شماست",
            body,
            dedup_key=f"notify:account-return-review:{row.id}:{user_id}",
            reply_markup=button,
        )


async def request_return(session: AsyncSession, scope: StoreScope, account_id: uuid.UUID, *, reason: str, confirm: bool) -> AccountReturn:
    """Create and run a customer return. Repeated taps return the same saga row; money moves once."""
    if not confirm:
        raise AppError("RETURN_CONFIRMATION_REQUIRED", "برای ثبت مرجوعی باید تأیید نهایی را انجام دهید.", 400)
    if reason not in REASONS:
        raise AppError("RETURN_REASON_INVALID", "دلیل مرجوعی معتبر نیست.", 400)
    account, order = await _account_and_order(session, scope, account_id, lock=True)
    await session.scalar(select(User.id).where(User.id == scope.user_id).with_for_update())
    existing = await session.scalar(select(AccountReturn).where(AccountReturn.order_id == order.id).with_for_update())
    if existing and existing.status in PENDING_STATES | _TERMINAL_STATES:
        return existing
    if existing and existing.status != "failed":
        raise AppError("RETURN_NOT_RETRYABLE", "درخواست مرجوعی در وضعیت قابل تکرار نیست.", 409)

    policy = await return_policy.configured_policy(session)
    renewed = await _renewed(session, account.id)
    _panel, adapter, remote = await _open_panel(session, account)
    try:
        if account.status != _PANEL_STATUS_TO_VPN[remote.status]:
            raise AppError("RETURN_PANEL_STATE_MISMATCH", "وضعیت اکانت با پنل مقصد همگام نیست؛ ابتدا همگام‌سازی لازم است.", 409)
        initial_used = int(remote.traffic_used_bytes or 0)
        return_policy.evaluate(account, order, renewed=renewed, used_bytes=initial_used, policy=policy).raise_if_not_ok()
        count = await return_policy.recent_return_count(session, scope.user_id, scope.store_id, now=utcnow(), policy=policy)
        automatic = count < policy.auto_limit
        now = utcnow()
        if existing is None:
            row = AccountReturn(
                user_id=scope.user_id,
                store_id=scope.store_id,
                order_id=order.id,
                vpn_account_id=account.id,
                status="disabling",
                requested_at=now,
                restore_target_status="failed",
                reason=reason,
                automatic=automatic,
                used_bytes=initial_used,
                limit_bytes=int(account.sold_traffic_bytes or 0),
                free_bytes=policy.free_bytes,
                previous_state=_snapshot_local(account),
                panel_snapshot=_snapshot_panel(remote),
                settings_snapshot=policy.snapshot(),
                attempts=1,
                updated_at=now,
            )
            session.add(row)
        else:
            row = existing
            row.status, row.requested_at, row.restore_target_status = "disabling", now, "failed"
            row.reason, row.automatic = reason, automatic
            row.used_bytes, row.limit_bytes, row.free_bytes = initial_used, int(account.sold_traffic_bytes or 0), policy.free_bytes
            row.previous_state, row.panel_snapshot, row.settings_snapshot = (
                _snapshot_local(account),
                _snapshot_panel(remote),
                policy.snapshot(),
            )
            row.amount = row.deducted_amount = 0
            row.refund_ledger_tx_id = row.reseller_cost_refund_tx_id = None
            row.panel_disabled_at = row.panel_deleted_at = row.completed_at = None
            row.reviewed_by = row.reviewed_at = row.rejection_reason = None
            row.error = None
            row.attempts = int(row.attempts or 0) + 1
            row.updated_at = now
        await session.commit()
        return_id = row.id

        settled = False  # True once the saga reached a committed resting state
        try:
            await adapter.suspend_account(account.username)
            disabled = await adapter.get_account(account.username)
            if disabled is None or disabled.status != "disabled":
                raise AppError("RETURN_DISABLE_UNCONFIRMED", "غیرفعال‌سازی اکانت در پنل تأیید نشد.", 503)
            set_vpn_status(account, VpnStatus.SUSPENDED, source=VpnSource.RETURN)
            row.panel_disabled_at = utcnow()
            row.used_bytes = int(disabled.traffic_used_bytes or 0)
            row.limit_bytes = int(account.sold_traffic_bytes or 0)
            row.status, row.updated_at = "disabling", utcnow()
            await session.commit()

            final_used = int(disabled.traffic_used_bytes or 0)
            final_eligibility = return_policy.evaluate(
                account, order, renewed=await _renewed(session, account.id), used_bytes=final_used, policy=policy
            )
            if not final_eligibility.ok:
                await _restore_or_queue(
                    session,
                    return_id,
                    target_status="failed",
                    reason=final_eligibility.message or "شرایط مرجوعی پس از توقف اکانت برقرار نبود.",
                    adapter=adapter,
                )
                raise AppError(
                    final_eligibility.code or "RETURN_FINAL_CHECK_FAILED", final_eligibility.message or "شرایط مرجوعی برقرار نیست.", 409
                )

            deduction, refund_amount = return_policy.calculate_refund(
                paid_amount=int(order.total),
                used_bytes=final_used,
                limit_bytes=int(account.sold_traffic_bytes or 0),
                free_bytes=policy.free_bytes,
            )
            row.amount, row.deducted_amount = refund_amount, deduction
            row.used_bytes, row.free_bytes, row.updated_at = final_used, policy.free_bytes, utcnow()
            if not automatic:
                row.status, row.restore_target_status = "pending_admin", "rejected"
                await session.commit()
                await events.emit_user_notice(
                    session,
                    row.user_id,
                    row.store_id,
                    "account_return",
                    "درخواست مرجوعی ثبت شد",
                    "درخواست شما برای بررسی فروشگاه ثبت شد. تا پایان بررسی، اکانت غیرفعال می‌ماند و امکان تمدید یا ثبت درخواست مجدد وجود ندارد.",
                    dedup_key=f"notify:account-return-pending:{row.id}",
                )
                await events.emit(
                    session,
                    events.EVENT_CENTER,
                    {
                        "store_id": row.store_id,
                        "topic": "orders",
                        "text": f"🕒 درخواست مرجوعی در انتظار تأیید است\nاکانت: {account.username}\nسفارش: {order.number}\nمبلغ تقریبی برگشت: {refund_amount:,} {order.currency}",
                    },
                    dedup_key=f"ec:account-return-pending:{row.id}",
                )
                await _tell_resellers(
                    session, row, f"اکانت: {account.username}\nسفارش: {order.number}\nمبلغ تقریبی برگشت: {refund_amount:,} {order.currency}"
                )
                await session.commit()
                settled = True
                return row

            async with session.begin_nested():
                await _commit_refund(session, row, account, order, refund_amount, deduction, actor_id=None)
            await session.commit()
            settled = True
            return row
        finally:
            if not settled:
                exc = sys.exc_info()[1]
                await session.rollback()
                current = await session.get(AccountReturn, return_id, populate_existing=True)
                if current is not None and current.status not in {
                    "pending_admin",
                    "refunding",
                    "refunded",
                    "rejected",
                    "failed",
                    "restore_failed",
                }:
                    await _restore_or_queue(
                        session,
                        return_id,
                        target_status="failed",
                        reason=f"return failed before refund: {type(exc).__name__}: {str(exc)[:400]}",
                        adapter=adapter,
                    )
    finally:
        await close_adapter(adapter)


async def _commit_refund(
    session: AsyncSession,
    row: AccountReturn,
    account: VpnAccount,
    order: Order,
    refund_amount: int,
    deduction: int,
    *,
    actor_id: uuid.UUID | None,
    actor_type: str = "system",
) -> None:
    """Atomic financial step. Called only after a fresh post-disable usage reading passed every rule."""
    # The saga commits between its steps, so read again, locked, before any money moves.
    for stale in (row, account, order):
        await session.refresh(stale, with_for_update=True)
    if row.status != "disabling":
        raise AppError("RETURN_STATE_CHANGED", "وضعیت درخواست مرجوعی تغییر کرده است.", 409)
    if order.status != OrderStatus.COMPLETED:
        raise AppError("RETURN_ORDER_STATE_CHANGED", "وضعیت سفارش تغییر کرده و مرجوعی قابل انجام نیست.", 409)
    if account.status != VpnStatus.SUSPENDED:
        raise AppError("RETURN_ACCOUNT_NOT_DISABLED", "اکانت پیش از استرداد باید در پنل غیرفعال باشد.", 409)
    if await _renewed(session, account.id):
        raise AppError("RETURN_RENEWED", "اکانت دارای تمدید مستردنشده است و قابل مرجوعی نیست.", 409)
    payment_tx = await wallet.find_tx(session, f"order:{order.id}:payment")
    if payment_tx is None:
        raise AppError("RETURN_PAYMENT_LEDGER_MISSING", "تراکنش پرداخت سفارش پیدا نشد؛ مرجوعی متوقف شد.", 409)
    customer_reversal, actual_refund = await wallet.partial_reverse(
        session,
        payment_tx,
        key=f"account-return:{row.id}:customer",
        numerator=refund_amount,
        denominator=int(order.total),
        kind="account_return_refund",
        actor_id=actor_id,
        memo=f"استرداد جزئی مرجوعی اکانت {order.number}",
    )
    if actual_refund != refund_amount:
        raise AppError("RETURN_REFUND_AMOUNT_MISMATCH", "مبلغ تراکنش استرداد با مبلغ محاسبه‌شده برابر نیست.", 409)

    cost_tx = await wallet.find_tx(session, f"order:{order.id}:reseller_cost")
    cost_refund = 0
    cost_reversal_id = None
    if cost_tx is not None:
        cost_reversal, cost_refund = await wallet.partial_reverse(
            session,
            cost_tx,
            key=f"account-return:{row.id}:reseller-cost",
            numerator=refund_amount,
            denominator=int(order.total),
            kind="account_return_reseller_cost",
            actor_id=actor_id,
            memo=f"برگشت متناسب هزینه نمایندگی سفارش {order.number}",
        )
        cost_reversal_id = cost_reversal.id
    elif int(order.reseller_cost or 0) > 0:
        raise AppError("RETURN_RESELLER_LEDGER_MISSING", "تراکنش هزینه نمایندگی پیدا نشد؛ مرجوعی متوقف شد.", 409)

    await catalog.release_redemption(session, order.id)
    await allocation.release_place(session, order.id)
    order.refunded_total = int(order.refunded_total or 0) + refund_amount
    order.reseller_cost_refunded = int(order.reseller_cost_refunded or 0) + cost_refund
    await transition(session, order, S.REFUND_PENDING, reason="account_return", actor_id=actor_id)
    final_status = S.REFUNDED if refund_amount >= int(order.total) else S.PARTIALLY_REFUNDED
    await transition(session, order, final_status, reason="account_return", actor_id=actor_id)

    row.amount, row.deducted_amount = refund_amount, deduction
    row.refund_ledger_tx_id = customer_reversal.id
    row.reseller_cost_refund_tx_id = cost_reversal_id
    row.status, row.restore_target_status = "refunding", None
    row.error, row.updated_at = None, utcnow()
    await events.emit(
        session,
        events.ACCOUNT_RETURNED,
        {
            "account_return_id": row.id,
            "order_id": order.id,
            "store_id": row.store_id,
            "user_id": row.user_id,
            "refund_amount": refund_amount,
            "deducted_amount": deduction,
            "reason": row.reason,
        },
        dedup_key=f"account-returned:{row.id}",
    )
    await events.emit(
        session,
        events.ACCOUNT_RETURN_FINALIZE,
        {"account_return_id": row.id, "store_id": row.store_id, "vpn_account_id": account.id},
        dedup_key=f"account-return-finalize:{row.id}",
    )
    audit.record(
        session,
        "account_return.refund_started",
        actor_id=actor_id,
        actor_type=actor_type,
        entity_type="account_return",
        entity_id=row.id,
        store_id=row.store_id,
        data={
            "order_id": str(order.id),
            "paid_amount": int(order.total),
            "refund_amount": refund_amount,
            "deducted_amount": deduction,
            "reseller_cost_refund": cost_refund,
            "used_bytes": row.used_bytes,
            "limit_bytes": row.limit_bytes,
        },
    )


async def _awaiting_decision(session: AsyncSession, return_id: uuid.UUID, store_id: uuid.UUID | None) -> AccountReturn:
    """The waiting request this reviewer may decide. ``store_id`` None is the platform admin, who decides for the Main Store only;
    otherwise the reviewer is that reseller store's own account and sees no other store's requests."""
    row = await session.get(AccountReturn, return_id, with_for_update=True, populate_existing=True)
    if row is None or (store_id is not None and row.store_id != store_id):
        raise NotFound("درخواست مرجوعی")
    if store_id is None:
        await ensure_platform_store(session, row.store_id)
    if row.status != "pending_admin":
        raise AppError("RETURN_NOT_PENDING", "این درخواست در انتظار تأیید نیست.", 409)
    return row


async def approve_return(
    session: AsyncSession, return_id: uuid.UUID, reviewer: User, *, store_id: uuid.UUID | None = None
) -> AccountReturn:
    actor_type = "admin" if store_id is None else "reseller"
    row = await _awaiting_decision(session, return_id, store_id)
    account = await session.get(VpnAccount, row.vpn_account_id, with_for_update=True, populate_existing=True)
    order = await session.get(Order, row.order_id, with_for_update=True, populate_existing=True)
    if account is None or order is None:
        raise NotFound("اکانت یا سفارش")
    policy = _policy_from_snapshot(row.settings_snapshot)
    _panel, adapter, remote = await _open_panel(session, account)
    try:
        if remote.status != "disabled":
            await _restore_or_queue(session, row.id, target_status="rejected", reason="اکانت در زمان بررسی غیرفعال نبود.", adapter=adapter)
            raise AppError("RETURN_ACCOUNT_NOT_DISABLED", "اکانت دیگر در پنل غیرفعال نیست؛ درخواست رد شد.", 409)
        if account.status != VpnStatus.SUSPENDED:
            set_vpn_status(account, VpnStatus.SUSPENDED, source=VpnSource.RETURN)
        used = int(remote.traffic_used_bytes or 0)
        # The purchase window is judged when the customer asked: the time a manager takes to review is not the customer's delay.
        eligibility = return_policy.evaluate(
            account,
            order,
            renewed=await _renewed(session, account.id),
            used_bytes=used,
            policy=policy,
            now=aware(row.requested_at),
        )
        if not eligibility.ok:
            await _restore_or_queue(
                session,
                row.id,
                target_status="rejected",
                reason=eligibility.message or "شرایط مرجوعی دیگر برقرار نیست.",
                adapter=adapter,
            )
            raise AppError(eligibility.code or "RETURN_FINAL_CHECK_FAILED", eligibility.message or "شرایط مرجوعی دیگر برقرار نیست.", 409)
        deduction, refund_amount = return_policy.calculate_refund(
            paid_amount=int(order.total),
            used_bytes=used,
            limit_bytes=int(account.sold_traffic_bytes or 0),
            free_bytes=policy.free_bytes,
        )
        row.reviewed_by, row.reviewed_at = reviewer.id, utcnow()
        row.used_bytes, row.amount, row.deducted_amount = used, refund_amount, deduction
        row.status, row.updated_at = "disabling", utcnow()
        await session.commit()
        settled = False
        try:
            async with session.begin_nested():
                await _commit_refund(session, row, account, order, refund_amount, deduction, actor_id=reviewer.id, actor_type=actor_type)
            await session.commit()
            settled = True
            return row
        finally:
            if not settled:
                exc = sys.exc_info()[1]
                await _restore_or_queue(
                    session,
                    row.id,
                    target_status="failed",
                    reason=f"approved refund failed before commit: {type(exc).__name__}: {str(exc)[:400]}",
                    adapter=adapter,
                )
    finally:
        await close_adapter(adapter)


async def reject_return(
    session: AsyncSession, return_id: uuid.UUID, reviewer: User, reason: str, *, store_id: uuid.UUID | None = None
) -> AccountReturn:
    row = await _awaiting_decision(session, return_id, store_id)
    row.reviewed_by, row.reviewed_at = reviewer.id, utcnow()
    row.rejection_reason = reason[:500]
    row.status, row.restore_target_status, row.updated_at = "restoring", "rejected", utcnow()
    audit.record(
        session,
        "account_return.rejected",
        actor_id=reviewer.id,
        actor_type="admin" if store_id is None else "reseller",
        entity_type="account_return",
        entity_id=row.id,
        store_id=row.store_id,
        data={"reason": reason[:400]},
    )
    await session.commit()
    return await _restore_or_queue(session, row.id, target_status="rejected", reason=f"درخواست رد شد: {reason[:400]}")


async def retry_return(
    session: AsyncSession, return_id: uuid.UUID, actor_id: uuid.UUID, *, store_id: uuid.UUID | None = None
) -> AccountReturn:
    """Queue the unfinished panel step again. No money moves here, so the platform admin may do it for any store."""
    row = await session.get(AccountReturn, return_id, with_for_update=True)
    if row is None or (store_id is not None and row.store_id != store_id):
        raise NotFound("درخواست مرجوعی")
    if row.status not in {"restore_failed", "refunding"}:
        raise AppError("RETURN_NOT_RETRYABLE", "این درخواست در وضعیت قابل تلاش مجدد نیست.", 409)
    event_name = events.ACCOUNT_RETURN_RESTORE if row.status == "restore_failed" else events.ACCOUNT_RETURN_FINALIZE
    payload = (
        {"account_return_id": row.id}
        if event_name == events.ACCOUNT_RETURN_RESTORE
        else {"account_return_id": row.id, "store_id": row.store_id, "vpn_account_id": row.vpn_account_id}
    )
    await events.emit(session, event_name, payload, dedup_key=f"admin-retry:{event_name}:{row.id}:{utcnow().timestamp()}")
    audit.record(
        session,
        "account_return.retry_requested",
        actor_id=actor_id,
        actor_type="admin" if store_id is None else "reseller",
        entity_type="account_return",
        entity_id=row.id,
        store_id=row.store_id,
        data={"status": row.status},
    )
    return row


async def list_returns(session: AsyncSession, *, status: str | None = None, store_id: uuid.UUID | None = None) -> list[dict]:
    """The review queue: what waits or is unfinished (or one status), newest first. ``store_id`` None = every store."""
    policy = await return_policy.configured_policy(session)
    since = utcnow() - dt.timedelta(days=policy.window_days)
    counts = (
        select(
            AccountReturn.user_id.label("user_id"),
            AccountReturn.store_id.label("store_id"),
            func.count(AccountReturn.id).label("returns_in_window"),
        )
        .where(AccountReturn.requested_at >= since, AccountReturn.status.in_(PENDING_STATES | {"refunded"}))
        .group_by(AccountReturn.user_id, AccountReturn.store_id)
        .subquery()
    )
    q = (
        select(AccountReturn, Order, VpnAccount, User, Store, func.coalesce(counts.c.returns_in_window, 0))
        .join(Order, Order.id == AccountReturn.order_id)
        .join(VpnAccount, VpnAccount.id == AccountReturn.vpn_account_id)
        .join(User, User.id == AccountReturn.user_id)
        .join(Store, Store.id == AccountReturn.store_id)
        .outerjoin(counts, (counts.c.user_id == AccountReturn.user_id) & (counts.c.store_id == AccountReturn.store_id))
        .order_by(AccountReturn.requested_at.desc())
        .limit(200)
    )
    q = q.where(AccountReturn.status == status) if status else q.where(AccountReturn.status.in_(PENDING_STATES - {"requested"}))
    if store_id:
        q = q.where(AccountReturn.store_id == store_id)
    return [
        {
            "id": r.id,
            "status": r.status,
            "reason": r.reason,
            "automatic": r.automatic,
            "user_id": r.user_id,
            "customer_name": u.display_name,
            "store_id": r.store_id,
            "store_name": store.name,
            "reviewer": "admin" if store.kind == "main" else "reseller",
            "account_id": a.id,
            "username": a.username,
            "order_id": o.id,
            "order_number": o.number,
            "gross_paid": o.total,
            "refund_amount": r.amount,
            "deducted_amount": r.deducted_amount,
            "currency": o.currency,
            "used_bytes": r.used_bytes,
            "limit_bytes": r.limit_bytes,
            "returns_in_window": int(count or 0),
            "requested_at": r.requested_at,
            "reviewed_at": r.reviewed_at,
            "rejection_reason": r.rejection_reason,
            "error": r.error,
        }
        for r, o, a, u, store, count in (await session.execute(q)).all()
    ]


async def restore_return(session: AsyncSession, return_id: uuid.UUID) -> AccountReturn:
    """Outbox retry for a failed compensation or admin rejection. Raises while the panel cannot be restored."""
    row = await session.get(AccountReturn, return_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise NotFound("درخواست مرجوعی")
    if row.status not in {"restoring", "restore_failed"}:
        return row
    account = await session.get(VpnAccount, row.vpn_account_id, with_for_update=True, populate_existing=True)
    if account is None:
        raise NotFound("اکانت VPN")
    target = row.restore_target_status or "failed"
    order = await session.get(Order, row.order_id, populate_existing=True)
    if order is not None and order.status == OrderStatus.REFUNDED:
        # An admin refunded the whole order meanwhile and the account is being revoked: restoring would revive it.
        row.status, row.restore_target_status, row.error = target, None, None
        row.updated_at = row.completed_at = utcnow()
        audit.record(
            session,
            "account_return.restore_skipped_refunded",
            actor_type="system",
            entity_type="account_return",
            entity_id=row.id,
            store_id=row.store_id,
            data={"target_status": target},
        )
        return row
    _panel, adapter, _remote = await _open_panel(session, account)
    try:
        await _restore_remote(session, row, account, adapter)
        row.status, row.restore_target_status, row.error = target, None, None
        row.updated_at = utcnow()
        if target == "rejected":
            row.completed_at = utcnow()
            body = f"درخواست مرجوعی سفارش رد شد ({row.rejection_reason or 'بررسی مدیر'}). وضعیت قبلی اکانت بازیابی شد و مبلغی جابه‌جا نشد."
        else:
            body = "مرجوعی انجام نشد؛ اکانت با وضعیت قبلی بازیابی شد و مبلغی از کیف پول جابه‌جا نشد."
        await events.emit_user_notice(
            session,
            row.user_id,
            row.store_id,
            "account_return",
            "نتیجه درخواست مرجوعی",
            body,
            dedup_key=f"notify:account-return-restored:{row.id}:{target}",
        )
        audit.record(
            session,
            "account_return.restored",
            actor_type="system",
            entity_type="account_return",
            entity_id=row.id,
            store_id=row.store_id,
            data={"target_status": target},
        )
        return row
    finally:
        await close_adapter(adapter)


async def recover_stranded_returns(session: AsyncSession, *, limit: int = 50) -> int:
    """Queue the restore of returns whose process stopped between two commits (restart, lost connection).

    Money moves in the same commit that takes a row out of ``disabling``, so a row still there was not refunded."""
    now = utcnow()
    rows = (
        await session.scalars(
            select(AccountReturn)
            .where(AccountReturn.status.in_(("disabling", "restoring")), AccountReturn.updated_at < now - STRANDED_AFTER)
            .order_by(AccountReturn.updated_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for row in rows:
        if row.status == "disabling":
            row.restore_target_status = "failed"  # nobody rejected it, so the customer may ask again
        row.status, row.updated_at = "restore_failed", now
        row.error = "return interrupted before any money moved; restore queued"
        await events.emit(
            session,
            events.ACCOUNT_RETURN_RESTORE,
            {"account_return_id": row.id},
            dedup_key=f"account-return-recover:{row.id}:{row.attempts}",
        )
        audit.record(
            session,
            "account_return.recovery_queued",
            actor_type="system",
            entity_type="account_return",
            entity_id=row.id,
            store_id=row.store_id,
            data={},
        )
    await _alert_stuck_returns(session, now=now, limit=limit)
    await session.commit()
    return len(rows)


async def _alert_stuck_returns(session: AsyncSession, *, now: dt.datetime, limit: int) -> None:
    """Tell the managers once about a return the automatic retries have not finished (§10.5).

    ``refunding``: the money went back but the panel account is still there. ``restore_failed``: the customer's account
    is still disabled. Both keep retrying; the alert is what brings a person to look."""
    stuck = (
        await session.execute(
            select(AccountReturn, VpnAccount.username)
            .join(VpnAccount, VpnAccount.id == AccountReturn.vpn_account_id)
            .where(AccountReturn.status.in_(("refunding", "restore_failed")), AccountReturn.updated_at < now - STRANDED_AFTER)
            .order_by(AccountReturn.updated_at)
            .limit(limit)
        )
    ).all()
    for row, username in stuck:
        problem = (
            "پول به کیف پول برگشته ولی حذف اکانت از پنل انجام نشده است"
            if row.status == "refunding"
            else "بازیابی اکانت روی پنل انجام نشده و اکانت مشتری هنوز غیرفعال است"
        )
        await events.emit(
            session,
            events.EVENT_CENTER,
            {
                "store_id": row.store_id,
                "topic": "orders",
                "text": f"⚠️ مرجوعی گیر کرده است\nاکانت: {username}\n{problem}. تلاش خودکار ادامه دارد؛ صف مرجوعی پنل مدیر را ببینید.",
            },
            dedup_key=f"ec:account-return-stuck:{row.id}:{row.status}:{row.attempts}",
        )


async def finalize_return(session: AsyncSession, return_id: uuid.UUID) -> AccountReturn:
    """Remove a disabled account after the partial refund committed; safe to retry after an already-completed deletion."""
    row = await session.get(AccountReturn, return_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise NotFound("درخواست مرجوعی")
    if row.status == "refunded":
        return row
    if row.status != "refunding":
        return row
    account = await session.get(VpnAccount, row.vpn_account_id, with_for_update=True, populate_existing=True)
    if account is None or not account.panel_id:
        raise AppError("RETURN_PANEL_MISSING", "پنل یا اکانت برای تکمیل حذف پیدا نشد.", 503)
    panel = await session.get(Panel, account.panel_id)
    if panel is None or not panel.is_enabled:
        raise AppError("RETURN_PANEL_UNAVAILABLE", "پنل برای حذف نهایی اکانت در دسترس نیست.", 503)
    adapter = build_adapter(panel)
    seed_adapter(adapter, panel)
    try:
        remote = await adapter.get_account(account.username)
        if remote is not None and remote.status != "disabled":
            if not panel_caps.capabilities_of(panel).has("suspend") or not supports(adapter, "suspend"):
                raise AppError("RETURN_ACCOUNT_NOT_DISABLED", "اکانت پیش از حذف نهایی غیرفعال نیست و پنل امکان توقف آن را ندارد.", 409)
            await adapter.suspend_account(account.username)
            remote = await adapter.get_account(account.username)
            if remote is None or remote.status != "disabled":
                raise AppError("RETURN_DISABLE_UNCONFIRMED", "غیرفعال‌سازی پیش از حذف نهایی تأیید نشد.", 503)
        if account.status != VpnStatus.SUSPENDED:
            set_vpn_status(account, VpnStatus.SUSPENDED, source=VpnSource.RETURN)
        if remote is not None:
            await adapter.revoke_account(account.username)
            remaining = await adapter.get_account(account.username)
            if remaining is not None:
                raise AppError("RETURN_DELETE_UNCONFIRMED", "حذف اکانت از پنل مقصد تأیید نشد؛ عملیات دوباره تلاش می‌شود.", 503)
        set_vpn_status(account, VpnStatus.REVOKED, source=VpnSource.RETURN)
        row.status = "refunded"
        row.panel_deleted_at = row.completed_at = row.updated_at = utcnow()
        row.error = None
        order = await session.get(Order, row.order_id)
        currency = order.currency if order else "IRT"
        await events.emit_user_notice(
            session,
            row.user_id,
            row.store_id,
            "account_return",
            "مرجوعی اکانت تکمیل شد",
            f"مبلغ {row.amount:,} {currency} به کیف پول شما برگشت داده شد. مبلغ کسرشده بابت مصرف: {row.deducted_amount:,} {currency}.",
            dedup_key=f"notify:account-return-completed:{row.id}",
        )
        if order:
            await events.emit(
                session,
                events.EVENT_CENTER,
                {
                    "store_id": row.store_id,
                    "topic": "orders",
                    "text": f"↩️ مرجوعی اکانت تکمیل شد\nسفارش: {order.number}\nبرگشت به کیف پول: {row.amount:,} {currency}\nمبلغ کسرشده و باقی‌مانده فروش: {row.deducted_amount:,} {currency}",
                },
                dedup_key=f"ec:account-return-completed:{row.id}",
            )
        audit.record(
            session,
            "account_return.completed",
            actor_type="system",
            entity_type="account_return",
            entity_id=row.id,
            store_id=row.store_id,
            data={"refund_amount": row.amount, "deducted_amount": row.deducted_amount, "panel_deleted": True},
        )
        return row
    finally:
        await close_adapter(adapter)
