"""Admin API - directory routes (split from the former 1,900-line router; paths unchanged)."""

import logging
import uuid
from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from melorin.core import audit
from melorin.core.brand import normalize_store_name
from melorin.core.deps import AdminUser, Session, main_store
from melorin.core.errors import AppError, NotFound
from melorin.kernel.models.identity import User
from melorin.kernel.models.stores import Store
from melorin.modules.admin.schemas import StoreRename
from melorin.modules.catalog import allocation, logos
from melorin.modules.catalog.schemas import LogoFit, StoreLogoState
from melorin.modules.vpn_accounts import inquiry, live
from melorin.core.limits import MAX_OFFSET

router = APIRouter(prefix="/admin", tags=["admin"])
log = logging.getLogger("melorin.admin")


@router.get("/users", response_model=list[dict])
async def users(_: AdminUser, session: Session):
    rows = (await session.scalars(select(User).order_by(User.created_at.desc()).limit(500))).all()
    return [
        {
            "id": u.id,
            "email": u.email,
            "display_name": u.display_name,
            "is_active": u.is_active,
            "is_super_admin": u.is_super_admin,
            "created_at": u.created_at,
        }
        for u in rows
    ]


@router.get("/stores/{store_id}/reseller-prices")
async def reseller_store_prices(store_id: uuid.UUID, _: AdminUser, session: Session):
    """READ-ONLY: the retail prices a reseller store charges. Only the reseller sets them (reseller panel / bot)."""
    st = await session.get(Store, store_id)
    if not st or st.kind != "reseller":
        raise NotFound("فروشگاه نماینده")
    return await allocation.reseller_price_table(session, st)


@router.get("/stores", response_model=list[dict])
async def stores(_: AdminUser, session: Session):
    rows = (await session.scalars(select(Store).order_by(Store.created_at.desc()).limit(500))).all()
    return [_store_row(s) for s in rows]


def _store_row(s: Store) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "slug": s.slug,
        "kind": s.kind,
        "status": s.status,
        "currency": s.currency,
        "owner_user_id": s.owner_user_id,
        "domain": s.domain,
        "parent_store_id": s.parent_store_id,
        "bot_username": s.bot_username,
    }


@router.patch("/stores/main", response_model=dict)
async def rename_main_store(body: StoreRename, admin: AdminUser, session: Session):
    """Rename the main store (a reseller's name is edited through ``PATCH /admin/resellers/{id}``).

    The installer only names the store once, at bootstrap; this is how the operator changes it afterwards. The slug (``main``)
    is an identifier and never changes.
    """
    try:
        name = normalize_store_name(body.name)
    except ValueError as exc:
        raise AppError("INVALID_STORE_NAME", str(exc), 422) from exc
    st = await session.scalar(select(Store).where(Store.kind == "main").with_for_update())
    if st is None:
        raise NotFound("فروشگاه اصلی")
    if name != st.name:
        before, st.name = st.name, name
        audit.record(
            session,
            "store.renamed",
            actor_id=admin.id,
            actor_type="admin",
            entity_type="store",
            entity_id=st.id,
            store_id=st.id,
            data={"before": {"name": before}, "after": {"name": name}},
        )
        await session.commit()
    return _store_row(st)


@router.get("/stores/main/logo", response_model=StoreLogoState)
async def main_store_logo(_: AdminUser, session: Session):
    """The main store's logo (header badge, favicon, login card), or ``null`` while it has none."""
    return await logos.state(session, await main_store(session))


@router.put("/stores/main/logo", response_model=StoreLogoState)
async def set_main_store_logo(admin: AdminUser, session: Session, file: UploadFile = File(...), fit: LogoFit = Form("contain")):
    """Set or replace the main store's logo (PNG, JPG or WebP; SVG is refused). A reseller's logo is edited by that reseller."""
    st = await main_store(session)
    await logos.set_logo(session, st.id, actor_id=admin.id, actor_type="admin", file=file, fit=fit)
    return await logos.state(session, st)


@router.delete("/stores/main/logo", response_model=StoreLogoState)
async def delete_main_store_logo(admin: AdminUser, session: Session):
    """Remove the main store's logo; the site goes back to the first-letter badge."""
    st = await main_store(session)
    await logos.clear_logo(session, st.id, actor_id=admin.id, actor_type="admin")
    return await logos.state(session, st)


@router.get("/vpn-accounts", response_model=list[dict])
async def vpn_accounts(
    _: AdminUser,
    session: Session,
    response: Response,
    q: str | None = Query(None, max_length=200, description="account name, customer name or e-mail"),
    store_id: uuid.UUID | None = Query(None),
    state: str | None = Query(None, pattern="^(active|expiring|expired)$"),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
):
    """The platform owner's inquiry: every account of every store, searchable and paged (``inquiry.admin_accounts``)."""
    rows, total = await inquiry.admin_accounts(session, q=q, store_id=store_id, state=state, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    out = [
        {
            "id": a.id,
            "user_id": a.user_id,
            "customer_name": u.display_name or u.email,
            "store_id": a.store_id,
            "username": a.username,
            "status": a.status,
            "health": inquiry.health(inquiry.entitlement(a)),  # sold entitlement; the panel's numbers are overlaid below
            "days_left": inquiry.days_left(inquiry.entitlement(a)),
            "expires_at": a.sold_expires_at,
            "traffic_limit_bytes": a.sold_traffic_bytes,
            "traffic_used_bytes": None,  # Melorin stores no usage: read live (below) or unknown
            "destination_id": a.destination_id,
            "panel_id": a.panel_id,
            "placement": a.placement,  # creation snapshot (destination keys only, never credentials)
        }
        for a, u in rows
    ]
    # R6: usage / expiry / health on this page come from the panel (or "temporarily unavailable"); never from a stored copy.
    return await live.overlay_rows(session, out, [a for a, _ in rows])
