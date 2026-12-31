"""Tell the reseller himself that his debt is near or at its limit; the Event Center group and webhooks are optional."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import events, store_team
from melorin.core.db import utcnow
from melorin.core.fmt import format_amount
from melorin.domain.debt import DebtState
from melorin.kernel.models.stores import Store

TITLES: dict[str, str] = {DebtState.NEAR: "🟠 بدهی نمایندگی نزدیک سقف است", DebtState.REACHED: "⛔ سقف بدهی پر شد؛ فروش متوقف است"}
_TOP_UP = "اعتبار نمایندگی را از ربات اصلی، بخش کیف پول، شارژ کنید."


async def tell_reseller(
    session: AsyncSession, store_id: uuid.UUID, state: str, *, balance: int | None = None, limit: int | None = None
) -> None:
    """One DM per reseller account, per state, per day: every further order in the same state stays quiet."""
    store = await session.get(Store, store_id)
    title = TITLES.get(state)
    if store is None or store.kind != "reseller" or title is None:
        return
    lines = [f"فروشگاه «{store.name}»"]
    if balance is not None and limit is not None:
        lines.append(f"تراز: {format_amount(balance)} · سقف بدهی: {format_amount(limit)}")
    lines.append(_TOP_UP)
    day = f"{utcnow():%Y%m%d}"
    for user_id in await store_team.reseller_user_ids(session, store):
        await events.emit_user_notice(
            session, user_id, store.id, "reseller_debt", title, "\n".join(lines), dedup_key=f"debt_dm:{store.id}:{state}:{day}:{user_id}"
        )
