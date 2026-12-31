"""A reseller's desk for his own customers' tickets. The web panel and the store bot both go through here.

Ownership: a ticket belongs to the store it was filed in (``tickets.store_id``); every reseller account of that store (the primary
one and the additional ones) answers for it. Anything outside that scope answers like "missing". Internal notes are the platform's."""

import uuid

from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import admin_telegram, events, settings_store, store_team
from melorin.core.errors import NotFound
from melorin.kernel.models.identity import User
from melorin.kernel.models.stores import Store
from melorin.kernel.models.tickets import Ticket, TicketMessage
from melorin.modules.tickets import queries, service
from melorin.modules.tickets.schemas import (
    StoreTicketDetail,
    StoreTicketMessageOut,
    StoreTicketOut,
    StoreTicketPage,
    TicketCustomer,
)


async def get_ticket(session: AsyncSession, store_id: uuid.UUID, ticket_id: uuid.UUID, *, lock: bool = False) -> Ticket:
    t = await queries.in_store(session, store_id, ticket_id, lock=lock)
    if t is None:
        raise NotFound("تیکت")
    return t


async def _users(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, User]:
    return {u.id: u for u in await session.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


async def _views(session: AsyncSession, tickets: list[Ticket]) -> list[StoreTicketOut]:
    ids = [t.id for t in tickets]
    users = await _users(session, {t.user_id for t in tickets})
    counts = await service.message_counts(session, ids)
    last = await service.last_messages(session, ids)
    out = []
    for t in tickets:
        u, m = users[t.user_id], last.get(t.id)
        customer = TicketCustomer(
            user_id=u.id, name=u.display_name, email=u.email, telegram_id=admin_telegram.admin_telegram_id(u.identities)
        )
        out.append(
            StoreTicketOut(
                **service.ticket_out(t).model_dump(),
                customer=customer,
                message_count=counts.get(t.id, 0),
                last_message=(m.body[:140] or service.IMAGE_PLACEHOLDER) if m else None,
                last_from_staff=m.is_staff if m else None,
            )
        )
    return out


async def page(session: AsyncSession, store_id: uuid.UUID, *, status: str | None, limit: int, offset: int) -> StoreTicketPage:
    tickets, total = await queries.store_page(session, store_id, status=status, limit=limit, offset=offset)
    return StoreTicketPage(items=await _views(session, tickets), total=total, limit=limit, offset=offset)


async def _message_views(session: AsyncSession, messages: list[TicketMessage]) -> list[StoreTicketMessageOut]:
    users = await _users(session, {m.author_id for m in messages})
    out = []
    for m in messages:
        base = service.message_out(m)
        name = users[m.author_id].display_name if base.sender != "platform" else None
        out.append(StoreTicketMessageOut(**base.model_dump(), sender_name=name))
    return out


async def detail(session: AsyncSession, store_id: uuid.UUID, ticket_id: uuid.UUID) -> StoreTicketDetail:
    t = await get_ticket(session, store_id, ticket_id)
    view = (await _views(session, [t]))[0]
    messages = await service.list_messages(session, t.id, include_internal=False)
    return StoreTicketDetail(**view.model_dump(), messages=await _message_views(session, messages))


async def attachment(session: AsyncSession, store_id: uuid.UUID, ticket_id: uuid.UUID, message_id: uuid.UUID) -> Response:
    t = await get_ticket(session, store_id, ticket_id)
    m = await session.get(TicketMessage, message_id)
    if m is None or m.ticket_id != t.id or m.is_internal or not m.attachment_id:
        raise NotFound("تصویر")
    return await service.attachment_response(session, m)


async def tell_resellers(session: AsyncSession, t: Ticket, m: TicketMessage, *, opened: bool = False) -> None:
    """One DM per reseller account for each message a customer writes in a reseller store; the Event Center group is optional.

    Only for tickets the reseller may read, and never about a message one of the store's own accounts wrote. Does not commit."""
    store = await session.get(Store, t.store_id)
    if store is None or store.kind != "reseller" or await queries.in_store(session, store.id, t.id) is None:
        return
    team = await store_team.reseller_user_ids(session, store)
    if m.author_id in team:
        return
    customer = (await _users(session, {m.author_id}))[m.author_id]
    head = "🎫 تیکت جدید" if opened else "💬 پیام تازهٔ مشتری در تیکت"
    body = f"فروشگاه «{store.name}» · {customer.display_name or 'مشتری'}\n{t.subject}\n\n{service.preview_of(m.body)}"
    button = None
    if not await settings_store.bot_management_on(session):  # the store bot would refuse the button
        body = f"{body}\n\n{settings_store.WEB_PANEL_HINT}"
    elif store.bot_token_enc:  # without its own bot the callback would reach a bot that lacks it
        button = {"inline_keyboard": [[{"text": "📂 دیدن تیکت", "callback_data": f"ctv:{t.id}"}]]}
    for user_id in team:
        key = f"store_ticket:{m.id}:{user_id}"
        await events.emit_user_notice(
            session,
            user_id,
            store.id,
            "store_ticket",
            f"{head} #{t.number}",
            body,
            payload_dedup_key=key,
            dedup_key=key,
            reply_markup=button,
        )


# The two writes. ``actor_type`` is "reseller" for one of the store's accounts and "admin" for a platform administrator who works
# inside the store panel, so the conversation always says truthfully who answered.


async def reply(
    session: AsyncSession,
    store_id: uuid.UUID,
    ticket_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
    actor_type: str,
    body: str,
    attachment_id: uuid.UUID | None,
) -> StoreTicketMessageOut:
    t = await get_ticket(session, store_id, ticket_id, lock=True)
    m = await service.staff_reply(
        session, t, actor_id=actor_id, body=body, internal=False, status=None, attachment_id=attachment_id, actor_type=actor_type
    )
    return (await _message_views(session, [m]))[0]


async def close(
    session: AsyncSession, store_id: uuid.UUID, ticket_id: uuid.UUID, *, actor_id: uuid.UUID, actor_type: str
) -> StoreTicketOut:
    t = await get_ticket(session, store_id, ticket_id, lock=True)
    await service.staff_update(session, t, actor_id=actor_id, raw={"status": "closed"}, actor_type=actor_type)
    return (await _views(session, [t]))[0]
