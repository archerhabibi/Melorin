"""WHERE a new VPN account is created: the selection rules (who is eligible lives in ``eligibility``) and the order rules."""

from __future__ import annotations

import datetime as dt
import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from melorin.core.db import utcnow
from melorin.core.errors import AppError
from melorin.kernel.models.stores import Store
from melorin.modules.panel_integrations.adapters.base import ErrorKind, PanelError
from melorin.kernel.models.vpn import Panel, ProvisioningAttempt, Destination, VpnAccount
from melorin.kernel.models.bundles import Bundle, BundleProduct, StoreBundle
from melorin.domain.account_name import clean_custom_name
from melorin.modules.catalog.allocation.eligibility import LOAD_STATUSES, Candidate, bundle_candidates, eligible, reject_reason
from melorin.modules.catalog.allocation.offers import sellable_bundles
from melorin.modules.panel_integrations.targets import effective_destination
from melorin.domain.timeutil import aware as _aware

BALANCING_MODES = ("round_robin", "least_fill", "fill_first")
DEFAULT_BALANCING = "round_robin"
_MIN_DT = dt.datetime.min.replace(tzinfo=dt.UTC)


def _rr_key(c: Candidate):
    """Oldest ``last_assigned_at`` first (never assigned = first). Ties: bundle order, then id."""
    at = _aware(c.last_assigned_at)
    return (at is not None, at or _MIN_DT, c.member_sort, str(c.destination_id))


def _fill_ratio(c: Candidate) -> float:
    return c.active_on_destination / c.capacity if c.capacity > 0 else 1.0


def _least_fill_key(c: Candidate):
    """Emptiest destination first (active / capacity); ties fall back to the round_robin order."""
    return (_fill_ratio(c), *_rr_key(c))


def _fill_first_key(c: Candidate):
    """Lowest bundle ``sort`` until it is full, then the next one; ties: oldest destination, then id."""
    return (c.member_sort, _aware(c.destination_created_at) or _MIN_DT, str(c.destination_id))


_BALANCING_KEYS = {"round_robin": _rr_key, "least_fill": _least_fill_key, "fill_first": _fill_first_key}


def select_allocation(
    candidates: list[Candidate],
    *,
    is_test: bool,
    selected_destination_id: uuid.UUID | None = None,
    balancing: str = DEFAULT_BALANCING,
) -> tuple[Candidate | None, list[str]]:
    """Return (best candidate or None, human-readable reason for every rejected destination).

    Eligibility is applied first (same for every method), then ``balancing`` orders the survivors.
    """
    reasons: list[str] = []
    usable: list[Candidate] = []
    for c in candidates:
        why = reject_reason(c, is_test=is_test, selected_destination_id=selected_destination_id)
        if why:
            reasons.append(f"{c.destination_name}: {why}")
        else:
            usable.append(c)
    if not usable:
        return None, reasons
    key = _BALANCING_KEYS.get(balancing) or _rr_key
    return min(usable, key=key), reasons


def group_policy_violation(group, *, store_access_enabled: bool | None, selected_destination_id: uuid.UUID | None) -> str | None:
    """The one place that says whether a sales bundle may be used for an order. None = allowed.

    ``store_access_enabled`` is None when the store has no explicit row for the group (= allowed).
    """
    if group is None or not group.is_enabled:
        return "بسته فروش انتخاب‌شده فعال نیست."
    if group.sales_limit is not None and group.sold_count >= group.sales_limit:
        return "ظرفیت فروش این بسته تکمیل شده است."
    if store_access_enabled is False:
        return "این بسته برای فروشگاه فعال نیست."
    if group.selection_mode == "manual" and not selected_destination_id:
        return "برای این بسته باید مقصد انتخاب شود."
    if group.selection_mode == "automatic" and selected_destination_id:
        return "در بسته انتخاب خودکار، انتخاب مقصد مجاز نیست."
    return None


async def _store_access_enabled(session: AsyncSession, store_id: uuid.UUID | None, group_id: uuid.UUID) -> bool | None:
    if not store_id:
        return None
    row = await session.scalar(select(StoreBundle).where(StoreBundle.store_id == store_id, StoreBundle.bundle_id == group_id))
    return None if row is None else bool(row.is_enabled)


async def _only_bundle_for(session: AsyncSession, store_id: uuid.UUID, product) -> uuid.UUID | None:
    """Packages have no default bundle. When the buyer named none and exactly one bundle can sell the package to
    this store, that bundle is used; with several the buyer must choose (``BUNDLE_REQUIRED``)."""
    store = await session.get(Store, store_id)
    if store is None:
        return None
    ids = [v.group.id for v in await sellable_bundles(session, store)]
    if not ids:
        return None
    sold = (
        await session.scalars(
            select(BundleProduct.bundle_id).where(
                BundleProduct.product_id == product.id, BundleProduct.bundle_id.in_(ids), BundleProduct.is_listed.is_(True)
            )
        )
    ).all()
    return sold[0] if len(sold) == 1 else None


