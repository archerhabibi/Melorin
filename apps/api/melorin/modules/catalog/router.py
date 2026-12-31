import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request

from melorin.core import audit, channel
from melorin.core.scope import StoreScope
from melorin.core.deps import OwnerCtx, Session, StoreCtx, main_store
from melorin.core.errors import AppError, NotFound
from melorin.domain import coupon as cdom
from melorin.domain import pricing
from melorin.domain.store_branding import public_branding
from melorin.modules.catalog import images, logos, queries, service
from melorin.kernel.models.catalog import Coupon
from melorin.modules.catalog.schemas import (
    CatalogItem,
    ProductImageOut,
    CouponIn,
    CouponOut,
    CouponPatch,
    CouponValidateIn,
    BundleOut,
    BundleChoiceOut,
    PublicBranding,
    QuoteRequest,
    QuoteWalletOut,
    QueueAfter,
    RenewalAfter,
    RenewalModeOut,
    RenewalOut,
    StoreOut,
)
from melorin.kernel.models.stores import Store
from melorin.modules.catalog import allocation
from melorin.modules.vpn_accounts import plans, renewal
from melorin.kernel.models.vpn import VpnAccount
from melorin.modules.wallet import service as wallet

public = APIRouter(tags=["catalog"])


def _store_out(s: Store) -> StoreOut:
    branding = public_branding(s.branding)
    return StoreOut(
        id=s.id,
        kind=s.kind,
        name=s.name,
        slug=s.slug,
        currency=s.currency,
        branding=PublicBranding.model_validate(branding) if branding else None,
        bot_username=s.bot_username,
        domain=s.domain,
        bot_messages=s.bot_messages,
        logo=logos.logo_out(s.id, s.logo_version) if s.logo_version else None,
    )


@public.get("/stores/main", response_model=StoreOut)
async def get_main_store(session: Session):
    return _store_out(await main_store(session))


def _site_off(s: Store) -> bool:
    """A reseller whose website switch is off has no public storefront (the Main Store is always served)."""
    return s.kind == "reseller" and not s.site_enabled


def _is_reseller_runner(request: Request) -> bool:
    """True only for the reseller bot runner calling over the private network with its own secret.

    The website switch hides the public storefront; it must not take the reseller's *bot* down (the runner reads the store's
    id and bot texts through this route). A request that came through the reverse proxy (it carries forwarding headers)
    is somebody on the internet and never gets this exception, even if it knows the secret.
    """
    # Read from the request, not declared as a parameter: this must not change the public OpenAPI contract.
    presented_secret = request.headers.get("x-bot-secret", "")
    if not presented_secret or any(h in request.headers for h in ("x-forwarded-for", "x-forwarded-host", "x-real-ip")):
        return False
    bot = channel.identify_bot(presented_secret)
    return bot is not None and bot.may_serve("reseller")


@public.get("/stores/by-slug/{slug}", response_model=StoreOut)
async def store_by_slug(slug: str, session: Session, request: Request):
    s = await queries.active_store_by_slug(session, slug)
    if not s or (_site_off(s) and not _is_reseller_runner(request)):
        raise NotFound("فروشگاه")
    out = _store_out(s)
    if not s.has_website:
        out.domain = None  # the bot shows website buttons only for a store that names its domain
    return out


@public.get("/stores/by-domain/{domain}", response_model=StoreOut)
async def store_by_domain(domain: str, session: Session):
    s = await queries.active_store_by_domain(session, domain)
    if not s or _site_off(s):
        raise NotFound("فروشگاه")
    return _store_out(s)


@public.get("/tls/ask", include_in_schema=False)
async def tls_ask(domain: str, session: Session):
    """Caddy on-demand TLS gate: 200 only for the hostname of an active reseller store, 404 for everything else,
    so certificates are never issued for arbitrary names pointed at this server."""
    host = (domain or "").strip().lower().rstrip(".")
    if not host or len(host) > 253 or not await queries.tls_allowed(session, host):
        raise NotFound("فروشگاه")
    return {"ok": True}


