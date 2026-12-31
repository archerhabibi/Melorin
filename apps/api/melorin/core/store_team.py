"""Who runs a reseller store: its primary account (``stores.owner_user_id``, which also holds the store's balance) and any
additional reseller accounts (``StoreMembership.role == "manager"``). Every "is this the reseller?" question is answered here."""

import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.kernel.models.identity import User
from melorin.kernel.models.stores import Store, StoreMembership

MANAGER = "manager"


def reseller_store_ids(user_id: uuid.UUID):
    """Sub-query condition: the reseller stores this user runs (as primary or as an additional reseller account)."""
    managed = select(StoreMembership.store_id).where(
        StoreMembership.user_id == user_id, StoreMembership.role == MANAGER, StoreMembership.status == "active"
    )
    return or_(Store.owner_user_id == user_id, Store.id.in_(managed))


def platform_user_ids():
    """Sub-query: the platform administrators. A ticket one of them filed is never a reseller's to read or hear about."""
    return select(User.id).where(User.is_super_admin.is_(True))


async def runs_store(session: AsyncSession, store_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return await session.scalar(select(Store.id).where(Store.id == store_id, reseller_store_ids(user_id))) is not None


async def reseller_user_ids(session: AsyncSession, store: Store) -> list[uuid.UUID]:
    """Primary account first, then the additional ones; who hears about things that wait for the store's decision."""
    managers = await session.scalars(
        select(StoreMembership.user_id)
        .where(StoreMembership.store_id == store.id, StoreMembership.role == MANAGER, StoreMembership.status == "active")
        .order_by(StoreMembership.created_at)
    )
    ids = [store.owner_user_id] if store.owner_user_id else []
    return ids + [uid for uid in managers if uid not in ids]
