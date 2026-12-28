"""Admin API - bundles routes (split from the former 1,900-line router; paths unchanged)."""

import logging
import uuid
from fastapi import APIRouter
from sqlalchemy import delete, func, select
from melorin.core import audit
from melorin.core.deps import AdminUser, Session
from melorin.core.errors import AppError, NotFound
from melorin.kernel.models.catalog import Product, StoreBundlePrice
from melorin.kernel.models.orders import Order
from melorin.kernel.models.stores import Store
from melorin.modules.reseller.linking import link_bundle_to_resellers
from melorin.modules.catalog import allocation
from melorin.modules.catalog.allocation.eligibility import bundle_candidates
from melorin.kernel.models.vpn import Destination
from melorin.kernel.models.bundles import Bundle, BundleDestination, BundleProduct, StoreBundle
from melorin.modules.admin.schemas import (
    BundleProductIn,
    CreateBundle,
    UpdateBundle,
    UpdateBundleDestination,
)
from melorin.modules.admin._common import (
    _commit_or_conflict,
    _count,
    _names,
)

router = APIRouter(prefix="/admin", tags=["admin"])
log = logging.getLogger("melorin.admin")


async def _add_all_products_to_bundle(session, bundle: Bundle) -> None:
    """A new sales bundle starts with every sellable package, listed."""
    have = set((await session.scalars(select(BundleProduct.product_id).where(BundleProduct.bundle_id == bundle.id))).all())
    ids = (
        await session.scalars(
            select(Product.id).where(Product.is_test.is_(False), Product.archived_at.is_(None)).order_by(Product.sort, Product.created_at)
        )
    ).all()
    for i, pid in enumerate(ids):
        if pid not in have:
            session.add(BundleProduct(bundle_id=bundle.id, product_id=pid, is_listed=True, sort=i))


async def _bundle_product_ids(session, group_id) -> list[str]:
    return [str(x) for x in (await session.scalars(select(BundleProduct.product_id).where(BundleProduct.bundle_id == group_id))).all()]


def _bundle_out(b, members, product_ids=()):
    return {
        "product_ids": list(product_ids),
        **{
            "id": b.id,
            "name": b.name,
            "selection_mode": b.selection_mode,
            "balancing": b.balancing or "round_robin",
            "naming_mode": b.naming_mode,
            "kind_label": b.kind_label,
            "is_enabled": b.is_enabled,
            "reseller_enabled": b.reseller_enabled,
            "sales_limit": b.sales_limit,
            "sold_count": b.sold_count,
            "destinations": [_member_out(m) for m in members],
        },
    }


def _member_out(m: BundleDestination) -> dict:
    return {
        "id": m.id,
        "destination_id": m.destination_id,
        "is_enabled": m.is_enabled,
        "sales_limit": m.sales_limit,
        "sold_count": m.sold_count,
        "sort": m.sort,
        "label": m.label,
    }


async def _members(session, bundle_id) -> list[BundleDestination]:
    q = select(BundleDestination).where(BundleDestination.bundle_id == bundle_id).order_by(BundleDestination.sort)
    return list((await session.scalars(q)).all())


async def _require_destinations(session, destination_ids: list[uuid.UUID]) -> None:
    found = (await session.scalars(select(Destination.id).where(Destination.id.in_(destination_ids)))).all()
    if len(found) != len(set(destination_ids)):
        raise NotFound("مقصد")


async def _require_sellable_setup(session, bundle: Bundle) -> None:
    """Turning a bundle on needs a listed package and a destination that names a real panel object. A destination that is
    only unhealthy or full today does not block: it is simply not offered until it recovers."""
    await session.flush()
    listed = await session.scalar(
        select(BundleProduct.id).where(BundleProduct.bundle_id == bundle.id, BundleProduct.is_listed.is_(True)).limit(1)
    )
    members = await bundle_candidates(session, bundle.id)
    if listed is None or not any(c.member_enabled and not c.identity_missing and not c.remote_missing for c in members):
        raise AppError("BUNDLE_NOT_READY", "برای فعال‌کردن بسته، دست‌کم یک محصول و یک مقصد فروش معتبر در آن لازم است.", 409)