@public.get("/stores/{store_id}", response_model=StoreOut)
async def get_store(store_id: uuid.UUID, session: Session):
    s = await session.get(Store, store_id)
    if not s or s.status != "active":
        raise NotFound("فروشگاه")
    return _store_out(s)


@public.get("/stores/{store_id}/catalog", response_model=list[CatalogItem])
async def catalog(store_id: uuid.UUID, session: Session):
    store = await session.get(Store, store_id)
    if not store or store.status != "active":
        raise NotFound("فروشگاه")
    rows = await allocation.sellable_products_priced(session, store)  # reseller: the lowest valid bundle price ("from")
    return await _items(session, [(p, price) for p, _sp, price in rows], store.currency)


def _item(p, price: int, currency: str, image: ProductImageOut | None) -> CatalogItem:
    return CatalogItem(
        product_id=p.id,
        code=p.code,
        name=p.name,
        description=p.description,
        category=p.category,
        duration_days=p.duration_days,
        traffic_gb=p.traffic_gb,
        max_devices=p.max_devices,
        currency=currency,
        price=price,
        image=image,
    )


async def _items(session, rows: list[tuple], currency: str) -> list[CatalogItem]:
    """Catalog items for ``(product, price)`` rows, each with its picture (one extra query for the whole list)."""
    pictures = await images.images_for(session, [p.id for p, _ in rows])
    return [_item(p, price, currency, pictures.get(p.id)) for p, price in rows]


@public.get("/products/{product_id}/image/{variant}", responses={304: {"description": "Not modified"}})
async def product_image(
    product_id: uuid.UUID, variant: str, request: Request, session: Session, v: str | None = Query(default=None, max_length=32)
):
    """A product's picture (``card`` or ``full``). Public marketing content: no login, cached for a year per ``?v=`` version."""
    return await images.image_response(session, product_id, variant, version=v, if_none_match=request.headers.get("if-none-match"))


@public.get("/stores/{store_id}/logo/{size}", responses={304: {"description": "Not modified"}})
async def store_logo(
    store_id: uuid.UUID,
    size: Annotated[int, Path(ge=1, le=1024)],
    request: Request,
    session: Session,
    v: str | None = Query(default=None, max_length=32),
):
    """A store's logo as a square PNG (``size`` = 32, 64, 128, 180 or 512). Public branding: no login, cached for a year per ``?v=`` version."""
    s = await session.get(Store, store_id)
    if not s or s.status != "active" or (_site_off(s) and not _is_reseller_runner(request)):
        raise NotFound("لوگو")
    return await logos.logo_response(session, s, size, version=v, if_none_match=request.headers.get("if-none-match"))


@public.get("/site/icon", include_in_schema=True, responses={200: {"content": {"image/png": {}, "image/svg+xml": {}}}})
async def site_icon(request: Request, session: Session, size: int = Query(default=32, ge=1, le=1024)):
    """The favicon of the website the visitor is on: the logo of the store that owns the requested hostname (``Host``), or of the
    main store for any other host (the main domain, the admin domain). A store without a logo gets its monogram as SVG, so the
    tab never shows a blank icon. The hostname only ever selects among public stores."""
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
    host = host.rsplit(":", 1)[0] if not host.endswith("]") else host  # drop the port
    s = await queries.active_store_by_domain(session, host) if host else None
    if s is None or _site_off(s):
        s = await main_store(session)
    if not s.logo_version:
        return logos.monogram_response(s.name)
    nearest = min(logos.SIZES, key=lambda n: (n < size, abs(n - size)))  # the smallest rendition that is not smaller than asked
    return await logos.logo_response(session, s, nearest, version=None, if_none_match=request.headers.get("if-none-match"))


