"""WHICH destinations of a bundle can take one more account right now (ADR-001).

The single rule behind the storefront list, the quote, the order and the provisioning worker: pure checks on a
``Candidate`` plus the loader that fills it from ``bundle -> bundle_destinations -> destination -> panel``.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.domain.order_state import ReservationStatus, VpnStatus
from melorin.domain.panel_health import SELLABLE_STATES
from melorin.kernel.models.bundles import BundleDestination
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import Destination, DestinationReservation, Panel
from melorin.modules.panel_integrations.adapters import providers
from melorin.modules.panel_integrations.capacity import (
    active_counts,
    effective_load,
    held_counts,
    live_accounts,
    unseen_counts,
    usage_unknown,
)
from melorin.modules.panel_integrations.targets import normalize_target, validate_target

LOAD_STATUSES = (VpnStatus.ACTIVE, VpnStatus.PROVISIONING)  # an account in one of these may exist on its panel


@dataclasses.dataclass(frozen=True)
class Candidate:
    """A destination seen through its panel and its membership in one bundle. Plain data, no ORM."""

    destination_id: uuid.UUID
    destination_name: str
    panel_id: uuid.UUID
    panel_name: str
    destination_enabled: bool
    panel_enabled: bool
    panel_healthy: bool
    allow_test: bool
    capacity: int
    active_on_destination: int
    member_enabled: bool = True
    member_sort: int = 0
    member_sales_limit: int | None = None
    member_sold: int = 0
    label: str | None = None  # what a customer of a manual bundle sees (never the panel's or destination's own name)
    last_assigned_at: dt.datetime | None = None  # round_robin key: written once per NEW order, never by a renewal
    destination_created_at: dt.datetime | None = None  # fill_first tie-break (oldest destination first)
    target_error: str | None = None  # why the stored target is unusable for its panel kind (None = valid)
    identity_missing: bool = False  # the provider needs one canonical target and this destination has none (``legacy``)
    remote_missing: bool = False  # the panel no longer lists this target
    destination_sellable: bool = True  # PG-08 sell-guard: the group/host/node state on the panel
    destination_reason: str | None = None
    usage_unknown: bool = False
    live_accounts: int | None = None  # least_active key: accounts in service now; None = not known (never read as zero)


def unready_reason(c: Candidate) -> str | None:
    """Why no account can be created on ``c`` now, whoever paid: state of the destination and its panel only."""
    if not c.destination_enabled:
        return "مقصد غیرفعال است"
    if not c.panel_enabled:
        return "پنل غیرفعال است"
    if not c.panel_healthy:
        return "پنل سالم نیست"
    if c.target_error:
        return f"مقصد نامعتبر است: {c.target_error}"
    if c.identity_missing:
        return "مقصد به یک گروه/تمپلیت/اینباند مشخص وصل نیست"
    if c.remote_missing:
        return "مقصد دیگر روی پنل وجود ندارد"
    if not c.destination_sellable:
        return f"مقصد روی پنل قابل فروش نیست: {c.destination_reason or 'سلامت مقصد تأیید نشده'}"
    return None


def reject_reason(c: Candidate, *, is_test: bool, selected_destination_id: uuid.UUID | None = None) -> str | None:
    """Why ``c`` cannot take a new SALE, or None when it can."""
    why = unready_reason(c)
    if why:
        return why
    if c.usage_unknown:  # unknown is not free; a place that is already paid for is not undone by it
        return "تعداد کاربران این مقصد از پنل خوانده نشده یا قدیمی است (یا منبع ظرفیت را «ملورین» بگذارید)"
    if is_test and not c.allow_test:
        return "اکانت تست برای این مقصد مجاز نیست"
    if not c.member_enabled:
        return "عضویت مقصد در بسته غیرفعال است"
    if c.member_sales_limit is not None and c.member_sold >= c.member_sales_limit:
        return "سقف فروش مقصد در بسته تکمیل شده است"
    if selected_destination_id is not None and c.destination_id != selected_destination_id:
        return "مقصد انتخاب‌شده نیست"
    if c.active_on_destination >= c.capacity:
        return "ظرفیت مقصد پر است"
    return None


async def bundle_held(session: AsyncSession, bundle_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """Sales of this bundle that are paid and not yet counted in ``sold_count``, per destination (test accounts never count)."""
    rows = await session.execute(
        select(DestinationReservation.destination_id, func.count())
        .join(Order, Order.id == DestinationReservation.order_id)
        .where(
            DestinationReservation.bundle_id == bundle_id,
            DestinationReservation.status == ReservationStatus.HELD,
            Order.kind != "test",
        )
        .group_by(DestinationReservation.destination_id)
    )
    return {did: int(n) for did, n in rows.all()}


def candidate_of(
    destination: Destination,
    panel: Panel,
    member: BundleDestination | None = None,
    *,
    accounts: int = 0,
    held: int = 0,
    unseen: int = 0,
    bundle_held_here: int = 0,
) -> Candidate:
    """``member`` None: the destination on its own, for a place already paid for."""
    return Candidate(
        destination_id=destination.id,
        destination_name=destination.name,
        panel_id=panel.id,
        panel_name=panel.name,
        destination_enabled=bool(destination.is_enabled),
        panel_enabled=bool(panel.is_enabled),
        panel_healthy=panel.health_status in SELLABLE_STATES,
        allow_test=bool(destination.allow_test),
        capacity=int(destination.capacity or 0),
        active_on_destination=effective_load(destination, accounts, held, unseen),
        member_enabled=bool(member.is_enabled) if member else True,
        member_sort=int(member.sort or 0) if member else 0,
        member_sales_limit=member.sales_limit if member else None,
        member_sold=(int(member.sold_count or 0) + bundle_held_here) if member else 0,
        label=member.label if member else None,
        last_assigned_at=destination.last_assigned_at,
        destination_created_at=destination.created_at,
        identity_missing=destination.target_type == "legacy" and bool(providers.target_kinds(panel.kind)),
        remote_missing=destination.remote_state == "missing",
        destination_sellable=bool(destination.sellable) if destination.sellable is not None else True,
        usage_unknown=usage_unknown(destination),
        live_accounts=live_accounts(destination, accounts, held, unseen),
        destination_reason=destination.sellable_reason,
        target_error="؛ ".join(
            validate_target(panel.kind, normalize_target(destination.target), api_style=(panel.config or {}).get("api_style"))
        )
        or None,
    )


def sale_blocker(destination: Destination, panel: Panel, *, accounts: int, held: int, unseen: int = 0) -> str | None:
    """Why the destination itself can take no new sale now (no bundle involved): what the admin is shown beside it."""
    return reject_reason(candidate_of(destination, panel, accounts=accounts, held=held, unseen=unseen), is_test=False)


async def bundle_candidates(session: AsyncSession, bundle_id: uuid.UUID, *, fresh: bool = False) -> list[Candidate]:
    """Every destination of the bundle (eligible or not), in the bundle's own order. ``fresh`` re-reads rows this session
    already holds: required after taking their locks."""
    query = (
        select(BundleDestination, Destination, Panel)
        .join(Destination, Destination.id == BundleDestination.destination_id)
        .join(Panel, Panel.id == Destination.panel_id)
        .where(BundleDestination.bundle_id == bundle_id)
        .order_by(BundleDestination.sort, Destination.created_at, Destination.id)
    )
    rows = (await session.execute(query.execution_options(populate_existing=fresh))).all()
    ids = [d.id for _, d, _ in rows]
    accounts, held = await active_counts(session, ids), await held_counts(session, ids)
    unseen = await unseen_counts(session, ids)
    sold_here = await bundle_held(session, bundle_id)
    return [
        candidate_of(
            d,
            p,
            m,
            accounts=accounts.get(d.id, 0),
            held=held.get(d.id, 0),
            unseen=unseen.get(d.id, 0),
            bundle_held_here=sold_here.get(d.id, 0),
        )
        for m, d, p in rows
    ]


def eligible(candidates: list[Candidate], *, is_test: bool = False) -> list[Candidate]:
    return [c for c in candidates if reject_reason(c, is_test=is_test) is None]


def customer_labels(candidates: list[Candidate]) -> dict[uuid.UUID, str]:
    """The names a customer picks between. Numbered over ALL enabled members, so a full one does not renumber the rest.
    Two destinations given the same name get a number too: two identical buttons cannot be told apart."""
    out: dict[uuid.UUID, str] = {}
    seen: Counter[str] = Counter()
    for i, c in enumerate(c for c in candidates if c.member_enabled):
        label = c.label or f"گزینه {i + 1}"
        seen[label] += 1
        out[c.destination_id] = label if seen[label] == 1 else f"{label} ({seen[label]})"
    return out
