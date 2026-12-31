import dataclasses
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core.db import utcnow
from melorin.core.errors import AppError
from melorin.domain.product_snapshot import product_snapshot as _product_snapshot
from melorin.domain import coupon as cdom
from melorin.domain.pricing import Discount, PricingError, Quote, quote
from melorin.kernel.models.catalog import Coupon, CouponRedemption, Product, StoreBundlePrice, StoreProduct
from melorin.kernel.models.stores import Store


async def store_catalog(session: AsyncSession, store: Store) -> list[tuple[Product, StoreProduct]]:
    """Products listed for a store, before bundles are considered. Customers only ever see ``allocation.sellable_products``."""
    q = (
        select(Product, StoreProduct)
        .join(StoreProduct, (StoreProduct.product_id == Product.id) & (StoreProduct.store_id == store.id))
        .where(
            Product.is_active.is_(True),
            Product.archived_at.is_(None),
            Product.is_test.is_(False),
            StoreProduct.is_enabled.is_(True),
            StoreProduct.is_listed.is_(True),
        )
        .order_by(Product.sort, Product.main_price)
    )
    if store.kind == "reseller":
        q = q.where(Product.reseller_enabled.is_(True))  # switched off for resellers = invisible to them
    rows = (await session.execute(q)).all()
    if store.kind == "reseller":  # priced = a store-wide price, or a price of its own in at least one bundle
        bundled = set((await session.scalars(select(StoreBundlePrice.product_id).where(StoreBundlePrice.store_id == store.id))).all())
        return [(p, sp) for p, sp in rows if sp.customer_price or p.id in bundled]
    return [(p, sp) for p, sp in rows if p.currency == store.currency]  # no implicit conversion


async def enabled_for_store(session: AsyncSession, store: Store) -> list[tuple[Product, StoreProduct]]:
    """Products the main store has enabled for ``store`` (a reseller prices these), whether or not a price is set yet."""
    q = (
        select(Product, StoreProduct)
        .join(StoreProduct, (StoreProduct.product_id == Product.id) & (StoreProduct.store_id == store.id))
        .where(Product.is_active.is_(True), Product.archived_at.is_(None), Product.is_test.is_(False), StoreProduct.is_enabled.is_(True))
        .order_by(Product.sort, Product.main_price)
    )
    if store.kind == "reseller":
        q = q.where(Product.reseller_enabled.is_(True))
    return [(p, sp) for p, sp in (await session.execute(q)).all()]


async def get_sellable(
    session: AsyncSession, store: Store, product_id, *, allow_test: bool = False, new_sale: bool = False
) -> tuple[Product, StoreProduct | None]:
    """``new_sale`` = a first purchase (or its quote): a package hidden from the storefront is refused too, whatever the client
    names. Renewals leave it False: the holder of an account keeps renewing it after the package left the shop window."""
    product = await session.get(Product, product_id)
    if not product or not product.is_active or product.archived_at is not None:
        raise AppError("PRODUCT_UNAVAILABLE", "این محصول در دسترس نیست.", 404)
    if product.is_test:
        if not allow_test:
            raise AppError("PRODUCT_UNAVAILABLE", "این محصول در دسترس نیست.", 404)
        return product, None
    if store.kind == "reseller" and not product.reseller_enabled:
        raise AppError("PRODUCT_UNAVAILABLE", "این محصول در دسترس نیست.", 404)
    sp = await session.scalar(select(StoreProduct).where(StoreProduct.store_id == store.id, StoreProduct.product_id == product.id))
    if not sp or not sp.is_enabled or (new_sale and not sp.is_listed):
        raise AppError("PRODUCT_NOT_IN_STORE", "این محصول در این فروشگاه قابل فروش نیست.", 404)
    return product, sp


# ---------------------------------------------------------------- coupons
def to_rule(c: Coupon) -> cdom.CouponRule:
    return cdom.CouponRule(
        code=c.code,
        status=c.status,
        creator_type=c.creator_type,
        scope=c.scope,
        store_id=str(c.store_id) if c.store_id else None,
        allowed_store_ids=tuple(str(x) for x in (c.allowed_store_ids or [])),
        allowed_store_kinds=tuple(c.allowed_store_kinds or []),
        product_ids=tuple(str(x) for x in (c.product_ids or [])),
        percent_bp=c.percent_bp,
        fixed=c.fixed,
        max_discount=c.max_discount,
        min_amount=c.min_amount or 0,
        starts_at=c.starts_at,
        ends_at=c.ends_at,
        max_redemptions=c.max_redemptions,
        per_customer_limit=c.per_customer_limit,
        redemptions=c.redemptions,
        currency=c.currency,
        combinable=c.combinable,
        funded_by=c.funded_by,
    )


