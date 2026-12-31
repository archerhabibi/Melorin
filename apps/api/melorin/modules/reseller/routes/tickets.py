"""The reseller's side of his customers' support tickets; the rules live in ``tickets.store_desk``."""

import uuid

from fastapi import APIRouter, File, Query, UploadFile

from melorin.core.deps import Session, StoreContext, StoreTicketsCtx
from melorin.core.limits import MAX_OFFSET
from melorin.modules.tickets import service, store_desk
from melorin.modules.tickets.schemas import (
    AddMessage,
    AttachmentOut,
    Status,
    StoreTicketDetail,
    StoreTicketMessageOut,
    StoreTicketOut,
    StoreTicketPage,
)

router = APIRouter(tags=["reseller"])


def _actor(ctx: StoreContext) -> str:
    return "reseller" if ctx.is_owner else "admin"


@router.get("/stores/{store_id}/reseller/tickets", response_model=StoreTicketPage)
async def list_tickets(
    ctx: StoreTicketsCtx,
    session: Session,
    status: Status | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=MAX_OFFSET),
):
    return await store_desk.page(session, ctx.store.id, status=status, limit=limit, offset=offset)


@router.get("/stores/{store_id}/reseller/tickets/{ticket_id}", response_model=StoreTicketDetail)
async def ticket_detail(ticket_id: uuid.UUID, ctx: StoreTicketsCtx, session: Session):
    return await store_desk.detail(session, ctx.store.id, ticket_id)


@router.get("/stores/{store_id}/reseller/tickets/{ticket_id}/messages/{message_id}/attachment")
async def ticket_attachment(ticket_id: uuid.UUID, message_id: uuid.UUID, ctx: StoreTicketsCtx, session: Session):
    return await store_desk.attachment(session, ctx.store.id, ticket_id, message_id)


@router.post("/stores/{store_id}/reseller/tickets/attachments", response_model=AttachmentOut, status_code=201)
async def upload_ticket_attachment(ctx: StoreTicketsCtx, session: Session, file: UploadFile = File(...)):
    """A picture for a reply: upload it, then send the reply with the returned ``attachment_id``."""
    return await service.save_image(session, user_id=ctx.user.id, store_id=ctx.store.id, file=file)


@router.post("/stores/{store_id}/reseller/tickets/{ticket_id}/messages", response_model=StoreTicketMessageOut, status_code=201)
async def reply_to_ticket(ticket_id: uuid.UUID, body: AddMessage, ctx: StoreTicketsCtx, session: Session):
    return await store_desk.reply(
        session, ctx.store.id, ticket_id, actor_id=ctx.user.id, actor_type=_actor(ctx), body=body.body, attachment_id=body.attachment_id
    )


@router.post("/stores/{store_id}/reseller/tickets/{ticket_id}/close", response_model=StoreTicketOut)
async def close_ticket(ticket_id: uuid.UUID, ctx: StoreTicketsCtx, session: Session):
    """Closing is final, exactly as for the customer and the platform."""
    return await store_desk.close(session, ctx.store.id, ticket_id, actor_id=ctx.user.id, actor_type=_actor(ctx))