@router.get("/bundles")
async def list_bundles(_: AdminUser, session: Session):
    bundles = (await session.scalars(select(Bundle).order_by(Bundle.created_at.desc()))).all()
    result = []
    for b in bundles:
        result.append(_bundle_out(b, await _members(session, b.id), await _bundle_product_ids(session, b.id)))
    return result


@router.post("/bundles", status_code=201)
async def create_bundle(body: CreateBundle, admin: AdminUser, session: Session):
    if body.selection_mode == "manual" and not body.destination_ids:
        raise AppError("BUNDLE_DESTINATIONS_REQUIRED", "بسته دستی باید حداقل یک مقصد داشته باشد.", 400)
    await _require_destinations(session, body.destination_ids)
    b = Bundle(
        name=body.name,
        selection_mode=body.selection_mode,
        balancing=body.balancing,
        naming_mode=body.naming_mode,
        kind_label=body.kind_label,
        is_enabled=body.is_enabled,
        reseller_enabled=body.reseller_enabled,
        sales_limit=body.sales_limit,
    )
    session.add(b)
    await session.flush()
    for i, did in enumerate(dict.fromkeys(body.destination_ids)):
        label = (body.destination_labels.get(did) or "").strip() or None
        session.add(BundleDestination(bundle_id=b.id, destination_id=did, sort=i, label=label))
    await _add_all_products_to_bundle(session, b)  # every package is sold in a new bundle by default
    await link_bundle_to_resellers(session, b)  # reseller stores get the new bundle too
    audit.record(session, "bundle.created", actor_id=admin.id, actor_type="admin", entity_type="bundle", entity_id=b.id)
    await session.commit()
    return _bundle_out(b, await _members(session, b.id), await _bundle_product_ids(session, b.id))


@router.patch("/bundles/{bundle_id}")
async def update_bundle(bundle_id: uuid.UUID, body: UpdateBundle, admin: AdminUser, session: Session):
    b = await session.get(Bundle, bundle_id)
    if not b:
        raise NotFound("بسته فروش")
    if (
        body.selection_mode == "manual"
        and b.selection_mode != "manual"
        and await session.scalar(select(func.count()).select_from(Product).where(Product.default_bundle_id == b.id))
    ):
        raise AppError(
            "DEFAULT_GROUP_IN_USE",
            "این بسته پیش‌فرض یک یا چند محصول است و نمی‌تواند دستی شود؛ ابتدا بسته پیش‌فرض آن محصولات را تغییر دهید.",
            409,
        )
    turning_on = body.is_enabled is True and not b.is_enabled
    # Explicit null is meaningful only for sales_limit (= unlimited); other fields ignore null.
    for k, v in body.model_dump(exclude_unset=True, exclude={"destination_ids", "destination_labels"}).items():
        if v is not None or k == "sales_limit":
            setattr(b, k, v)
    if body.destination_ids is not None:
        await _require_destinations(session, body.destination_ids)
        if b.selection_mode == "manual" and not body.destination_ids:
            raise AppError("BUNDLE_DESTINATIONS_REQUIRED", "بسته دستی باید حداقل یک مقصد داشته باشد.", 400)
        # Sync instead of delete+insert so each membership's sold_count / limit survives edits.
        existing = {m.destination_id: m for m in await _members(session, b.id)}
        wanted = list(dict.fromkeys(body.destination_ids))
        for did, m in existing.items():
            if did not in wanted:
                await session.delete(m)
        for i, did in enumerate(wanted):
            if did in existing:
                existing[did].sort = i
            else:
                session.add(BundleDestination(bundle_id=b.id, destination_id=did, sort=i))
    if body.destination_labels is not None:
        for m in await _members(session, b.id):
            if m.destination_id in body.destination_labels:
                m.label = (body.destination_labels[m.destination_id] or "").strip() or None
    if turning_on:
        await _require_sellable_setup(session, b)
    await link_bundle_to_resellers(session, b)  # turning "reseller sales" on opens the bundle for every reseller store
    audit.record(session, "bundle.updated", actor_id=admin.id, actor_type="admin", entity_type="bundle", entity_id=b.id)
    await session.commit()
    return _bundle_out(b, await _members(session, b.id), await _bundle_product_ids(session, b.id))


