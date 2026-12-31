"""Reads behind the tickets router (audit T11: the router holds no SQL). Behaviour unchanged."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.kernel.models.identity import User
from melorin.kernel.models.tickets import Ticket


async def mine(session: AsyncSession, user_id: uuid.UUID, store_id: uuid.UUID) -> list[Ticket]:
    """The customer's own tickets of one store, most recently updated first."""
    q = select(Ticket).where(Ticket.user_id == user_id, Ticket.store_id == store_id).order_by(Ticket.updated_at.desc())
    return list((await session.scalars(q)).all())


OPEN_STATUS = "open"


async def count_open(session: AsyncSession) -> int:
    """THE definition of an "open ticket" (awaiting staff). Admin Overview and the Operations Center both read it from here."""
    return int(await session.scalar(select(func.count()).select_from(Ticket).where(Ticket.status == OPEN_STATUS)) or 0)


def _store_scope(store_id: uuid.UUID) -> tuple:
    """What a reseller may see: tickets of HIS store, never one filed by a platform administrator's account."""
    admins = select(User.id).where(User.is_super_admin.is_(True))
    return Ticket.store_id == store_id, Ticket.user_id.not_in(admins)


async def store_page(
    session: AsyncSession, store_id: uuid.UUID, *, status: str | None, limit: int, offset: int
) -> tuple[list[Ticket], int]:
    where = [*_store_scope(store_id), *([Ticket.status == status] if status else [])]
    total = int(await session.scalar(select(func.count()).select_from(Ticket).where(*where)) or 0)
    q = select(Ticket).where(*where).order_by(Ticket.updated_at.desc(), Ticket.id).limit(limit).offset(offset)
    return list((await session.scalars(q)).all()), total


async def in_store(session: AsyncSession, store_id: uuid.UUID, ticket_id: uuid.UUID, *, lock: bool = False) -> Ticket | None:
    q = select(Ticket).where(Ticket.id == ticket_id, *_store_scope(store_id))
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(q)
