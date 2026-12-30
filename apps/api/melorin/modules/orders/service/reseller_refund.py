"""A reseller refunds an order of his own store.

The customer gets the whole price back into his wallet of this store (that money is the reseller's). The wholesale cost the reseller
paid the platform comes back only for what was not used, so a consumed account can never be turned into free traffic.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import NamedTuple

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core.db import utcnow
from melorin.core.errors import AppError, NotFound
from melorin.domain.order_state import OrderStatus, VpnStatus
from melorin.domain.timeutil import aware
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import AccountReturn, VpnAccount

# The package exports a function called ``refund``, so the module's names are imported from its full path.
from melorin.modules.orders.service.refund import _RETURN_UNDECIDED, _refund
from melorin.modules.vpn_accounts import live
from melorin.modules.vpn_accounts import plans
from melorin.modules.vpn_accounts import returns as return_policy

# PAID is still being built by the worker and MANUAL_REVIEW has an unknown outcome on the panel: neither is the reseller's to refund.
RESELLER_REFUNDABLE = frozenset({OrderStatus.COMPLETED, OrderStatus.PROVISIONING_FAILED})
_SOLD_KINDS = ("purchase", "renewal")

RULES = {
    "no_cost": "این سفارش هزینهٔ عمده‌ای ندارد.",
    "not_delivered": "اکانت تحویل نشده است؛ کل هزینهٔ عمده به موجودی شما برمی‌گردد.",
    "unused_volume": "هزینهٔ عمده به نسبت حجم مصرف‌نشده به موجودی شما برمی‌گردد.",
    "unused_time": "پلن نامحدود: هزینهٔ عمده به نسبت زمان باقی‌مانده برمی‌گردد.",
    "not_started": "بستهٔ تمدید هنوز شروع نشده است؛ کل هزینهٔ عمده برمی‌گردد.",
    "consumed": "این بسته مصرف شده یا مصرف آن قابل اندازه‌گیری نیست؛ هزینهٔ عمده برنمی‌گردد.",
}


class Quote(NamedTuple):
    order_id: uuid.UUID
    number: str
    currency: str
    customer_refund: int
    reseller_cost: int
    cost_returned: int
    rule: str
    message: str


async def _renewals(session: AsyncSession, account_id: uuid.UUID, *, excluding: uuid.UUID, after: dt.datetime | None = None) -> bool:
    """Was another renewal of this account ever delivered (even if refunded since)? It reset the usage the panel counts."""
    query = select(Order.id).where(
        Order.vpn_account_id == account_id, Order.kind == "renewal", Order.completed_at.is_not(None), Order.id != excluding
    )
    if after is not None:
        query = query.where(Order.completed_at > after)
    return await session.scalar(query.limit(1)) is not None


async def cost_return(session: AsyncSession, order: Order, account: VpnAccount | None) -> tuple[int, str]:
    """(part of the wholesale cost that goes back to the reseller's balance, rule key). Reads the panel; refuses if it can't."""
    cost = int(order.reseller_cost or 0)
    if cost <= 0:
        return 0, "no_cost"
    if order.status == OrderStatus.PROVISIONING_FAILED:
        return cost, "not_delivered"
    if account is None or account.status in (VpnStatus.REVOKED, VpnStatus.ARCHIVED):
        return 0, "consumed"
    if order.kind == "renewal":
        if await _renewals(session, account.id, excluding=order.id, after=order.completed_at):
            return 0, "consumed"
        if order.renewal_mode == plans.QUEUE:  # prepaid: untouched while it still waits in the queue
            return (cost, "not_started") if account.queued_plan else (0, "consumed")
    elif await _renewals(session, account.id, excluding=order.id):
        return 0, "consumed"
    reading = await live.strict_reading(session, account)
    if reading is None:
        return 0, "consumed"
    used = max(0, int(reading.traffic_used_bytes or 0))
    free = (await return_policy.configured_policy(session)).free_bytes
    limit = int(account.sold_traffic_bytes or 0)
    if limit > 0:
        _, back = return_policy.calculate_refund(paid_amount=cost, used_bytes=used, limit_bytes=limit, free_bytes=free)
        return back, "unused_volume"
    if used <= free:
        return cost, "unused_volume"
    expires, started = aware(account.sold_expires_at), aware(order.completed_at)
    if expires is None or started is None or expires <= started:
        return 0, "consumed"
    left = max(0.0, (expires - utcnow()).total_seconds())
    return min(cost, int(cost * left / (expires - started).total_seconds())), "unused_time"


async def _own_order(session: AsyncSession, store_id: uuid.UUID, order_id: uuid.UUID) -> Order:
    order = await session.get(Order, order_id, populate_existing=True)
    if order is None or order.store_id != store_id:
        raise NotFound("سفارش")
    if order.kind not in _SOLD_KINDS or int(order.total or 0) <= 0:
        raise AppError("ORDER_NOT_REFUNDABLE", "این سفارش مبلغی برای استرداد ندارد.", 409)
    return order


def _ensure_status(order: Order) -> None:
    if order.status not in RESELLER_REFUNDABLE:
        raise AppError("INVALID_ORDER_STATE", "این سفارش در وضعیت قابل استرداد نیست.", 409)


async def _account_of(session: AsyncSession, order: Order) -> VpnAccount | None:
    if order.vpn_account_id:
        return await session.get(VpnAccount, order.vpn_account_id)
    return await session.scalar(select(VpnAccount).where(VpnAccount.order_id == order.id))


def _quote(order: Order, returned: int, rule: str) -> Quote:
    return Quote(order.id, order.number, order.currency, int(order.total), int(order.reseller_cost or 0), returned, rule, RULES[rule])


async def quote(session: AsyncSession, store_id: uuid.UUID, order_id: uuid.UUID) -> Quote:
    """What a refund would do right now; changes nothing."""
    order = await _own_order(session, store_id, order_id)
    _ensure_status(order)
    returned, rule = await cost_return(session, order, await _account_of(session, order))
    return _quote(order, returned, rule)


async def refund(session: AsyncSession, store_id: uuid.UUID, order_id: uuid.UUID, actor: User, reason: str | None) -> Quote:
    order = await _own_order(session, store_id, order_id)
    if order.status == OrderStatus.REFUNDED:  # a repeated tap
        return _quote(order, int(order.reseller_cost_refunded or 0), "no_cost")
    _ensure_status(order)
    applied: dict[str, str] = {}

    async def policy(locked: Order, account: VpnAccount | None) -> int:
        _ensure_status(locked)  # re-read under the row lock
        returned, applied["rule"] = await cost_return(session, locked, account)
        return returned

    await _refund(session, order.id, actor_id=actor.id, actor_type="reseller", reason=reason, cost_policy=policy)
    order = await _own_order(session, store_id, order_id)
    return _quote(order, int(order.reseller_cost_refunded or 0), applied.get("rule", "no_cost"))


async def list_orders(session: AsyncSession, store_id: uuid.UUID, *, q: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
    """The store's sales, newest first, with what the reseller may do about each."""
    query = (
        select(Order, User.display_name, VpnAccount.username)
        .join(User, User.id == Order.user_id)
        .outerjoin(VpnAccount, VpnAccount.id == Order.vpn_account_id)
        .where(Order.store_id == store_id, Order.kind.in_(_SOLD_KINDS), Order.total > 0)
    )
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(Order.number.ilike(like), User.display_name.ilike(like), VpnAccount.username.ilike(like)))
    rows = (await session.execute(query.order_by(Order.created_at.desc()).limit(limit).offset(offset))).all()
    open_returns = set(
        await session.scalars(
            select(AccountReturn.order_id).where(
                AccountReturn.order_id.in_([o.id for o, _, _ in rows]), AccountReturn.status.in_(_RETURN_UNDECIDED)
            )
        )
    )
    return [
        {
            "id": o.id,
            "number": o.number,
            "kind": o.kind,
            "status": o.status,
            "total": o.total,
            "refunded_total": o.refunded_total,
            "reseller_cost": o.reseller_cost or 0,
            "reseller_cost_refunded": o.reseller_cost_refunded,
            "currency": o.currency,
            "customer_name": name,
            "username": username,
            "created_at": o.created_at,
            "return_open": o.id in open_returns,
            "refundable": o.status in RESELLER_REFUNDABLE and o.id not in open_returns,
        }
        for o, name, username in rows
    ]