async def resolve_order_group(
    session: AsyncSession,
    *,
    store_id: uuid.UUID | None,
    product,
    bundle_id: uuid.UUID | None = None,
    selected_destination_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """Order-creation rule shared by every channel: (bundle id, selected destination id) to store on the order.

    An explicit bundle wins, otherwise the product default applies. No bundle at all is an error (there is no
    direct route). An unusable bundle, one that does not sell the package, or one with no destination able to take the
    account raises here, BEFORE payment. In a manual bundle with a single possible destination no choice is needed.
    """
    group_id = bundle_id or getattr(product, "default_bundle_id", None)
    if group_id is None and store_id is not None and not getattr(product, "is_test", False):
        group_id = await _only_bundle_for(session, store_id, product)  # no default bundle: the single bundle that sells it
    if group_id is None:
        raise AppError("BUNDLE_REQUIRED", "برای خرید باید یک بسته فروش انتخاب شود.", 409)
    group = await session.get(Bundle, group_id)
    is_test = bool(getattr(product, "is_test", False))
    members = await bundle_candidates(session, group_id)
    usable = eligible(members, is_test=is_test)
    manual = group is not None and group.selection_mode == "manual"
    if manual and selected_destination_id is None and len(usable) == 1:
        selected_destination_id = usable[0].destination_id
    why = group_policy_violation(
        group,
        store_access_enabled=await _store_access_enabled(session, store_id, group_id),
        # with nothing to choose from, "no destination" below is the true answer, not "choose one"
        selected_destination_id=selected_destination_id or (group_id if manual and not usable else None),
    )
    if why:
        raise AppError("BUNDLE_UNAVAILABLE", why, 409)
    if not is_test:
        sold_here = await session.scalar(
            select(BundleProduct.id).where(BundleProduct.bundle_id == group_id, BundleProduct.product_id == product.id)
        )
        if sold_here is None:
            raise AppError("PRODUCT_NOT_IN_BUNDLE", "این پکیج در بسته انتخاب‌شده فروخته نمی‌شود.", 422)
    if selected_destination_id is not None:
        if not any(c.destination_id == selected_destination_id and c.member_enabled for c in members):
            raise AppError("DESTINATION_NOT_IN_BUNDLE", "مقصد انتخاب‌شده عضو فعال این بسته نیست.", 422)
        if not any(c.destination_id == selected_destination_id for c in usable):
            raise AppError("DESTINATION_UNAVAILABLE", "مقصد انتخاب‌شده فعلاً قابل فروش نیست؛ گزینه دیگری انتخاب کنید.", 409)
    elif not usable:
        raise AppError("BUNDLE_UNAVAILABLE", "این بسته فعلاً مقصد آماده‌ای برای فروش ندارد.", 409)
    return group_id, selected_destination_id


def requested_account_name(group, account_name: str | None) -> str | None:
    """The customer-chosen username part for a bundle. Only \"custom\" bundles take one, and it is optional.

    Returns the cleaned name (``[A-Za-z0-9_-]``, at most 40 chars), or None when the bundle is automatic OR the customer left
    the name empty (provisioning then falls back to the automatic naming). A name that was typed but is unusable (fewer than
    3 valid characters) is still refused, BEFORE any money moves, so a typo never silently becomes a different name.
    """
    if group.naming_mode != "custom":
        return None
    if account_name is None or not account_name.strip():
        return None
    name = clean_custom_name(account_name)
    if len(name) < 3:
        raise AppError(
            "ACCOUNT_NAME_INVALID",
            "نام کاربری معتبر نیست (حداقل ۳ نویسه: حروف انگلیسی، عدد، _ یا -). یا آن را خالی بگذارید تا نام‌گذاری خودکار انجام شود.",
            422,
        )
    return name


async def _load_destination(
    session: AsyncSession, destination_id: uuid.UUID, panel_id: uuid.UUID, group: Bundle
) -> tuple[Destination, Panel, Bundle]:
    """Load the chosen destination and panel rows; a row that vanished mid-transaction is a retryable failure, not an AttributeError."""
    destination = await session.get(Destination, destination_id)
    panel = await session.get(Panel, panel_id)
    if destination is None or panel is None:
        raise PanelError(ErrorKind.TRANSIENT, "مقصد یا پنل انتخاب‌شده دیگر در دسترس نیست؛ تخصیص دوباره تلاش می‌شود.")
    return destination, panel, group


async def _pin_must_stay(session: AsyncSession, order) -> bool:
    """True when the order may already have an account on its pinned destination, so it must NOT be moved.

    A live account row, or an earlier attempt whose outcome was UNKNOWN (timeout: the panel may have created the user), means
    a second account on another panel could be a duplicate. Only an order that provably never reached a panel may be re-placed.
    """
    live = await session.scalar(select(VpnAccount.id).where(VpnAccount.order_id == order.id, VpnAccount.status.in_(LOAD_STATUSES)).limit(1))
    if live is not None:
        return True
    unknown = await session.scalar(
        select(ProvisioningAttempt.id)
        .where(ProvisioningAttempt.order_id == order.id, ProvisioningAttempt.error_kind == ErrorKind.UNKNOWN)
        .limit(1)
    )
    return unknown is not None


async def resolve_allocation(session: AsyncSession, order, product) -> tuple[Destination, Panel, Bundle | None]:
    """Decide (destination, panel, group) for a NEW account. Raises PanelError(PERMANENT) with a reason when impossible.

    Only NEW orders come here: a renewal keeps the account's own destination and never allocates (see provisioning).

    * The bundle row is locked for the whole transaction, so two orders of one bundle are allocated one after the other
      (PostgreSQL ``FOR UPDATE``; a no-op on SQLite where there is only one writer).
    * The first allocation PINS the destination on the order (``destination_id``) and moves ``last_assigned_at`` once.
      Every retry reuses the pin: no turn is wasted and no duplicate account appears on another panel.
    """
    group: Bundle | None = None
    if not order.bundle_id:
        raise PanelError(ErrorKind.PERMANENT, "سفارش بدون بسته فروش قابل ساخت نیست.")
    group = await session.get(Bundle, order.bundle_id, with_for_update=True)
    why = group_policy_violation(
        group,
        store_access_enabled=await _store_access_enabled(session, order.store_id, order.bundle_id),
        selected_destination_id=order.selected_destination_id,
    )
    if why:
        raise PanelError(ErrorKind.PERMANENT, why)
    if group is None:  # group_policy_violation() already reports a missing bundle; this narrows the type
        raise PanelError(ErrorKind.PERMANENT, "بسته فروش سفارش پیدا نشد.")
    balancing = group.balancing if group.balancing in BALANCING_MODES else DEFAULT_BALANCING
    candidates = await bundle_candidates(session, group.id)
    if not candidates:
        raise PanelError(ErrorKind.PERMANENT, "هیچ مقصد قابل فروشی در این بسته وجود ندارد.")
    selected = order.selected_destination_id if group.selection_mode == "manual" else None
    if selected is not None and not any(c.destination_id == selected for c in candidates):
        raise PanelError(ErrorKind.PERMANENT, "مقصد انتخاب‌شده عضو این بسته نیست.")
    is_test = order.kind == "test"

    pinned_id = getattr(order, "destination_id", None)
    if pinned_id is not None:
        pinned = next((c for c in candidates if c.destination_id == pinned_id), None)
        if pinned is not None:
            still_ok = reject_reason(pinned, is_test=is_test, selected_destination_id=selected) is None
            if still_ok or await _pin_must_stay(session, order):
                return await _load_destination(session, pinned.destination_id, pinned.panel_id, group)
        elif await _pin_must_stay(session, order):
            raise PanelError(ErrorKind.TRANSIENT, "مقصد ثابت‌شده‌ی سفارش دیگر در بسته نیست و نباید جابه‌جا شود.")
        # the pinned destination is unusable and provably unused: allocate again below (a fresh turn)

    chosen, reasons = select_allocation(candidates, is_test=is_test, selected_destination_id=selected, balancing=balancing)
    if chosen is None:
        detail = "؛ ".join(reasons) if reasons else "هیچ مقصدی تعریف نشده است"
        raise PanelError(ErrorKind.PERMANENT, f"no healthy compatible destination | {detail}")
    destination, panel, group = await _load_destination(session, chosen.destination_id, chosen.panel_id, group)
    order.destination_id = destination.id
    destination.last_assigned_at = utcnow()
    return destination, panel, group


def placement_snapshot(*, order, group: Bundle | None, panel: Panel, destination: Destination, remote_ref: str | None) -> dict:
    """Immutable audit snapshot stored on the account at creation. Destination keys only: never credentials, tokens or other config."""
    checked = destination.destination_health or {}
    return {
        "v": 1,
        "allocated_at": utcnow().replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "bundle_id": str(order.bundle_id) if order.bundle_id else None,
        "balancing": (group.balancing if group is not None else None) or DEFAULT_BALANCING,
        "selected_by": "manual" if order.selected_destination_id else "automatic",
        "panel": {"id": str(panel.id), "name": panel.name, "kind": panel.kind},
        "destination": {"id": str(destination.id), "name": destination.name},
        "target": effective_destination(panel.kind, panel.config, destination.target),
        # What the last capacity check called them, so support reads names instead of ids.
        **{key: checked[key] for key in ("group_names", "template_names") if key in checked},
        "remote_ref": remote_ref,
    }
