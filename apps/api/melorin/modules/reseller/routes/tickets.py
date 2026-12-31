"""The reseller's side of his customers' support tickets; the rules live in ``tickets.store_desk``."""

import uuid

from fastapi import APIRouter, Query

from melorin.core.deps import OwnerCtx, Session
from melorin.core.limits import MAX_OFFSET
from melorin.modules.tickets import store_desk
from melorin.modules.tickets.schemas import Status, StoreTicketDetail, StoreTicketPage

router = APIRouter(tags=["reseller"])


@router.get("/stores/{store_id}/reseller/tickets", response_model=StoreTicketPage)
async def list_tickets(
    ctx: OwnerCtx,
    session: Session,
    status: Status | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=MAX_OFFSET),
):
    return await store_desk.page(session, ctx.store.id, status=status, limit=limit, offset=offset)


@router.get("/stores/{store_id}/reseller/tickets/{ticket_id}", response_model=StoreTicketDetail)
async def ticket_detail(ticket_id: uuid.UUID, ctx: OwnerCtx, session: Session):
    return await store_desk.detail(session, ctx.store.id, ticket_id)


@router.get("/stores/{store_id}/reseller/tickets/{ticket_id}/messages/{message_id}/attachment")
async def ticket_attachment(ticket_id: uuid.UUID, message_id: uuid.UUID, ctx: OwnerCtx, session: Session):
    return await store_desk.attachment(session, ctx.store.id, ticket_id, message_id)
