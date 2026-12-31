"""The reseller accounts of a store. Every account sees the list; the primary one (or a platform admin) changes it."""

import uuid

from fastapi import APIRouter

from melorin.core.deps import OwnerCtx, PrimaryCtx, Session, StoreContext
from melorin.modules.reseller import team
from melorin.modules.reseller.schemas import ResellerTeamAddIn, ResellerTeamOut

router = APIRouter(tags=["reseller"])


def _out(ctx: StoreContext, items: list[dict]) -> dict:
    return {"items": items, "can_manage": ctx.is_primary or ctx.is_admin, "limit": team.MAX_ACCOUNTS}


def _actor_type(ctx: StoreContext) -> str:
    return "admin" if ctx.is_admin and not ctx.is_owner else "reseller"


@router.get("/stores/{store_id}/reseller/team", response_model=ResellerTeamOut)
async def store_team_list(ctx: OwnerCtx, session: Session):
    return _out(ctx, await team.members(session, ctx.store))


@router.post("/stores/{store_id}/reseller/team", response_model=ResellerTeamOut, status_code=201)
async def add_team_account(body: ResellerTeamAddIn, ctx: PrimaryCtx, session: Session):
    return _out(ctx, await team.add(session, ctx.store.id, body.account, actor_id=ctx.user.id, actor_type=_actor_type(ctx)))


@router.delete("/stores/{store_id}/reseller/team/{user_id}", response_model=ResellerTeamOut)
async def remove_team_account(user_id: uuid.UUID, ctx: PrimaryCtx, session: Session):
    return _out(ctx, await team.remove(session, ctx.store.id, user_id, actor_id=ctx.user.id, actor_type=_actor_type(ctx)))
