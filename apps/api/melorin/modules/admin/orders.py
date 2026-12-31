"""Admin API - orders routes (split from the former 1,900-line router; paths unchanged)."""

import logging
import uuid
from melorin.domain.timeutil import utcnow
import datetime as dt
from fastapi import APIRouter, Query
from sqlalchemy import select
from melorin.core import audit, events
from melorin.core.deps import AdminUser, Session
from melorin.core.errors import AppError, NotFound
from melorin.kernel.models.catalog import Product
from melorin.modules.catalog import allocation
from melorin.modules.orders import service as order_service
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import Destination, VpnAccount
from melorin.kernel.models.stores import Store
from melorin.modules.orders.service import account_return
from melorin.modules.admin.schemas import (
    AttachExistingAccount,
    OrderAction,
)

router = APIRouter(prefix="/admin", tags=["admin"])
log = logging.getLogger("melorin.admin")


@router.get("/orders", response_model=list[dict])
async def orders(
    _: AdminUser, session: Session, status: str | None = Query(default=None), store_id: uuid.UUID | None = Query(default=None)
):
    q = select(Order, Store.kind).join(Store, Store.id == Order.store_id).order_by(Order.created_at.desc()).limit(200)
    if status:
        q = q.where(Order.status == status)
    if store_id:
        q = q.where(Order.store_id == store_id)
    return [
        {
            "id": o.id,
            "number": o.number,
            "user_id": o.user_id,
            "store_id": o.store_id,
            "kind": o.kind,
            "status": o.status,
            "total": o.total,
            "refunded_total": o.refunded_total,
            "net_total": max(0, o.total - o.refunded_total),
            "reseller_cost": o.reseller_cost,
            "reseller_cost_refunded": o.reseller_cost_refunded,
            "net_reseller_cost": max(0, (o.reseller_cost or 0) - o.reseller_cost_refunded),
            "currency": o.currency,
            "needs_review": o.needs_review,
            # Who may move this order's money: the platform admin for the Main Store, the reseller himself for his store.
            "money_owner": "admin" if kind == "main" else "reseller",
            "created_at": o.created_at,
        }
        for o, kind in (await session.execute(q)).all()
    ]


@router.get("/account-returns", response_model=list[dict])
async def account_returns(
    _: AdminUser,
    session: Session,
    status: str | None = Query(default=None),
    store_id: uuid.UUID | None = Query(default=None),
):
    """The return queue of every store. Only Main Store rows (``reviewer == "admin"``) can be decided here."""
    return await account_return.list_returns(session, status=status, store_id=store_id)


@router.post("/account-returns/{return_id}/approve")
async def approve_account_return(return_id: uuid.UUID, admin: AdminUser, session: Session):
    row = await account_return.approve_return(session, return_id, admin)
    return {"ok": True, "id": row.id, "status": row.status, "refund_amount": row.amount, "deducted_amount": row.deducted_amount}


@router.post("/account-returns/{return_id}/reject")
async def reject_account_return(return_id: uuid.UUID, body: OrderAction, admin: AdminUser, session: Session):
    row = await account_return.reject_return(session, return_id, admin, body.reason or "رد درخواست توسط مدیر")
    return {"ok": True, "id": row.id, "status": row.status, "error": row.error}


@router.post("/account-returns/{return_id}/retry")
async def retry_account_return(return_id: uuid.UUID, admin: AdminUser, session: Session):
    row = await account_return.retry_return(session, return_id, admin.id)
    await session.commit()  # without it the request-scoped session rolls the queued event back
    return {"ok": True, "id": row.id, "status": row.status, "queued": True}


@router.post("/orders/{order_id}/retry")
async def retry_order(order_id: uuid.UUID, admin: AdminUser, session: Session):
    o = await session.get(Order, order_id)
    if not o:
        raise NotFound("سفارش")
    await order_service.admin_retry(session, o, admin)
    return {"ok": True}


@router.post("/orders/{order_id}/manual-review")
async def review_order(order_id: uuid.UUID, body: OrderAction, admin: AdminUser, session: Session):
    o = await session.get(Order, order_id)
    if not o:
        raise NotFound("سفارش")
    await order_service.admin_mark_review(session, o, admin, body.reason)
    return {"ok": True}


@router.post("/orders/{order_id}/refund")
async def refund_order(order_id: uuid.UUID, body: OrderAction, admin: AdminUser, session: Session):
    o = await session.get(Order, order_id)
    if not o:
        raise NotFound("سفارش")
    await order_service.refund(session, o, admin, body.reason)
    return {"ok": True}


@router.post("/orders/{order_id}/attach-account")
async def attach_account(order_id: uuid.UUID, body: AttachExistingAccount, admin: AdminUser, session: Session):
    o = await session.get(Order, order_id, with_for_update=True)
    s = await session.get(Destination, body.destination_id)
    if not o or not s:
        raise NotFound("سفارش یا مقصد")
    if o.status not in ("provisioning_failed", "manual_review"):
        raise AppError("INVALID_ORDER_STATE", "سفارش در وضعیت بررسی دستی نیست.", 409)
    if o.kind == "renewal":  # it already has an account on its own destination; attaching would record a second one
        raise AppError("ATTACH_NOT_FOR_RENEWAL", "سفارش تمدید اکانت دارد؛ آن را دوباره تلاش یا مسترد کنید.", 409)
    product = await session.get(Product, o.product_id)
    if not product:
        raise NotFound("محصول")
    a = VpnAccount(
        username=body.username,
        user_id=o.user_id,
        store_id=o.store_id,
        order_id=o.id,
        product_id=o.product_id,
        destination_id=s.id,
        panel_id=s.panel_id,
        panel_ref=body.panel_ref,
        delivery_snapshot={"subscription_url": body.subscription_url, "links": None, "taken_at": None},
        status="active",
        sold_expires_at=utcnow() + dt.timedelta(days=product.duration_days),
        sold_traffic_bytes=product.traffic_gb * 1024**3,
    )
    session.add(a)
    await session.flush()
    why = (body.reason or "")[:500] or None  # the history column holds 500
    await order_service.transition(session, o, order_service.S.COMPLETED, reason=why, actor_id=admin.id)
    o.vpn_account_id, o.needs_review, o.completed_at = a.id, False, utcnow()
    o.destination_id = s.id
    await allocation.fulfil_place(session, o, s.id)  # the account takes the place the order was holding
    audit.record(
        session,
        "provisioning.account_attached",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="vpn_account",
        entity_id=a.id,
        store_id=o.store_id,
        data={"reason": body.reason},
    )
    # The customer is told the account is ready. Delivery only: no ``order.completed``, so a hand attach pays no referral
    # commission and grants no club points (owner's decision, 2026-12-29).
    await events.emit(session, events.ORDER_DELIVERY, {"order_id": o.id, "store_id": o.store_id}, dedup_key=f"order_delivery:{o.id}")
    await session.commit()
    return {"ok": True, "vpn_account_id": a.id}