@router.patch("/bundles/{bundle_id}/destinations/{destination_id}")
async def update_bundle_destination(
    bundle_id: uuid.UUID, destination_id: uuid.UUID, body: UpdateBundleDestination, admin: AdminUser, session: Session
):
    member = await session.scalar(
        select(BundleDestination).where(BundleDestination.bundle_id == bundle_id, BundleDestination.destination_id == destination_id)
    )
    if not member:
        raise NotFound("مقصد بسته")
    patch = body.model_dump(exclude_unset=True)
    if patch.get("is_enabled") is not None:
        member.is_enabled = patch["is_enabled"]
    if "sales_limit" in patch:
        member.sales_limit = patch["sales_limit"]
    if "label" in patch:
        member.label = (patch["label"] or "").strip() or None
    audit.record(
        session,
        "bundle_destination.updated",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="bundle",
        entity_id=bundle_id,
        data={"destination_id": str(destination_id), **patch},
    )
    await session.commit()
    return _member_out(member)


def _bundle_product_out(pp: BundleProduct, p: Product) -> dict:
    return {
        "product_id": p.id,
        "code": p.code,
        "name": p.name,
        "traffic_gb": p.traffic_gb,
        "duration_days": p.duration_days,
        "is_active": p.is_active,
        "reseller_enabled": p.reseller_enabled,
        "base_main_price": p.main_price,
        "base_reseller_price": p.reseller_price,
        "main_price": pp.main_price,
        "reseller_price": pp.reseller_price,
        "is_listed": pp.is_listed,
        "sort": pp.sort,
        "is_default": p.default_bundle_id == pp.bundle_id,
    }


@router.get("/bundles/{bundle_id}/products")
async def list_bundle_products(bundle_id: uuid.UUID, _: AdminUser, session: Session):
    if not await session.get(Bundle, bundle_id):
        raise NotFound("بسته فروش")
    rows = (
        await session.execute(
            select(BundleProduct, Product)
            .join(Product, Product.id == BundleProduct.product_id)
            .where(BundleProduct.bundle_id == bundle_id)
            .order_by(BundleProduct.sort, Product.sort)
        )
    ).all()
    return [_bundle_product_out(pp, p) for pp, p in rows]


@router.put("/bundles/{bundle_id}/products/{product_id}")
async def set_bundle_product(bundle_id: uuid.UUID, product_id: uuid.UUID, body: BundleProductIn, admin: AdminUser, session: Session):
    group, product = await session.get(Bundle, bundle_id), await session.get(Product, product_id)
    if not group or not product:
        raise NotFound("بسته فروش یا پکیج")
    if product.is_test:
        raise AppError("TEST_PRODUCT_NOT_SELLABLE", "پکیج تست در بسته فروخته نمی‌شود؛ فقط گروه پیش‌فرض دارد.", 422)
    pp = await session.scalar(select(BundleProduct).where(BundleProduct.bundle_id == group.id, BundleProduct.product_id == product.id))
    if not pp:
        pp = BundleProduct(bundle_id=group.id, product_id=product.id)
        session.add(pp)
    pp.main_price, pp.reseller_price, pp.is_listed, pp.sort = body.main_price, body.reseller_price, body.is_listed, body.sort
    audit.record(
        session,
        "bundle_product.set",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="bundle",
        entity_id=group.id,
        data={
            "product_id": str(product.id),
            "main_price": body.main_price,
            "reseller_price": body.reseller_price,
            "is_listed": body.is_listed,
        },
    )
    hidden = await allocation.stores_below_cost(session, product, allocation.effective_prices(product, pp)[1], group.id)
    await session.commit()
    return {**_bundle_product_out(pp, product), "stores_below_cost": hidden}


