"""Who made a payment, for the person deciding on its receipt. Read from the paying account itself, never guessed."""

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.kernel.models.identity import Identity, User


async def payers(session: AsyncSession, user_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, dict]:
    ids = set(user_ids)
    if not ids:
        return {}
    telegram = {
        i.user_id: i
        for i in await session.scalars(
            select(Identity).where(Identity.provider == "telegram", Identity.status == "active", Identity.user_id.in_(ids))
        )
    }
    out = {}
    for user in await session.scalars(select(User).where(User.id.in_(ids))):
        tg = telegram.get(user.id)
        out[user.id] = {
            "name": user.display_name or None,
            "email": user.email,
            "telegram_username": (tg.data or {}).get("username") if tg else None,
            "telegram_id": tg.subject if tg else None,
        }
    return out
