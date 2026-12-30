"""The reseller's customers and manual wallet top-up/correction (also used by the versioned reseller API)."""

import uuid

from fastapi import APIRouter
from sqlalchemy import select

from melorin.core import admin_telegram
from melorin.core.deps import OwnerCtx, Session, StoreMoneyCtx
from melorin.kernel.models.identity import User
from melorin.kernel.models.stores import StoreMembership
from melorin.modules.reseller.schemas import (
    CustomerOut,
    CustomerWalletAdjustment,
)
from melorin.modules.wallet.manual_adjustment import adjust_customer_wallet as shared_adjust_customer_wallet

router = APIRouter(tags=["reseller"])


@router.get("/stores/{store_id}/reseller/customers", response_model=list[CustomerOut])
async def customers(ctx: OwnerCtx, session: Session):
    q = (
        select(User, StoreMembership)
        .join(StoreMembership, StoreMembership.user_id == User.id)
        .where(StoreMembership.store_id == ctx.store.id, StoreMembership.role == "customer")
        .order_by(StoreMembership.created_at.desc())
    )
    return [
        CustomerOut(
            user_id=u.id,
            display_name=u.display_name,
            email=u.email,
            status=m.status,
            joined_at=m.created_at,
            telegram_id=admin_telegram.admin_telegram_id(u.identities),
        )
        for u, m in (await session.execute(q)).all()
    ]


async def adjust_customer_wallet_core(
    session, ctx, customer_id: uuid.UUID, body: CustomerWalletAdjustment, actor_type: str = "reseller"
) -> dict:
    """Reseller manual adjustment through the shared wallet ledger command."""
    return await shared_adjust_customer_wallet(
        session,
        ctx.store,
        customer_id,
        amount=body.amount,
        reason=body.reason,
        reference=body.reference,
        idempotency_key=body.idempotency_key,
        actor_id=ctx.user.id,
        actor_type=actor_type,
    )


@router.post("/stores/{store_id}/reseller/customers/{customer_id}/wallet")
async def adjust_customer_wallet(customer_id: uuid.UUID, body: CustomerWalletAdjustment, ctx: StoreMoneyCtx, session: Session):
    return await adjust_customer_wallet_core(session, ctx, customer_id, body)