@public.get("/stores/{store_id}/bundles", response_model=list[BundleOut])
async def bundles(store_id: uuid.UUID, session: Session):
    """What a customer chooses first: the sales bundles open to this store (each has packages to sell)."""
    store = await session.get(Store, store_id)
    if not store or store.status != "active":
        raise NotFound("فروشگاه")
    return [
        BundleOut(
            id=v.group.id,
            name=v.group.name,
            kind_label=v.group.kind_label,
            selection_mode=v.group.selection_mode,
            naming_mode=v.group.naming_mode,
            destinations=[BundleChoiceOut(id=did, label=label) for did, label in v.destinations],
        )
        for v in await allocation.sellable_bundles(session, store)
    ]


@public.get("/stores/{store_id}/bundles/{bundle_id}/packages", response_model=list[CatalogItem])
async def bundle_packages(store_id: uuid.UUID, bundle_id: uuid.UUID, session: Session):
    store = await session.get(Store, store_id)
    if not store or store.status != "active":
        raise NotFound("فروشگاه")
    rows = await allocation.packages_for_bundle(session, store, bundle_id)
    return await _items(session, [(p, price) for p, _sp, _pp, price in rows], store.currency)


async def _owned_account(session, ctx, account_id) -> VpnAccount:
    return await StoreScope.of(ctx).get(session, VpnAccount, account_id, "اکانت")


@public.get("/stores/{store_id}/accounts/{account_id}/renewal", response_model=RenewalOut)
async def renewal_info(account_id: uuid.UUID, ctx: StoreCtx, session: Session):
    """Everything a channel needs to offer a renewal: may it be renewed, with which package, at what price, and what the
    account will be afterwards. Same core rules as the order itself, so the offer never promises what checkout refuses."""
    account = await _owned_account(session, ctx, account_id)
    grace_days = await renewal.configured_grace_days(session)
    try:
        state = await renewal.check_renewable(session, account, user_id=ctx.user.id, store_id=ctx.store.id, grace_days=grace_days)
    except AppError as e:
        return RenewalOut(
            renewable=False, code=e.code, message=e.message, renew_until=renewal.eligibility(account, grace_days=grace_days).renew_until
        )
    offers = await allocation.renewal_offers(session, ctx.store, account)
    if not offers:
        return RenewalOut(
            renewable=False,
            code="RENEWAL_PRODUCT_UNAVAILABLE",
            message="پکیج این اکانت دیگر فروخته نمی‌شود؛ تمدید ممکن نیست و باید اکانت جدید تهیه کنید.",
            renew_until=state.renew_until,
        )
    product, price = offers[0]
    after = RenewalAfter(**renewal.describe(account, product, grace_days=grace_days))
    modes = [RenewalModeOut(mode=plans.REPLACE, available=True, replace_after=after)]
    check = await plans.check_queueable(session, account, product)
    modes.append(
        RenewalModeOut(
            mode=plans.QUEUE,
            available=check.ok,
            code=check.code,
            message=check.message,
            queue_after=QueueAfter(**plans.describe_queue(account, product)) if check.ok else None,
        )
    )
    return RenewalOut(
        renewable=True,
        renew_until=state.renew_until,
        package=(await _items(session, [(product, price)], ctx.store.currency))[0],
        after=after,
        modes=modes,
    )


@public.get("/stores/{store_id}/accounts/{account_id}/renewal-packages", response_model=list[CatalogItem])
async def renewal_packages(account_id: uuid.UUID, ctx: StoreCtx, session: Session):
    """Kept for older clients: a renewal offers exactly one package (the account's own) at its current price."""
    account = await _owned_account(session, ctx, account_id)
    grace_days = await renewal.configured_grace_days(session)
    if not renewal.eligibility(account, grace_days=grace_days).ok:
        return []
    return await _items(session, list(await allocation.renewal_offers(session, ctx.store, account)), ctx.store.currency)


