"""Main Store customer wallet adjustment endpoints for authorized admin users."""

import uuid

from fastapi import APIRouter
from sqlalchemy import select

from melorin.core.deps import AdminUser, Session, main_store
from melorin.core.errors import NotFound
from melorin.kernel.models.identity import User
from melorin.kernel.models.stores import StoreMembership
from melorin.modules.wallet import manual_adjustment
from melorin.modules.wallet.schemas import ManualWalletAdjustmentIn
from melorin.modules.wallet.service import get_wallet

router = APIRouter(prefix="/admin", tags=["admin-wallet"])


@router.get("/users/{customer_id}/wallet")
async def main_store_customer_wallet(customer_id: uuid.UUID, _: AdminUser, session: Session):
    store = await main_store(session)
    membership = await session.scalar(
        select(StoreMembership).where(
            StoreMembership.store_id == store.id,
            StoreMembership.user_id == customer_id,
            StoreMembership.role == "customer",
            StoreMembership.status == "active",
        )
    )
    if membership is None:
        raise NotFound("مشتری فعال فروشگاه اصلی")
    user = await session.get(User, customer_id)
    if user is None:
        raise NotFound("مشتری")
    wallet = await get_wallet(session, customer_id, store.id, currency=store.currency)
    await session.commit()  # get_wallet may create the wallet row
    return {"user_id": customer_id, "store_id": store.id, "balance": wallet.balance, "currency": store.currency}


@router.post("/users/{customer_id}/wallet")
async def adjust_main_store_customer_wallet(
    customer_id: uuid.UUID,
    body: ManualWalletAdjustmentIn,
    admin: AdminUser,
    session: Session,
):
    store = await main_store(session)
    return await manual_adjustment.adjust_customer_wallet(
        session,
        store,
        customer_id,
        amount=body.amount,
        reason=body.reason,
        reference=body.reference,
        idempotency_key=body.idempotency_key,
        actor_id=admin.id,
        actor_type="admin",
    )
