import uuid

from fastapi import APIRouter, File, UploadFile
from melorin.core import audit, codes, events
from melorin.core.db import utcnow
from melorin.core.deps import AuthSession, Session, StoreCtx, TicketAuth
from melorin.core.errors import AppError, NotFound
from melorin.modules.tickets import queries, service, store_desk
from melorin.kernel.models.tickets import Ticket, TicketMessage
from melorin.modules.tickets.schemas import (
    AddMessage,
    AttachmentOut,
    CreateTicket,
    EditMessage,
    TicketMessageOut,
    TicketOut,
    UpdateTicket,
)

router = APIRouter(tags=["tickets"])


def tout(t):
    return service.ticket_out(t)


async def _own_ticket(session, ticket_id: uuid.UUID, auth: AuthSession, *, lock: bool = False) -> Ticket:
    """A customer reaches only HIS tickets of the store his session is bound to (anything else answers like "missing");
    staff (admin-panel session with the ``support`` grant, ``deps.ticket_auth``) reach every ticket. ``lock`` takes the row lock a status change or a new message needs
    (``service.get_ticket_for_update``)."""
    t = await (service.get_ticket_for_update(session, ticket_id) if lock else service.get_ticket(session, ticket_id))
    if not auth.is_admin_session and (t.user_id != auth.user.id or t.store_id != auth.claims.store_id):
        raise NotFound("تیکت")
    return t


@router.post("/stores/{store_id}/tickets/attachments", response_model=AttachmentOut, status_code=201)
async def upload_attachment(ctx: StoreCtx, session: Session, file: UploadFile = File(...)):
    """Step 1 of sending a picture: upload it, then pass the returned id as ``attachment_id`` when sending the message."""
    return await service.save_image(session, user_id=ctx.user.id, store_id=ctx.store.id, file=file)


@router.post("/stores/{store_id}/tickets", response_model=TicketOut, status_code=201)
async def create(body: CreateTicket, ctx: StoreCtx, session: Session):
    if not body.body.strip() and not body.attachment_id:
        raise AppError("EMPTY_MESSAGE", "متن یا تصویر پیوست لازم است.", 422)
    # number is NOT NULL: generate it before the INSERT is flushed.
    number = await codes.next_code(session, codes.TICKET_SEQ)
    t = Ticket(
        user_id=ctx.user.id,
        store_id=ctx.store.id,
        number=number,
        subject=body.subject.strip(),
        status="open",
        priority=body.priority,
        department=(body.department or "").strip() or None,
    )
    session.add(t)
    await session.flush()
    attachment_id = await service.claim_attachment(session, body.attachment_id, user_id=ctx.user.id)
    first = TicketMessage(
        ticket_id=t.id, author_id=ctx.user.id, is_staff=False, author_kind="customer", body=body.body.strip(), attachment_id=attachment_id
    )
    session.add(first)
    await session.flush()
    audit.record(session, "ticket.created", actor_id=ctx.user.id, entity_type="ticket", entity_id=t.id, store_id=ctx.store.id)
    # message_id tells the Event Center which message to announce; status/priority changes carry none and stay silent.
    await events.emit(session, events.TICKET_UPDATED, {"ticket_id": t.id, "store_id": ctx.store.id, "message_id": first.id})
    await store_desk.tell_resellers(session, t, first, opened=True)
    await session.commit()
    return tout(t)


@router.get("/stores/{store_id}/tickets", response_model=list[TicketOut])
async def list_mine(ctx: StoreCtx, session: Session):
    return [tout(t) for t in await queries.mine(session, ctx.user.id, ctx.store.id)]


@router.get("/tickets/{ticket_id}", response_model=TicketOut)
async def get_ticket(ticket_id: uuid.UUID, auth: TicketAuth, session: Session):
    return tout(await _own_ticket(session, ticket_id, auth))


