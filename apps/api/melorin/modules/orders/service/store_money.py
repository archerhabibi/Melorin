"""The money of a reseller store's customers is that reseller's alone (owner decision 2026-12-30): refunds and account returns of
his orders are decided by him. The platform admin decides them for the Main Store only."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core.errors import AppError
from melorin.kernel.models.stores import Store


async def ensure_platform_store(session: AsyncSession, store_id: uuid.UUID) -> None:
    store = await session.get(Store, store_id)
    if store is None or store.kind != "main":
        raise AppError("STORE_MONEY_OWNER_ONLY", "استرداد و مرجوعی سفارش‌های فروشگاه نماینده فقط با خود نماینده است.", 403)
