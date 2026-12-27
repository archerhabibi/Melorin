"""WHERE a new VPN account is created: the selection rules (who is eligible lives in ``eligibility``) and the order rules."""

from __future__ import annotations

import datetime as dt
import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from melorin.core.db import utcnow
from melorin.core.errors import AppError
from melorin.kernel.models.stores import Store
from melorin.kernel.models.vpn import Panel, Destination
from melorin.kernel.models.bundles import Bundle, BundleProduct, StoreBundle
from melorin.domain.account_name import clean_custom_name
from melorin.modules.catalog.allocation.eligibility import Candidate, bundle_candidates, bundle_held, eligible, reject_reason
from melorin.modules.catalog.allocation.offers import sellable_bundles
from melorin.modules.panel_integrations.targets import effective_destination
from melorin.domain.timeutil import aware as _aware

BALANCING_MODES = ("round_robin", "least_active", "least_fill", "fill_first")
DEFAULT_BALANCING = "round_robin"
_MIN_DT = dt.datetime.min.replace(tzinfo=dt.UTC)


def _rr_key(c: Candidate):
    """Oldest ``last_assigned_at`` first (never assigned = first). Ties: bundle order, then id."""
    at = _aware(c.last_assigned_at)
    return (at is not None, at or _MIN_DT, c.member_sort, str(c.destination_id))


def _least_active_key(c: Candidate):
    """Fewest accounts in service (expired and used-up ones do not count; paid places on their way do). A destination
    whose count is not known goes after every known one; ties and unknowns follow the round_robin order."""
    return (c.live_accounts is None, c.live_accounts or 0, *_rr_key(c))


def _fill_ratio(c: Candidate) -> float:
    return c.active_on_destination / c.capacity if c.capacity > 0 else 1.0


def _least_fill_key(c: Candidate):
    """Emptiest destination first (active / capacity); ties fall back to the round_robin order."""
    return (_fill_ratio(c), *_rr_key(c))


def _fill_first_key(c: Candidate):
    """Lowest bundle ``sort`` until it is full, then the next one; ties: oldest destination, then id."""
    return (c.member_sort, _aware(c.destination_created_at) or _MIN_DT, str(c.destination_id))


_BALANCING_KEYS = {
    "round_robin": _rr_key,
    "least_active": _least_active_key,
    "least_fill": _least_fill_key,
    "fill_first": _fill_first_key,
}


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


def group_policy_violation(
    group, *, store_access_enabled: bool | None, selected_destination_id: uuid.UUID | None, held: int = 0, is_test: bool = False
) -> str | None:
    """The one place that says whether a sales bundle may be used for an order. None = allowed.

    ``store_access_enabled`` is None when the store has no explicit row for the group (= allowed). ``held`` counts
    the bundle's paid sales still waiting for their account: they use up ``sales_limit`` too. A test account has no
    destination picker, so a manual bundle does not require a choice for it: the system picks.
    """
    if group is None or not group.is_enabled:
        return "بسته فروش انتخاب‌شده فعال نیست."
    if group.sales_limit is not None and group.sold_count + held >= group.sales_limit:
        return "ظرفیت فروش این بسته تکمیل شده است."
    if store_access_enabled is False:
        return "این بسته برای فروشگاه فعال نیست."
    if group.selection_mode == "manual" and not selected_destination_id and not is_test:
        return "برای این بسته باید مقصد انتخاب شود."
    if group.selection_mode == "automatic" and selected_destination_id:
        return "در بسته انتخاب خودکار، انتخاب مقصد مجاز نیست."
    return None


async def store_access_enabled(session: AsyncSession, store_id: uuid.UUID | None, group_id: uuid.UUID) -> bool | None:
    """The store's own switch for the bundle (None = no row = allowed). False too for a reseller store when the bundle
    is closed to resellers: hiding it from their list alone did not stop a request that named it."""
    if not store_id:
        return None
    store, bundle = await session.get(Store, store_id), await session.get(Bundle, group_id)
    if store is not None and bundle is not None and store.kind == "reseller" and not bundle.reseller_enabled:
        return False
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
        store_access_enabled=await store_access_enabled(session, store_id, group_id),
        held=sum((await bundle_held(session, group_id)).values()),
        is_test=is_test,
        # with nothing to choose from, "no destination" below is the true answer, not "choose one"
        selected_destination_id=selected_destination_id or (group_id if manual and not usable else None),
    )
    if why:
        raise AppError("BUNDLE_UNAVAILABLE", why, 409)
    if not is_test:
        sold_here = await session.scalar(  # a package hidden in the bundle is not sold in it, whatever the client names
            select(BundleProduct.id).where(
                BundleProduct.bundle_id == group_id, BundleProduct.product_id == product.id, BundleProduct.is_listed.is_(True)
            )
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