@router.patch("/tickets/{ticket_id}", response_model=TicketOut)
async def update_ticket(ticket_id: uuid.UUID, body: UpdateTicket, auth: TicketAuth, session: Session):
    """Customer-side edit: rename, change priority or close the ticket. A closed ticket is final (409 ``TICKET_CLOSED``)."""
    user = auth.user
    t = await _own_ticket(session, ticket_id, auth, lock=True)
    if t.status == "closed":
        # closing a closed ticket again is a harmless no-op; anything else (rename, priority) is refused
        if body.status == "closed" and body.subject is None and body.priority is None:
            return tout(t)
        service.ensure_accepts_messages(t)
    if body.status is not None and body.status != "closed":
        raise AppError(
            "TICKET_STATUS_NOT_ALLOWED",
            "مشتری فقط می‌تواند تیکت را ببندد؛ سایر وضعیت‌ها را پشتیبانی تعیین می‌کند.",
            422,
        )
    changes: dict = {}
    if body.subject is not None and body.subject.strip() != t.subject:
        changes["subject"] = (t.subject, body.subject.strip())
        t.subject = body.subject.strip()
    if body.priority is not None and body.priority != t.priority:
        changes["priority"] = (t.priority, body.priority)
        t.priority = body.priority
    if body.status is not None and body.status != t.status:
        changes["status"] = (t.status, body.status)
        service.set_status(t, body.status)
    if changes:
        service.touch(t)
        audit.record(
            session,
            "ticket.updated",
            actor_id=user.id,
            entity_type="ticket",
            entity_id=t.id,
            store_id=t.store_id,
            data={k: {"from": a, "to": b} for k, (a, b) in changes.items()},
        )
        await events.emit(session, events.TICKET_UPDATED, {"ticket_id": t.id, "store_id": t.store_id})
        await session.commit()
    return tout(t)


@router.get("/tickets/{ticket_id}/messages", response_model=list[TicketMessageOut])
async def messages(ticket_id: uuid.UUID, auth: TicketAuth, session: Session):
    t = await _own_ticket(session, ticket_id, auth)
    rows = await service.list_messages(session, t.id, include_internal=auth.is_admin_session)
    return [service.message_out(x) for x in rows]


@router.post("/tickets/{ticket_id}/messages", response_model=TicketMessageOut)
async def add_message(ticket_id: uuid.UUID, body: AddMessage, auth: TicketAuth, session: Session):
    user = auth.user
    if not body.body.strip() and not body.attachment_id:
        raise AppError("EMPTY_MESSAGE", "متن یا تصویر پیوست لازم است.", 422)
    t = await _own_ticket(session, ticket_id, auth, lock=True)
    service.ensure_accepts_messages(t)  # a closed ticket takes no more messages, from anybody
    attachment_id = await service.claim_attachment(session, body.attachment_id, user_id=user.id)
    m = TicketMessage(
        ticket_id=t.id,
        author_id=user.id,
        is_staff=auth.is_admin_session,
        author_kind="platform" if auth.is_admin_session else "customer",
        body=body.body.strip(),
        attachment_id=attachment_id,
    )
    session.add(m)
    service.set_status(t, "answered" if auth.is_admin_session else "open")
    service.touch(t)
    await session.flush()
    await events.emit(session, events.TICKET_UPDATED, {"ticket_id": t.id, "store_id": t.store_id, "message_id": m.id})
    if auth.is_admin_session and t.user_id != user.id:
        await service.notify_customer(session, t, body.body)
    if not auth.is_admin_session:
        await store_desk.tell_resellers(session, t, m)
    await session.commit()
    return service.message_out(m)


@router.get("/tickets/{ticket_id}/messages/{message_id}/attachment")
async def message_attachment(ticket_id: uuid.UUID, message_id: uuid.UUID, auth: TicketAuth, session: Session):
    """The picture of one message. Customers reach only their own tickets and never staff-only notes."""
    t = await _own_ticket(session, ticket_id, auth)
    m = await session.get(TicketMessage, message_id)
    if not m or m.ticket_id != t.id or not m.attachment_id or (m.is_internal and not auth.is_admin_session):
        raise NotFound("تصویر")
    return await service.attachment_response(session, m)


@router.patch("/tickets/{ticket_id}/messages/{message_id}", response_model=TicketMessageOut)
async def edit_message(ticket_id: uuid.UUID, message_id: uuid.UUID, body: EditMessage, auth: TicketAuth, session: Session):
    """Authors may edit their own messages; the edit is flagged with ``edited_at`` so nothing changes silently."""
    user = auth.user
    t = await _own_ticket(session, ticket_id, auth, lock=True)
    m = await session.get(TicketMessage, message_id)
    if not m or m.ticket_id != t.id or m.author_id != user.id or (m.is_internal and not auth.is_admin_session):
        raise NotFound("پیام")
    if t.status == "closed" and not auth.is_admin_session:
        raise AppError("TICKET_CLOSED", service.TICKET_CLOSED_MESSAGE, 409)
    new = body.body.strip()
    if not new:
        raise AppError("EMPTY_MESSAGE", "متن پیام نمی‌تواند خالی باشد.", 422)
    if new != m.body:
        audit.record(
            session,
            "ticket.message_edited",
            actor_id=user.id,
            entity_type="ticket",
            entity_id=t.id,
            store_id=t.store_id,
            data={"message_id": str(m.id)},
        )
        m.body, m.edited_at = new, utcnow()
        service.touch(t)
        await session.commit()
    return service.message_out(m)