def norm_code(code: str) -> str:
    return code.strip().upper()


async def find_coupon(session: AsyncSession, store: Store, code: str, *, lock: bool) -> Coupon | None:
    """Store-owned coupon wins over an Admin domain coupon with the same code (central selection rule)."""
    q = select(Coupon).where(Coupon.code == norm_code(code), or_(Coupon.owner_key == str(store.id), Coupon.owner_key == "admin"))
    rows = sorted((await session.scalars(q)).all(), key=lambda c: 0 if c.owner_key == str(store.id) else 1)
    if not rows:
        return None
    if not lock:
        return rows[0]
    # Lock ONLY the coupon that wins: the losing same-code coupon (e.g. an Admin one while the store has its own) is never
    # held, so it can neither be made to wait nor make other stores' checkouts wait.
    return await session.scalar(select(Coupon).where(Coupon.id == rows[0].id).with_for_update().execution_options(populate_existing=True))


async def customer_redemptions(session: AsyncSession, coupon_id: uuid.UUID, user_id: uuid.UUID, store_id: uuid.UUID) -> int:
    """How often THIS customer used this coupon IN THIS STORE (the per-customer limit is per store, like wallet and test quota)."""
    return (
        await session.scalar(
            select(func.count())
            .select_from(CouponRedemption)
            .where(
                CouponRedemption.coupon_id == coupon_id,
                CouponRedemption.user_id == user_id,
                CouponRedemption.store_id == store_id,
                CouponRedemption.status == "applied",
            )
        )
        or 0
    )


async def resolve_coupon(
    session: AsyncSession, store: Store, user_id: uuid.UUID, product: Product, unit_price: int, code: str | None, *, lock: bool
) -> tuple[Coupon | None, int]:
    """Validate a coupon entirely in Core. With lock=True the coupon row is held until commit (quota is atomic)."""
    if not code or not code.strip():
        return None, 0
    try:
        picked = cdom.pick_one([code])
    except cdom.CouponError as e:
        raise AppError(e.code, e.message, 400) from e
    if picked is None:  # unreachable for a non-blank code; kept so the type is honest
        return None, 0
    code = picked
    c = await find_coupon(session, store, code, lock=lock)
    if not c:
        raise AppError("COUPON_INVALID", "کد تخفیف معتبر نیست.", 400)
    use = cdom.CouponUse(
        store_id=str(store.id),
        store_kind=store.kind,
        product_id=str(product.id),
        amount=unit_price,
        currency=store.currency,
        customer_redemptions=await customer_redemptions(session, c.id, user_id, store.id),
        now=utcnow(),
    )
    try:
        amount = cdom.evaluate(to_rule(c), use)
    except cdom.CouponError as e:
        raise AppError(e.code, e.message, 409 if e.code in ("COUPON_EXHAUSTED", "COUPON_CUSTOMER_LIMIT") else 400) from e
    return c, amount


async def redeem(session: AsyncSession, c: Coupon, *, order_id, user_id, store_id, amount: int, currency: str) -> None:
    """Call only with the coupon row locked (resolve_coupon(lock=True)) inside the order transaction."""
    c.redemptions += 1
    session.add(CouponRedemption(coupon_id=c.id, order_id=order_id, user_id=user_id, store_id=store_id, amount=amount, currency=currency))


async def release_redemption(session: AsyncSession, order_id) -> None:
    """Refund: give quota back (redemption kept for history as reversed)."""
    rows = (
        await session.scalars(select(CouponRedemption).where(CouponRedemption.order_id == order_id, CouponRedemption.status == "applied"))
    ).all()
    for r in rows:
        c = await session.get(Coupon, r.coupon_id, with_for_update=True)
        r.status = "reversed"
        if c and c.redemptions > 0:
            c.redemptions -= 1


