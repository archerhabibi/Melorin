"""The reseller decides about the sales of his own store: refunding an order and reviewing account returns.

The customer's money in a reseller store is that reseller's alone, so every route here is for the store's own accounts only
(``StoreMoneyCtx``); a platform admin reads the same things on the admin panel and decides nothing.
"""

import uuid

from fastapi import APIRouter, Query

from melorin.core.deps import Session, StoreMoneyCtx
from melorin.modules.orders.service import account_return, reseller_refund
from melorin.modules.reseller.schemas import (
    ResellerOrderOut,
    ResellerRefundIn,
    ResellerRefundQuoteOut,
    ResellerReturnDecisionOut,
    ResellerReturnOut,
    ResellerReturnRejectIn,
)

router = APIRouter(tags=["reseller"])


@router.get("/stores/{store_id}/reseller/orders", response_model=list[ResellerOrderOut])
async def store_orders(
    ctx: StoreMoneyCtx,
    session: Session,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
):
    return await reseller_refund.list_orders(session, ctx.store.id, q=q, limit=limit, offset=offset)


@router.get("/stores/{store_id}/reseller/orders/{order_id}/refund-quote", response_model=ResellerRefundQuoteOut)
async def refund_quote(order_id: uuid.UUID, ctx: StoreMoneyCtx, session: Session):
    """What refunding this order would move, before anything is moved."""
    return (await reseller_refund.quote(session, ctx.store.id, order_id))._asdict()


@router.post("/stores/{store_id}/reseller/orders/{order_id}/refund", response_model=ResellerRefundQuoteOut)
async def refund_order(order_id: uuid.UUID, body: ResellerRefundIn, ctx: StoreMoneyCtx, session: Session):
    return (await reseller_refund.refund(session, ctx.store.id, order_id, ctx.user, body.reason))._asdict()


@router.get("/stores/{store_id}/reseller/account-returns", response_model=list[ResellerReturnOut])
async def store_returns(ctx: StoreMoneyCtx, session: Session, status: str | None = Query(default=None, max_length=30)):
    return await account_return.list_returns(session, status=status, store_id=ctx.store.id)


@router.post("/stores/{store_id}/reseller/account-returns/{return_id}/approve", response_model=ResellerReturnDecisionOut)
async def approve_return(return_id: uuid.UUID, ctx: StoreMoneyCtx, session: Session):
    row = await account_return.approve_return(session, return_id, ctx.user, store_id=ctx.store.id)
    return {"id": row.id, "status": row.status, "refund_amount": row.amount, "deducted_amount": row.deducted_amount, "error": row.error}


@router.post("/stores/{store_id}/reseller/account-returns/{return_id}/reject", response_model=ResellerReturnDecisionOut)
async def reject_return(return_id: uuid.UUID, body: ResellerReturnRejectIn, ctx: StoreMoneyCtx, session: Session):
    row = await account_return.reject_return(session, return_id, ctx.user, body.reason, store_id=ctx.store.id)
    return {"id": row.id, "status": row.status, "refund_amount": row.amount, "deducted_amount": row.deducted_amount, "error": row.error}


@router.post("/stores/{store_id}/reseller/account-returns/{return_id}/retry", response_model=ResellerReturnDecisionOut)
async def retry_return(return_id: uuid.UUID, ctx: StoreMoneyCtx, session: Session):
    row = await account_return.retry_return(session, return_id, ctx.user.id, store_id=ctx.store.id)
    await session.commit()  # without it the request-scoped session rolls the queued event back
    return {"id": row.id, "status": row.status, "refund_amount": row.amount, "deducted_amount": row.deducted_amount, "error": row.error}
