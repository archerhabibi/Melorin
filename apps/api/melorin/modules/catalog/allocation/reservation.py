"""The place a paid NEW account keeps on a destination until it exists (ADR-001, decision 6).

``hold_place`` runs in the transaction that takes the money: no payment without a place. ``resolve_allocation`` gives the
worker that same destination, never another one. ``consume_place`` / ``release_place`` end the hold with the account or
with the money going back.

Lock order, everywhere: the bundle row, then destinations by id (the bundle's own when buying, the one when completing). ``FOR NO KEY UPDATE``, because rows that
merely reference a bundle or destination (orders, accounts) must not wait on it or deadlock with it.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core.db import utcnow
from melorin.core.errors import AppError
from melorin.domain.order_state import ReservationStatus
from melorin.kernel.models.bundles import Bundle, BundleDestination
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import Destination, DestinationReservation, Panel, ProvisioningAttempt, VpnAccount
from melorin.modules.catalog.allocation.eligibility import (
    LOAD_STATUSES,
    Candidate,
    bundle_candidates,
    bundle_held,
    candidate_of,
    unready_reason,
)
from melorin.modules.catalog.allocation.routing import (
    BALANCING_MODES,
    DEFAULT_BALANCING,
    group_policy_violation,
    select_allocation,
    store_access_enabled,
)
from melorin.modules.panel_integrations.adapters.base import ErrorKind, PanelError


async def lock_bundle(session: AsyncSession, bundle_id: uuid.UUID) -> Bundle | None:
    return await session.get(Bundle, bundle_id, with_for_update={"key_share": True}, populate_existing=True)


async def _lock_destination(session: AsyncSession, destination_id: uuid.UUID) -> None:
    await session.execute(select(Destination.id).where(Destination.id == destination_id).with_for_update(key_share=True))


async def _lock_destinations(session: AsyncSession, bundle_id: uuid.UUID) -> None:
    """Two bundles may share a destination, so the bundle lock alone does not protect its last place."""
    await session.execute(
        select(Destination.id)
        .join(BundleDestination, BundleDestination.destination_id == Destination.id)
        .where(BundleDestination.bundle_id == bundle_id)
        .order_by(Destination.id)
        .with_for_update(key_share=True, of=Destination)
    )


async def reservation_of(session: AsyncSession, order_id: uuid.UUID) -> DestinationReservation | None:
    return await session.scalar(select(DestinationReservation).where(DestinationReservation.order_id == order_id))


async def _choose(session: AsyncSession, order: Order, bundle: Bundle) -> tuple[Candidate | None, list[str]]:
    """The best destination for ``order`` among those able to take one more SALE, counted under the locks."""
    await _lock_destinations(session, bundle.id)
    candidates = await bundle_candidates(session, bundle.id, fresh=True)
    selected = order.selected_destination_id if bundle.selection_mode == "manual" else None
    if not candidates:
        return None, ["هیچ مقصد قابل فروشی در این بسته وجود ندارد."]
    if selected is not None and not any(c.destination_id == selected for c in candidates):
        return None, ["مقصد انتخاب‌شده عضو این بسته نیست."]
    balancing = bundle.balancing if bundle.balancing in BALANCING_MODES else DEFAULT_BALANCING
    return select_allocation(candidates, is_test=order.kind == "test", selected_destination_id=selected, balancing=balancing)


async def _sale_refusal(session: AsyncSession, order: Order, bundle: Bundle) -> str | None:
    return group_policy_violation(
        bundle,
        store_access_enabled=await store_access_enabled(session, order.store_id, bundle.id),
        selected_destination_id=order.selected_destination_id,
        held=sum((await bundle_held(session, bundle.id)).values()),
        is_test=order.kind == "test",
    )


async def _write_hold(session: AsyncSession, order: Order, destination_id: uuid.UUID) -> DestinationReservation:
    hold = DestinationReservation(
        order_id=order.id, destination_id=destination_id, bundle_id=order.bundle_id, status=ReservationStatus.HELD
    )
    session.add(hold)
    order.destination_id = destination_id
    await session.flush()
    return hold


async def hold_place(session: AsyncSession, order: Order) -> DestinationReservation:
    """Reserve one place for a NEW account inside the caller's transaction, or raise. One hold per order.

    Called before any money moves; the caller's rollback releases it, its commit makes it visible to everyone.
    """
    existing = await reservation_of(session, order.id)
    if existing is not None:
        return existing
    if not order.bundle_id:
        raise AppError("BUNDLE_REQUIRED", "برای خرید باید یک بسته فروش انتخاب شود.", 409)
    bundle = await lock_bundle(session, order.bundle_id)
    why = "بسته فروش انتخاب‌شده فعال نیست." if bundle is None else await _sale_refusal(session, order, bundle)
    if bundle is None or why:
        raise AppError("BUNDLE_UNAVAILABLE", why or "", 409)
    chosen, _reasons = await _choose(session, order, bundle)
    if chosen is None:  # the reasons name panels and destinations: not for a customer
        if order.selected_destination_id:
            raise AppError("DESTINATION_UNAVAILABLE", "مقصد انتخاب‌شده فعلاً قابل فروش نیست؛ گزینه دیگری انتخاب کنید.", 409)
        raise AppError("BUNDLE_UNAVAILABLE", "این بسته فعلاً مقصد آماده‌ای برای فروش ندارد.", 409)
    destination = await session.get(Destination, chosen.destination_id)
    if destination is not None:
        destination.last_assigned_at = utcnow()  # the round_robin turn is taken by the sale, once
    return await _write_hold(session, order, chosen.destination_id)


async def consume_place(session: AsyncSession, order_id: uuid.UUID) -> None:
    """The account exists: it occupies the place now. Call in the transaction that activates it."""
    await _end_hold(session, order_id, ReservationStatus.CONSUMED)


async def fulfil_place(session: AsyncSession, order: Order, destination_id: uuid.UUID) -> None:
    """The order's account exists on ``destination_id``: the hold ends and, for a sale, one unit of the bundle's quotas
    is used. Call once, in the transaction that completes the order (worker, reconcile, manual attach)."""
    if order.kind == "renewal":
        return  # renewals reuse an account and hold no place
    bundle = None
    if order.bundle_id and order.kind != "test":  # test accounts never consume a bundle's sales quota
        bundle = await lock_bundle(session, order.bundle_id)
    # The place moves from "held" to "account" in this transaction. A buyer of ANOTHER bundle that shares the destination
    # counts the two separately, so the move must wait for that buyer (and the buyer for it): bundle first, then destination.
    await _lock_destination(session, destination_id)
    if order.bundle_id and order.kind != "test":
        if bundle:
            bundle.sold_count += 1
        member = await session.scalar(
            select(BundleDestination)
            .where(BundleDestination.bundle_id == order.bundle_id, BundleDestination.destination_id == destination_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if member:
            member.sold_count += 1
    hold = await reservation_of(session, order.id)
    if hold is not None and hold.status == ReservationStatus.HELD:
        hold.destination_id = destination_id  # a manual attach may land elsewhere: the row says where the account really is
    await consume_place(session, order.id)  # after the counters: the same sale is never counted twice nor zero times


async def release_place(session: AsyncSession, order_id: uuid.UUID) -> None:
    """The money went back (refund or cancel): the place is free again."""
    await _end_hold(session, order_id, ReservationStatus.RELEASED)


async def _end_hold(session: AsyncSession, order_id: uuid.UUID, status: ReservationStatus) -> None:
    hold = await reservation_of(session, order_id)
    if hold is not None and hold.status == ReservationStatus.HELD:
        hold.status = status


async def _pin_must_stay(session: AsyncSession, order: Order) -> bool:
    """True when the order may already have an account on its destination, so the attempt must go there even if it now
    looks unready: a live account row, or an earlier attempt whose outcome was UNKNOWN (the panel may have created it)."""
    live = await session.scalar(select(VpnAccount.id).where(VpnAccount.order_id == order.id, VpnAccount.status.in_(LOAD_STATUSES)).limit(1))
    if live is not None:
        return True
    unknown = await session.scalar(
        select(ProvisioningAttempt.id)
        .where(ProvisioningAttempt.order_id == order.id, ProvisioningAttempt.error_kind == ErrorKind.UNKNOWN)
        .limit(1)
    )
    return unknown is not None


async def _first_placement(session: AsyncSession, order: Order, bundle: Bundle) -> DestinationReservation:
    """An order that was paid without a hold (before reservations existed): place it now, once."""
    if order.destination_id is not None:  # already pinned: that is its destination, never pick another
        return await _write_hold(session, order, order.destination_id)
    why = await _sale_refusal(session, order, bundle)
    if why:
        raise PanelError(ErrorKind.PERMANENT, why)
    chosen, reasons = await _choose(session, order, bundle)
    if chosen is None:
        detail = "؛ ".join(reasons) if reasons else "هیچ مقصدی تعریف نشده است"
        raise PanelError(ErrorKind.PERMANENT, f"no healthy compatible destination | {detail}")
    destination = await session.get(Destination, chosen.destination_id)
    if destination is not None:
        destination.last_assigned_at = utcnow()
    return await _write_hold(session, order, chosen.destination_id)


async def resolve_allocation(session: AsyncSession, order: Order, product) -> tuple[Destination, Panel, Bundle | None]:
    """(destination, panel, bundle) a NEW account is created on: the reserved one. Raises ``PanelError``.

    Only NEW orders come here: a renewal keeps the account's own destination (see provisioning). The sale was accepted at
    payment, so later changes to the bundle, its membership or its quotas do not undo it; only the state of the
    destination and its panel can delay it. There is no silent failover: an unready destination retries, then refunds.
    """
    if not order.bundle_id:
        raise PanelError(ErrorKind.PERMANENT, "سفارش بدون بسته فروش قابل ساخت نیست.")
    bundle = await lock_bundle(session, order.bundle_id)
    if bundle is None:
        raise PanelError(ErrorKind.PERMANENT, "بسته فروش سفارش پیدا نشد.")
    hold = await reservation_of(session, order.id) or await _first_placement(session, order, bundle)
    destination = await session.get(Destination, hold.destination_id, populate_existing=True)
    panel = await session.get(Panel, destination.panel_id, populate_existing=True) if destination else None
    if destination is None or panel is None:
        raise PanelError(ErrorKind.TRANSIENT, "مقصد یا پنل رزروشده دیگر در دسترس نیست؛ دوباره تلاش می‌شود.")
    why = unready_reason(candidate_of(destination, panel))
    if why and not await _pin_must_stay(session, order):
        raise PanelError(ErrorKind.TRANSIENT, f"مقصد رزروشده فعلاً آماده نیست | {destination.name}: {why}")
    order.destination_id = destination.id
    return destination, panel, bundle