async def build_quote(
    session: AsyncSession,
    store: Store,
    product: Product,
    sp: StoreProduct | None,
    coupon: Coupon | None,
    discount: int = 0,
    *,
    main_currency: str | None = None,
    prices: tuple[int, int] | None = None,
    customer_price: int | None = None,
) -> Quote:
    """``customer_price`` is the retail price the core resolved for the bundle being sold (the reseller's bundle price,
    else the store-wide price); without it the store-wide price of ``sp`` is used."""
    if product.is_test:
        return Quote(store.kind, str(product.id), 0, 0, 0, None, store.currency, None)
    if store.kind == "main" and product.currency != store.currency:
        raise AppError("CURRENCY_MISMATCH", "واحد پول محصول با فروشگاه یکسان نیست؛ تبدیل خودکار ارز مجاز نیست.", 409)
    if store.kind == "reseller" and main_currency and product.currency != main_currency:
        raise AppError("CURRENCY_MISMATCH", "واحد پول قیمت نمایندگی با فروشگاه اصلی یکسان نیست.", 409)
    d = Discount(coupon.code, 0, discount, None) if coupon and discount else None
    main_price, reseller_price = prices or (product.main_price, product.reseller_price)  # the core hands over bundle prices
    try:
        return quote(
            store_kind=store.kind,
            product_id=str(product.id),
            main_price=main_price,
            reseller_price=reseller_price,
            customer_price=customer_price if customer_price is not None else (sp.customer_price if sp else None),
            currency=store.currency,
            discount=d,
            reseller_currency=product.currency if store.kind == "reseller" else None,
            # a multi-store (domain) coupon is always the platform's promotion, whatever an old row says
            platform_funded=bool(coupon and (coupon.funded_by == "platform" or coupon.scope == "domain")),
        )
    except PricingError as e:
        raise AppError(e.code, e.message, 409) from e


def product_snapshot(p: Product) -> dict:
    return _product_snapshot(p)


async def check_coupon_products(session: AsyncSession, store: Store | None, product_ids) -> None:
    """A coupon may name only products that exist and, for a reseller store, that the store really sells (enabled for it)."""
    ids = {uuid.UUID(str(x)) for x in product_ids or []}
    if not ids:
        return
    found = set((await session.scalars(select(Product.id).where(Product.id.in_(ids)))).all())
    if found != ids:
        raise AppError("COUPON_PRODUCT_NOT_FOUND", "محصول انتخاب‌شده وجود ندارد.", 400)
    if store is not None and store.kind == "reseller":
        offered = set(
            (
                await session.scalars(
                    select(StoreProduct.product_id).where(
                        StoreProduct.store_id == store.id, StoreProduct.product_id.in_(ids), StoreProduct.is_enabled.is_(True)
                    )
                )
            ).all()
        )
        if offered != ids:
            raise AppError("COUPON_PRODUCT_NOT_IN_STORE", "کد تخفیف فقط برای محصولاتی است که این فروشگاه می‌فروشد.", 400)


async def apply_coupon_patch(c: Coupon, changes: dict) -> None:
    """Edit a coupon through the SAME definition rules as creation (window, quota, value, owner scope), then store the change.

    The edit can only touch the fields CouponPatch exposes; the owning store, scope and funding never move through here.
    """
    rule = dataclasses.replace(to_rule(c), **changes)
    try:
        cdom.validate_definition(rule, creator_store_id=str(c.store_id) if c.store_id else None)
    except cdom.CouponError as e:
        raise AppError(e.code, e.message, 400) from e
    for k, v in changes.items():
        setattr(c, k, v)


def coupon_out(c: Coupon) -> dict:
    return {
        "id": c.id,
        "code": c.code,
        "scope": c.scope,
        "store_id": c.store_id,
        "allowed_store_ids": c.allowed_store_ids,
        "allowed_store_kinds": c.allowed_store_kinds,
        "product_ids": c.product_ids,
        "creator_type": c.creator_type,
        "funded_by": c.funded_by,
        "percent_bp": c.percent_bp,
        "fixed": c.fixed,
        "max_discount": c.max_discount,
        "min_amount": c.min_amount,
        "currency": c.currency,
        "starts_at": c.starts_at,
        "ends_at": c.ends_at,
        "max_redemptions": c.max_redemptions,
        "per_customer_limit": c.per_customer_limit,
        "redemptions": c.redemptions,
        "combinable": c.combinable,
        "status": c.status,
    }