async def _quote(
    session,
    ctx,
    product_id,
    code,
    *,
    bundle_id=None,
    selected_destination_id=None,
    vpn_account_id=None,
    enforce=False,
    renewal_mode="replace",
):
    product, sp = await service.get_sellable(session, ctx.store, product_id, new_sale=vpn_account_id is None)
    account = await _owned_account(session, ctx, vpn_account_id) if vpn_account_id else None
    if account is not None:
        await renewal.check_renewable(session, account, user_id=ctx.user.id, store_id=ctx.store.id)
        if product.id != account.product_id:
            raise AppError("RENEWAL_PRODUCT_MISMATCH", "تمدید فقط با همان پکیجی انجام می‌شود که اکانت با آن ساخته شده است.", 409)
        if plans.normalize_mode(renewal_mode) == plans.QUEUE:
            (await plans.check_queueable(session, account, product)).raise_if_not_ok()  # same refusal the order would give
    elif plans.normalize_mode(renewal_mode) == plans.QUEUE:
        raise AppError("BAD_RENEWAL_MODE", "تمدید پیش‌خرید فقط برای تمدید اکانت موجود معنا دارد.", 400)
    # Same core rule the order will apply, so a quote never promises what checkout would refuse.
    plan = await allocation.plan_sale(
        session,
        store=ctx.store,
        product=product,
        sp=sp,
        kind="renewal" if account else "purchase",
        account=account,
        bundle_id=bundle_id,
        selected_destination_id=selected_destination_id,
        enforce=enforce,
    )
    coupon, disc = await service.resolve_coupon(session, ctx.store, ctx.user.id, product, plan.unit_price, code, lock=False)
    main = await main_store(session)
    return await service.build_quote(
        session,
        ctx.store,
        product,
        sp,
        coupon,
        disc,
        main_currency=main.currency,
        prices=plan.prices,
        customer_price=plan.unit_price if ctx.store.kind == "reseller" else None,
    ), product


@public.post("/stores/{store_id}/checkout/quote", response_model=QuoteWalletOut)
async def checkout_quote(body: QuoteRequest, ctx: StoreCtx, session: Session):
    """Core-side quote: store, price, coupon and wallet balance. Purchases are wallet-only (v1.1)."""
    q, product = await _quote(
        session,
        ctx,
        body.product_id,
        body.coupon_code,
        bundle_id=body.bundle_id,
        selected_destination_id=body.selected_destination_id,
        vpn_account_id=body.vpn_account_id,
        enforce=True,
        renewal_mode=body.renewal_mode,
    )
    w = await wallet.get_wallet(session, ctx.user.id, ctx.store.id, currency=ctx.store.currency)
    after = after_queue = None
    if body.vpn_account_id:
        owned = await _owned_account(session, ctx, body.vpn_account_id)
        if body.renewal_mode == plans.QUEUE:
            after_queue = QueueAfter(**plans.describe_queue(owned, product))
        else:
            grace_days = await renewal.configured_grace_days(session)
            after = RenewalAfter(**renewal.describe(owned, product, grace_days=grace_days))
    await session.commit()
    funds = pricing.project_wallet(w.balance, q.total)
    return QuoteWalletOut(
        renewal=after,
        renewal_queue=after_queue,
        product_id=product.id,
        product_name=product.name,
        duration_days=product.duration_days,
        traffic_gb=product.traffic_gb,
        unit_price=q.unit_price,
        discount=q.discount,
        total=q.total,
        currency=q.currency,
        coupon_code=q.coupon_code,
        wallet_balance=w.balance,
        sufficient_funds=funds.sufficient,
        balance_after=funds.balance_after,
        shortfall=funds.shortfall,
    )


@public.post("/stores/{store_id}/coupons/validate")
async def validate_coupon(body: CouponValidateIn, ctx: StoreCtx, session: Session):
    q, _ = await _quote(session, ctx, body.product_id, body.code)
    return {"valid": True, "code": q.coupon_code, "discount": q.discount, "total": q.total, "currency": q.currency}


