"""Order refunds (admin-initiated and automatic after a provisioning failure)."""

import uuid
from collections.abc import Awaitable, Callable
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from melorin.core import audit, events
from melorin.core.errors import AppError
from melorin.domain.order_state import REFUNDABLE, VpnStatus
from melorin.modules.catalog import allocation
from melorin.modules.catalog import service as catalog
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import AccountReturn, VpnAccount
from melorin.modules.wallet import service as wallet
from melorin.modules.orders.service.base import S, transition
from melorin.modules.orders.service.store_money import ensure_platform_store

# A customer return still waiting for its outcome. A stuck panel restore is deliberately not listed: the admin must still
# be able to give the money back then, and ``account_return.restore_return`` will not revive a refunded account.
_RETURN_UNDECIDED = ("requested", "disabling", "pending_admin")


async def _refund(
    session: AsyncSession,
    order_id: uuid.UUID,
    *,
    actor_id,  # None for system-triggered refunds
    actor_type: str,  # "admin" | "reseller" | "system"
    reason: str | None,
    # How much of the reseller's wholesale cost goes back to him; None = all of it (platform admin, failed provisioning).
    cost_policy: Callable[[Order, VpnAccount | None], Awaitable[int]] | None = None,
) -> None:
    """Internal single-writer compensating ledger reversal. Idempotent on repeated calls."""
    order = await session.get(Order, order_id, with_for_update=True, populate_existing=True)
    if not order:
        return
    if order.status == S.REFUNDED:
        return
    if order.status not in REFUNDABLE:
        raise AppError("INVALID_ORDER_STATE", "این سفارش قابل استرداد نیست.", 409)
    if await session.scalar(
        select(AccountReturn.id).where(AccountReturn.order_id == order.id, AccountReturn.status.in_(_RETURN_UNDECIDED)).limit(1)
    ):
        raise AppError("ORDER_RETURN_OPEN", "برای این سفارش درخواست مرجوعی باز است؛ ابتدا آن را تأیید یا رد کنید.", 409)
    acc = (
        await session.get(VpnAccount, order.vpn_account_id)
        if order.vpn_account_id
        else await session.scalar(select(VpnAccount).where(VpnAccount.order_id == order.id))
    )
    if acc and order.kind == "purchase":
        active_renewal = await session.scalar(
            select(Order.id)
            .where(
                Order.vpn_account_id == acc.id,
                Order.kind == "renewal",
                Order.status.not_in((S.CANCELLED, S.REFUNDED, S.PAYMENT_FAILED)),
            )
            .limit(1)
        )
        if active_renewal:
            raise AppError(
                "ACCOUNT_HAS_UNREFUNDED_RENEWAL", "ابتدا باید سفارش تمدید این اکانت مسترد شود؛ سپس استرداد خرید اولیه امکان‌پذیر است.", 409
            )
    cost = int(order.reseller_cost or 0)
    cost_back = cost if cost_policy is None else min(cost, max(0, await cost_policy(order, acc)))  # before anything moves
    await transition(session, order, S.REFUND_PENDING, reason=reason, actor_id=actor_id)
    tx = await wallet.find_tx(session, f"order:{order.id}:payment")
    if tx:
        await wallet.reverse(
            session,
            tx,
            key=f"order:{order.id}:refund",
            kind="refund",
            actor_id=actor_id,
            memo=f"استرداد سفارش {order.number}",
        )
    cost_tx = await wallet.find_tx(session, f"order:{order.id}:reseller_cost")
    if cost_tx and cost_back > 0:
        back = dict(key=f"order:{order.id}:reseller_cost_refund", kind="reseller_cost_refund", actor_id=actor_id)
        memo = f"برگشت هزینه نمایندگی {order.number}"
        if cost_back >= cost:
            await wallet.reverse(session, cost_tx, memo=memo, **back)
        else:
            await wallet.partial_reverse(session, cost_tx, numerator=cost_back, denominator=cost, memo=memo, **back)
    await catalog.release_redemption(session, order.id)
    await allocation.release_place(session, order.id)
    order.refunded_total = int(order.total or 0)
    order.reseller_cost_refunded = cost_back
    await transition(session, order, S.REFUNDED, reason=reason, actor_id=actor_id)
    if acc and acc.status not in (VpnStatus.REVOKED, VpnStatus.ARCHIVED):
        if order.kind == "renewal" and (order.pricing_snapshot or {}).get("renewal_before"):
            await events.emit(
                session,
                events.VPN_RENEWAL_ROLLBACK,
                {"vpn_account_id": acc.id, "before": order.pricing_snapshot["renewal_before"], "mode": order.renewal_mode},
                dedup_key=f"renewal_rollback:{order.id}",
            )
        else:
            await events.emit(session, events.VPN_REVOKE, {"vpn_account_id": acc.id})
    await events.emit(
        session,
        events.ORDER_REFUNDED,
        {"order_id": order.id, "store_id": order.store_id},
        dedup_key=f"order_refunded:{order.id}",
    )
    refund_body = (
        f"ساخت اکانت سفارش {order.number} ناموفق بود و مبلغ آن به کیف پول شما برگشت داده شد."
        if actor_type == "system"
        else f"مبلغ سفارش {order.number} به کیف پول شما برگشت داده شد."
    )
    await events.emit_user_notice(session, order.user_id, order.store_id, "refund", "استرداد سفارش", refund_body)
    audit.record(
        session,
        "order.refunded",
        actor_id=actor_id,
        actor_type=actor_type,
        entity_type="order",
        entity_id=order.id,
        store_id=order.store_id,
        data={"reason": reason, "total": order.total, "reseller_cost_refunded": cost_back},
    )
    await session.commit()


async def refund(session: AsyncSession, order: Order, admin: User, reason: str | None) -> None:
    """Admin-triggered refund of a Main Store order (a reseller store's orders are refunded by the reseller)."""
    await ensure_platform_store(session, order.store_id)
    await _refund(session, order.id, actor_id=admin.id, actor_type="admin", reason=reason)


async def auto_refund(session: AsyncSession, order_id: uuid.UUID, *, reason: str | None) -> None:
    """System-triggered refund after all provisioning retries are exhausted.

    No admin action is required; the system is the actor. Admin notification
    is emitted before this call (by orders.provisioning._give_up) via PROVISIONING_FAILED.
    """
    await _refund(session, order_id, actor_id=None, actor_type="system", reason=reason)