@router.delete("/bundles/{bundle_id}/products/{product_id}")
async def remove_bundle_product(bundle_id: uuid.UUID, product_id: uuid.UUID, admin: AdminUser, session: Session):
    product = await session.get(Product, product_id)
    pp = await session.scalar(select(BundleProduct).where(BundleProduct.bundle_id == bundle_id, BundleProduct.product_id == product_id))
    if not pp or not product:
        raise NotFound("پکیج بسته")
    if product.default_bundle_id == bundle_id:
        raise AppError("PRODUCT_DEFAULT_BUNDLE", "این بسته، بسته پیش‌فرض این پکیج است. ابتدا بسته پیش‌فرض پکیج را عوض کنید.", 409)
    audit.record(
        session,
        "bundle_product.removed",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="bundle",
        entity_id=bundle_id,
        data={"product_id": str(product_id)},
    )
    await session.execute(
        delete(StoreBundlePrice).where(StoreBundlePrice.bundle_id == bundle_id, StoreBundlePrice.product_id == product_id)
    )
    await session.delete(pp)
    await session.commit()
    return {"ok": True}


@router.get("/bundle-products/unassigned")
async def unassigned_products(_: AdminUser, session: Session):
    """Sellable products that no bundle sells: customers cannot buy them until an admin puts them in a bundle."""
    rows = (
        await session.scalars(
            select(Product)
            .where(
                Product.is_test.is_(False),
                Product.archived_at.is_(None),
                ~select(BundleProduct.id).where(BundleProduct.product_id == Product.id).exists(),
            )
            .order_by(Product.sort)
        )
    ).all()
    return [{"product_id": p.id, "code": p.code, "name": p.name, "is_active": p.is_active} for p in rows]


@router.put("/bundles/{bundle_id}/stores/{store_id}")
async def set_bundle_store(bundle_id: uuid.UUID, store_id: uuid.UUID, body: dict, admin: AdminUser, session: Session):
    if not await session.get(Bundle, bundle_id) or not await session.get(Store, store_id):
        raise NotFound("گروه یا فروشگاه")
    row = await session.scalar(select(StoreBundle).where(StoreBundle.bundle_id == bundle_id, StoreBundle.store_id == store_id))
    if not row:
        row = StoreBundle(bundle_id=bundle_id, store_id=store_id)
        session.add(row)
    row.is_enabled = bool(body.get("is_enabled", True))
    await session.commit()
    return {"ok": True, "is_enabled": row.is_enabled}


@router.delete("/bundles/{bundle_id}")
async def delete_bundle(bundle_id: uuid.UUID, admin: AdminUser, session: Session):
    b = await session.get(Bundle, bundle_id)
    if not b:
        raise NotFound("بسته فروش")
    products = [x.name for x in (await session.scalars(select(Product).where(Product.default_bundle_id == b.id))).all()]
    if products:
        raise AppError(
            "BUNDLE_IN_USE",
            f"این بسته، بسته پیش‌فرض محصول {_names(products)} است. ابتدا گروه آن محصولات را تغییر دهید.",
            409,
            {"products": products},
        )
    orders = await _count(session, Order, Order.bundle_id == b.id)
    if orders:
        raise AppError(
            "BUNDLE_HAS_HISTORY",
            f"{orders} سفارش از طریق این بسته ساخته شده است؛ حذف آن تاریخچه را خراب می‌کند. به‌جای حذف، بسته را غیرفعال کنید.",
            409,
            {"orders": orders},
        )
    await session.execute(delete(BundleDestination).where(BundleDestination.bundle_id == b.id))
    await session.execute(delete(StoreBundlePrice).where(StoreBundlePrice.bundle_id == b.id))
    await session.execute(delete(BundleProduct).where(BundleProduct.bundle_id == b.id))
    await session.execute(delete(StoreBundle).where(StoreBundle.bundle_id == b.id))
    audit.record(
        session, "bundle.deleted", actor_id=admin.id, actor_type="admin", entity_type="bundle", entity_id=b.id, data={"name": b.name}
    )
    await session.delete(b)
    await _commit_or_conflict(session, "این بسته")
    return {"ok": True}