# ---------------- store-scoped coupon management (reseller owner of the store, or Admin) ----------------
def _rule_from_in(body: CouponIn, store: Store, creator_type: str) -> cdom.CouponRule:
    return cdom.CouponRule(
        code=service.norm_code(body.code),
        status=body.status,
        creator_type=creator_type,
        scope="store",
        store_id=str(store.id),
        product_ids=tuple(str(x) for x in body.product_ids or []),
        percent_bp=body.percent_bp,
        fixed=body.fixed,
        max_discount=body.max_discount,
        min_amount=body.min_amount,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        max_redemptions=body.max_redemptions,
        per_customer_limit=body.per_customer_limit,
        currency=store.currency,
    )


@public.get("/stores/{store_id}/coupons", response_model=list[CouponOut])
async def list_coupons(ctx: OwnerCtx, session: Session):
    rows = await queries.coupons_of_store(session, ctx.store.id)
    return [service.coupon_out(c) for c in rows]


@public.post("/stores/{store_id}/coupons", response_model=CouponOut, status_code=201)
async def create_coupon(body: CouponIn, ctx: OwnerCtx, session: Session):
    creator = "admin" if ctx.is_admin and not ctx.is_owner else "reseller"
    rule = _rule_from_in(body, ctx.store, creator)
    try:
        cdom.validate_definition(rule, creator_store_id=str(ctx.store.id))
    except cdom.CouponError as e:
        raise AppError(e.code, e.message, 400) from e
    await service.check_coupon_products(session, ctx.store, body.product_ids)
    if await queries.coupon_code_exists(session, ctx.store.id, rule.code):
        raise AppError("COUPON_EXISTS", "این کد تخفیف قبلاً ساخته شده است.", 409)
    c = Coupon(
        code=rule.code,
        owner_key=str(ctx.store.id),
        store_id=ctx.store.id,
        scope="store",
        creator_type=creator,
        creator_id=ctx.user.id,
        funded_by="store",
        percent_bp=rule.percent_bp,
        fixed=rule.fixed,
        max_discount=rule.max_discount,
        min_amount=rule.min_amount,
        currency=ctx.store.currency,
        starts_at=rule.starts_at,
        ends_at=rule.ends_at,
        max_redemptions=rule.max_redemptions,
        per_customer_limit=rule.per_customer_limit,
        product_ids=[str(x) for x in body.product_ids or []] or None,
        status=rule.status,
    )
    session.add(c)
    await session.flush()
    audit.record(
        session,
        "coupon.created",
        actor_id=ctx.user.id,
        actor_type="admin" if creator == "admin" else "reseller",
        entity_type="coupon",
        entity_id=c.id,
        store_id=ctx.store.id,
        data={"code": c.code},
    )
    await session.commit()
    return service.coupon_out(c)


@public.patch("/stores/{store_id}/coupons/{coupon_id}", response_model=CouponOut)
async def patch_coupon(coupon_id: uuid.UUID, body: CouponPatch, ctx: OwnerCtx, session: Session):
    c = await session.get(Coupon, coupon_id, with_for_update=True)
    if not c or c.owner_key != str(ctx.store.id):
        raise NotFound("کد تخفیف")
    await service.apply_coupon_patch(c, body.model_dump(exclude_none=True))
    audit.record(
        session,
        "coupon.updated",
        actor_id=ctx.user.id,
        actor_type="admin" if ctx.is_admin and not ctx.is_owner else "reseller",
        entity_type="coupon",
        entity_id=c.id,
        store_id=ctx.store.id,
        data=body.model_dump(exclude_none=True, mode="json"),
    )
    await session.commit()
    return service.coupon_out(c)


@public.get("/stores/{store_id}/coupons/redemptions")
async def coupon_redemptions(ctx: OwnerCtx, session: Session):
    rows = await queries.recent_redemptions(session, ctx.store.id)
    return [
        {
            "id": r.id,
            "coupon_id": r.coupon_id,
            "order_id": r.order_id,
            "user_id": r.user_id,
            "amount": r.amount,
            "currency": r.currency,
            "status": r.status,
            "created_at": r.created_at,
        }
        for r in rows
    ]
