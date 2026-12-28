"""Real capacity and sellability of a destination (PG-08): layer 3 of panel health.

A destination points at PasarGuard groups or a user template. A destination is only worth selling when customers created
there can actually connect:  group enabled -> at least one enabled host it gives (by inbound tag or by name, see
``adapters/reach.py``) -> at least one connected node that runs those inbounds.  Layers 1-2 (panel answers, nodes) live in :mod:`melorin.modules.panel_integrations.health`.

Pure functions first (``assess_group``, ``assess_destination``, ``fill_state``), then one loader (:func:`refresh_panel`) that the health job
calls with a live adapter. Rules that matter:

* **Fail open.** A check that cannot run (no permission, panel error, unknown target) never removes a destination from sale: the last
  known verdict stays and the detail says ``check: skipped|failed``. Only a positive finding ("no enabled host", "no connected node",
  "group disabled on the panel") sets ``sellable=False``.
* **Existing accounts are never touched.** ``sellable`` only filters NEW orders (see ``catalog.allocation.routing``).
* **Capacity source.** ``melorin`` counts the accounts Melorin sold; ``panel`` takes the larger of that and the panel's own
  ``total_users`` of the group (plus the sales completed since it was read), so users created outside Melorin also fill the
  destination. Only a destination that is exactly ONE group has a panel count; every other one counts as ``melorin``.
* **Unknown is not free.** Where the panel's count decides and it is missing or old, no NEW sale is taken (unlike the
  health verdict above, which fails open); a place that is already paid for is still provisioned.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core.db import utcnow
from melorin.domain.timeutil import aware
from melorin.domain.order_state import ReservationStatus, VpnStatus
from melorin.kernel.models.vpn import Destination, DestinationReservation, Panel, VpnAccount
from melorin.modules.panel_integrations import capabilities as panel_caps
from melorin.modules.panel_integrations.adapters.base import PanelError, supports
from melorin.modules.panel_integrations.adapters.reach import group_hosts, group_inbound_tags, named_host_ids
from melorin.modules.panel_integrations.targets import effective_destination

log = logging.getLogger("melorin.panel_integrations.capacity")

OK, DEGRADED, BLOCKED = "healthy", "degraded", "blocked"
CAPACITY_SOURCES = ("melorin", "panel")
WARN_AT, CRITICAL_AT, FULL_AT = 80, 95, 100  # percent of capacity
NODE_OK = "connected"
_LOAD_STATUSES = (VpnStatus.ACTIVE, VpnStatus.PROVISIONING)
# Never made, or removed from the panel (revoke deletes the panel user): every other account is still counted by the panel.
_NOT_ON_PANEL_STATUSES = (VpnStatus.PENDING, VpnStatus.REVOKED, VpnStatus.ARCHIVED)


# ---------------------------------------------------------------------------------------------------------------- pure rules
@dataclass
class Assessment:
    status: str = OK
    score: int = 100
    reasons: list[str] = field(default_factory=list)
    hosts: int = 0  # enabled hosts reachable through the destination's inbounds
    nodes: int = 0  # connected nodes that serve them
    total_users: int | None = None  # the panel's own count (a single group only)
    name: str = ""  # the panel's name of the group

    @property
    def sellable(self) -> bool:
        return self.status != BLOCKED

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "score": self.score,
            "reasons": self.reasons[:10],
            "hosts": self.hosts,
            "nodes": self.nodes,
            "total_users": self.total_users,
        }


def tag_cores(inbounds: list[dict]) -> dict[str, set[int]]:
    """inbound tag -> the core config ids that define it, when the panel says so (``core_config_id`` / ``core_id``); else empty."""
    out: dict[str, set[int]] = {}
    for row in inbounds or []:
        tag = row.get("tag") or row.get("inbound_tag")
        core = row.get("core_config_id", row.get("core_id"))
        if tag and isinstance(core, int) and not isinstance(core, bool):
            out.setdefault(str(tag), set()).add(core)
    return out


def assess_group(group: dict, hosts: list[dict], nodes: list[dict], cores: dict[str, set[int]] | None = None) -> Assessment:
    """Can a customer created in ``group`` connect right now? ``blocked`` only on a positive finding."""
    users = group.get("total_users")
    a = Assessment(name=str(group.get("name") or ""), total_users=users if isinstance(users, int) else None)
    if group.get("is_disabled"):
        a.status, a.score = BLOCKED, 0
        a.reasons.append("گروه روی پنل غیرفعال است")
        return a
    tags = group_inbound_tags(group, hosts)
    if not tags and not named_host_ids(group):
        a.status, a.score = BLOCKED, 0
        a.reasons.append("گروه هیچ inbound یا هاستی ندارد؛ کاربرِ این گروه به هیچ سرویسی وصل نمی‌شود")
        return a

    live_hosts = [h for h in group_hosts(group, hosts) if not h.get("is_disabled")]
    tags_with_host = {str(h["inbound_tag"]) for h in live_hosts if h.get("inbound_tag")}
    a.hosts = len(live_hosts)
    if not live_hosts:
        a.status, a.score = BLOCKED, 0
        a.reasons.append("هیچ هاست فعالی برای این گروه نیست")
        return a
    for tag in tags:
        if tag not in tags_with_host:
            a.reasons.append(f"inbound «{tag}» هاست فعال ندارد")

    known_cores = {c for t in tags_with_host for c in (cores or {}).get(t, set())}
    relevant = [n for n in nodes if str(n.get("status") or "").lower() != "disabled"]
    if known_cores:  # the panel told us which core runs these inbounds: only those nodes matter
        relevant = [n for n in relevant if n.get("core_config_id") in known_cores]
    connected = [n for n in relevant if str(n.get("status") or "").lower() == NODE_OK]
    a.nodes = len(connected)
    if nodes and not connected:  # no node data at all is NOT a verdict (this credential may not read nodes)
        a.status, a.score = BLOCKED, 0
        a.reasons.append("هیچ نود متصلی این گروه را سرویس نمی‌دهد")
        return a
    bad = len(relevant) - len(connected)
    if bad:
        a.reasons.append(f"{bad} از {len(relevant)} نود مرتبط خطا دارد")
    missing_tags = len([t for t in tags if t not in tags_with_host])
    if bad or missing_tags:
        a.status = DEGRADED
    node_part = (len(connected) / len(relevant)) if relevant else 1.0
    tag_part = (len(tags_with_host) / len(tags)) if tags else 1.0
    a.score = max(1, min(99, round(100 * (0.5 * node_part + 0.5 * tag_part)))) if a.status == DEGRADED else 100
    return a


def assess_template(template: dict | None, groups: dict[int, Assessment]) -> Assessment:
    """A template creates users in ALL its groups: it sells while at least one of them can serve customers."""
    a = Assessment()
    if template is None:
        a.reasons.append("تمپلیت روی پنل پیدا نشد")
        a.status, a.score = BLOCKED, 0
        return a
    if template.get("is_disabled"):
        a.status, a.score = BLOCKED, 0
        a.reasons.append("تمپلیت روی پنل غیرفعال است")
        return a
    ids = [int(g) for g in (template.get("group_ids") or [])]
    return combine([groups.get(g) for g in ids], missing_reason="تمپلیت گروه معتبری ندارد")


def combine(parts: list[Assessment | None], *, missing_reason: str = "گروه روی پنل پیدا نشد") -> Assessment:
    """Merge several group verdicts: blocked only when ALL are blocked; degraded when some are."""
    a = Assessment()
    known = [p for p in parts if p is not None]
    for p in parts:
        if p is None:
            a.reasons.append(missing_reason)
    if not known:
        a.status, a.score = BLOCKED, 0
        return a
    usable = [p for p in known if p.sellable]
    a.hosts, a.nodes = sum(p.hosts for p in usable), sum(p.nodes for p in usable)
    for p in known:
        a.reasons.extend(p.reasons)
    if not usable:
        a.status, a.score = BLOCKED, 0
    elif len(usable) < len(parts) or any(p.status == DEGRADED for p in usable):
        a.status = DEGRADED
        a.score = round(sum(p.score for p in usable) / len(parts))
    if len(known) == 1 and len(parts) == 1:
        a.total_users = known[0].total_users
    return a


def target_of(panel: Panel, destination: Destination) -> dict:
    return effective_destination(panel.kind, panel.config, destination.target)


def assess_destination(
    panel: Panel, destination: Destination, groups: dict[int, Assessment], templates: dict[int, dict] | None
) -> Assessment | None:
    """Verdict for one destination, or ``None`` when its target is not something this check understands (then nothing changes)."""
    target = target_of(panel, destination)
    if "user_template_id" in target:
        if templates is None:
            return None
        return assess_template(templates.get(int(target["user_template_id"])), groups)
    gids = [int(g) for g in (target.get("group_ids") or [])]
    if not gids:
        return None
    return combine([groups.get(g) for g in gids])


def target_names(target: dict, groups: dict[int, Assessment], templates: dict[int, dict] | None) -> dict:
    """What the panel calls the groups or template a destination points at, so the destination list reads by name, not by id."""
    if "user_template_id" in target:
        tid = int(target["user_template_id"])
        name = str((templates or {}).get(tid, {}).get("name") or "")
        return {"template_names": {str(tid): name}} if name else {}
    ids = [int(g) for g in (target.get("group_ids") or [])]
    names = {str(g): groups[g].name for g in ids if g in groups and groups[g].name}
    return {"group_names": names} if names else {}


def fill_percent(used: int, capacity: int) -> int:
    return 100 if capacity <= 0 else int(used * 100 / capacity)


def fill_state(used: int, capacity: int) -> str:
    """ok | warning (>=80%) | critical (>=95%) | full (>=100%)."""
    pct = fill_percent(used, capacity)
    return "full" if pct >= FULL_AT else "critical" if pct >= CRITICAL_AT else "warning" if pct >= WARN_AT else "ok"


def alert_level(used: int, capacity: int) -> int:
    """The highest announced threshold the fill has reached: 0 | 80 | 95 | 100."""
    pct = fill_percent(used, capacity)
    return FULL_AT if pct >= FULL_AT else CRITICAL_AT if pct >= CRITICAL_AT else WARN_AT if pct >= WARN_AT else 0


USAGE_MAX_AGE = dt.timedelta(minutes=10)  # ADR-001; the health job reads every panel every 2 minutes


def reports_usage(destination: Destination) -> bool:
    """Only a destination that is ONE panel group has a user count of its own on the panel."""
    return destination.target_type == "group"


def capacity_source_of(destination: Destination) -> str:
    """Whose count fills the destination: ``panel`` only where the panel can count it, else Melorin's own accounts."""
    return "panel" if destination.capacity_source != "melorin" and reports_usage(destination) else "melorin"


def panel_users(destination: Destination) -> int | None:
    """R7: the panel's last count of this destination's users (``remote_usage``, always dated by ``remote_usage_at``)."""
    return destination.remote_usage if reports_usage(destination) else None


def live_accounts(destination: Destination, melorin_active: int, held: int = 0, unseen: int = 0) -> int | None:
    """Accounts in service now plus the sales still on their way: what ``least_active`` compares. Expired and used-up
    accounts do not count. Whose accounts count follows the capacity source; None = the panel has to say and has not."""
    if capacity_source_of(destination) != "panel":
        return melorin_active + held
    if destination.remote_active is None or usage_unknown(destination):
        return None
    return max(melorin_active, destination.remote_active + unseen) + held


def usage_unknown(destination: Destination, now: dt.datetime | None = None) -> bool:
    """The panel's count decides this destination's fill and there is no fresh one: how full it is, is not known."""
    if capacity_source_of(destination) != "panel":
        return False
    seen_at = aware(destination.remote_usage_at)
    return destination.remote_usage is None or seen_at is None or (now or utcnow()) - seen_at > USAGE_MAX_AGE


def effective_load(destination: Destination, melorin_active: int, held: int = 0, unseen: int = 0) -> int:
    """What counts against ``capacity``: Melorin's own accounts (or, source=panel, the larger of that and the panel's
    count plus ``unseen``, the sales completed after that count was read), plus the places already paid for and not yet
    turned into an account (``held``)."""
    seen = panel_users(destination)
    if capacity_source_of(destination) == "panel" and seen is not None:
        return max(melorin_active, seen + unseen) + held
    return melorin_active + held


def capacity_view(destination: Destination, melorin_active: int, held: int = 0, unseen: int = 0, on_panel: int | None = None) -> dict:
    """The numbers the admin sees next to a destination, from one place so the list, the picker and alerts agree.

    ``on_panel`` (:func:`on_panel_counts`) only names who made the panel's users; it never changes what fills the place."""
    used = effective_load(destination, melorin_active, held, unseen)
    unknown = usage_unknown(destination)  # never show an unknown fill as free room
    return {
        "capacity": int(destination.capacity or 0),
        "melorin_accounts": melorin_active,
        "live_accounts": live_accounts(destination, melorin_active, held, unseen),
        "reserved": held,
        "panel_users": panel_users(destination),
        "outside_melorin": None if (pu := panel_users(destination)) is None else max(0, pu - max(melorin_active, on_panel or 0)),
        "source": capacity_source_of(destination),
        "panel_users_as_of": destination.remote_usage_at,  # R7: a stored panel number is always shown with its age
        "usage_unknown": unknown,
        "used": used,
        "free": 0 if unknown else max(0, int(destination.capacity or 0) - used),
        "percent": fill_percent(used, int(destination.capacity or 0)),
        "state": "unknown" if unknown else fill_state(used, int(destination.capacity or 0)),
    }


# ---------------------------------------------------------------------------------------------------------------- loader
async def active_counts(session: AsyncSession, destination_ids: list) -> dict:
    """Accounts that occupy a place, per destination; bundles never multiply this. An account whose order still holds a
    reservation is not counted here: its place is that reservation (see :func:`held_counts`)."""
    if not destination_ids:
        return {}
    still_held = exists().where(
        DestinationReservation.order_id == VpnAccount.order_id, DestinationReservation.status == ReservationStatus.HELD
    )
    rows = await session.execute(
        select(VpnAccount.destination_id, func.count())
        .where(VpnAccount.destination_id.in_(destination_ids), VpnAccount.status.in_(_LOAD_STATUSES), ~still_held)
        .group_by(VpnAccount.destination_id)
    )
    return {sid: int(n) for sid, n in rows.all()}


async def on_panel_counts(session: AsyncSession, destination_ids: list) -> dict:
    """Melorin accounts the destination's panel object should still hold, ended ones included (the panel counts those
    too). Not a measure of load: see :func:`active_counts`."""
    if not destination_ids:
        return {}
    rows = await session.execute(
        select(VpnAccount.destination_id, func.count())
        .where(VpnAccount.destination_id.in_(destination_ids), VpnAccount.status.not_in(_NOT_ON_PANEL_STATUSES))
        .group_by(VpnAccount.destination_id)
    )
    return {did: int(n) for did, n in rows.all()}


async def fetch_assessments(adapter) -> tuple[dict[int, Assessment], dict[int, dict] | None]:
    """Read groups, hosts, inbounds, nodes and templates once and assess every group. Raises ``PanelError`` when groups/hosts fail.
    Templates are None when they could not be listed: that is "unknown", not "the panel has no templates"."""
    groups = await adapter.list_groups_full()
    hosts = await adapter.list_hosts()
    try:
        cores = tag_cores(await adapter.list_inbound_details())
    except PanelError:
        cores = {}  # optional refinement: without it every connected node counts
    nodes: list[dict] = []
    if supports(adapter, "node_ops"):
        try:
            nodes = await adapter.list_nodes()
        except PanelError:
            nodes = []
    assessed = {int(g["id"]): assess_group(g, hosts, nodes, cores) for g in groups}
    templates: dict[int, dict] | None = {}
    if hasattr(adapter, "list_templates"):
        try:
            templates = {int(t["id"]): t for t in await adapter.list_templates() if t.get("id") is not None}
        except PanelError:
            templates = None
    return assessed, templates


async def held_counts(session: AsyncSession, destination_ids: list) -> dict:
    """Places paid for and not yet turned into an account, per destination."""
    if not destination_ids:
        return {}
    rows = await session.execute(
        select(DestinationReservation.destination_id, func.count())
        .where(DestinationReservation.destination_id.in_(destination_ids), DestinationReservation.status == ReservationStatus.HELD)
        .group_by(DestinationReservation.destination_id)
    )
    return {did: int(n) for did, n in rows.all()}


async def unseen_counts(session: AsyncSession, destination_ids: list) -> dict:
    """Places turned into accounts AFTER the destination's panel count was read: that count cannot include them yet.
    A reservation is consumed once, so its ``updated_at`` is when that happened."""
    if not destination_ids:
        return {}
    rows = await session.execute(
        select(DestinationReservation.destination_id, func.count())
        .join(Destination, Destination.id == DestinationReservation.destination_id)
        .where(
            DestinationReservation.destination_id.in_(destination_ids),
            DestinationReservation.status == ReservationStatus.CONSUMED,
            DestinationReservation.updated_at > Destination.remote_usage_at,
        )
        .group_by(DestinationReservation.destination_id)
    )
    return {did: int(n) for did, n in rows.all()}


async def _group_facts(adapter) -> dict[int, Assessment] | None:
    """Only what the panel says each group IS (name, users), for when the full check cannot run (e.g. no hosts permission)."""
    try:
        rows = await adapter.list_groups_full()
    except PanelError:
        return None
    return {
        int(g["id"]): Assessment(
            name=str(g.get("name") or ""), total_users=g["total_users"] if isinstance(g.get("total_users"), int) else None
        )
        for g in rows
    }


def store_usage(destination: Destination, users: int, in_service: int | None, at) -> None:
    """One reading of a group: its users and, of those, the ones in service. A panel that ignores the group filter answers
    with everybody, so more in service than in total is no answer."""
    destination.remote_usage, destination.remote_usage_at = users, at
    destination.remote_active = in_service if in_service is not None and in_service <= users else None


async def count_live_users(adapter, group_ids: list[int]) -> dict[int, int]:
    """Users in service per group; {} when the panel cannot say (= unknown, never zero). Does not raise for a panel that is
    down, refuses the request or answers in another shape."""
    if not group_ids or not hasattr(adapter, "live_group_users"):
        return {}
    try:
        return await adapter.live_group_users(group_ids)
    except PanelError as exc:
        log.info("live user count failed: %s", exc.message)
    except (ValueError, TypeError, KeyError, AttributeError):
        log.warning("live user count: unexpected answer from the panel", exc_info=True)
    return {}


async def read_live_users(adapter, destinations) -> dict[int, int]:
    """``count_live_users`` for every group destination that sells."""
    ids = sorted({int(d.remote_target_id) for d in destinations if d.is_enabled and reports_usage(d) and d.remote_target_id})
    return await count_live_users(adapter, ids)


def record_remote(
    destination: Destination,
    groups: dict[int, Assessment] | None,
    templates: dict[int, dict] | None,
    now,
    live: dict[int, int] | None = None,
) -> None:
    """Store what the panel says about the destination's own object. Identity is the panel's id, so a rename keeps the
    destination and only changes ``remote_name``. A listing that could not be read (None) changes nothing."""
    pool = {"group": groups, "template": templates}.get(destination.target_type)
    if pool is None or destination.remote_target_id is None:
        return
    found = pool.get(int(destination.remote_target_id))
    if found is None:
        destination.remote_state = "missing"
        return
    destination.remote_state = "present"
    name = found.name if isinstance(found, Assessment) else str(found.get("name") or "")
    destination.remote_name = name[:120] or destination.remote_name
    users = found.total_users if isinstance(found, Assessment) else None
    if users is not None:
        store_usage(destination, users, (live or {}).get(int(destination.remote_target_id)), now)


@dataclass
class Change:
    destination: str
    kind: str  # sellable | capacity
    old: str | None
    new: str
    detail: str | None = None


async def refresh_panel(session: AsyncSession, panel: Panel, adapter, *, now: dt.datetime | None = None) -> list[Change]:
    """Update every destination of ``panel`` from the live panel and return the transitions worth telling an admin. Never raises."""
    now = now or utcnow()
    destinations = (await session.scalars(select(Destination).where(Destination.panel_id == panel.id))).all()
    if not destinations:
        return []
    allowed = panel_caps.capabilities_of(panel).has("capacity_ops")
    counts = await active_counts(session, [s.id for s in destinations])
    held = await held_counts(session, [s.id for s in destinations])
    assessed: dict[int, Assessment] = {}
    templates: dict[int, dict] | None = None
    facts: dict[int, Assessment] | None = None
    check = "skipped"
    live = await read_live_users(adapter, destinations)  # before the totals: a sale in between raises the total, not this
    if allowed and supports(adapter, "capacity_ops"):
        try:
            assessed, templates = await fetch_assessments(adapter)
            facts, check = assessed, "ok"
        except PanelError as exc:
            check = "failed"
            log.info("capacity check failed panel=%s: %s", panel.id, exc.message)
            facts = await _group_facts(adapter)
        except Exception:
            check = "failed"
            log.warning("capacity check crashed panel=%s", panel.id, exc_info=True)
    elif hasattr(adapter, "list_groups_full"):
        facts = await _group_facts(adapter)  # no verdict allowed, but the user count still has to stay fresh

    changes: list[Change] = []
    for s in destinations:
        s.capacity_checked_at = now
        record_remote(s, facts, templates, now, live)
    unseen = await unseen_counts(session, [s.id for s in destinations])  # after record_remote: against the new reading
    for s in destinations:
        verdict = assess_destination(panel, s, assessed, templates) if check == "ok" else None
        if verdict is not None:
            was = bool(s.sellable)
            s.sellable, s.sellable_reason = verdict.sellable, ("؛ ".join(verdict.reasons)[:300] or None) if not verdict.sellable else None
            names = target_names(target_of(panel, s), assessed, templates)
            s.destination_health = {**verdict.to_dict(), **names, "check": "ok", "checked_at": now.isoformat()}
            if was != s.sellable and s.is_enabled:
                detail_text = s.sellable_reason
                attached, waiting = counts.get(s.id, 0), held.get(s.id, 0)
                if s.remote_state == "missing" and (attached or waiting):
                    detail_text = f"{detail_text or ''}؛ {attached} اکانت و {waiting} سفارشِ منتظرِ ساخت به این مقصد وصل است"
                changes.append(
                    Change(s.name, "sellable", "sellable" if was else "blocked", "sellable" if s.sellable else "blocked", detail_text)
                )
        else:
            detail = dict(s.destination_health or {})
            detail.update(check=check, checked_at=now.isoformat())
            s.destination_health = detail  # keep the last verdict; only say that the latest check did not produce a new one
        used = effective_load(s, counts.get(s.id, 0), held.get(s.id, 0), unseen.get(s.id, 0))
        level = alert_level(used, int(s.capacity or 0))
        if s.is_enabled and level > (s.capacity_alert_level or 0):
            changes.append(Change(s.name, "capacity", str(s.capacity_alert_level or 0), str(level)))
        s.capacity_alert_level = level  # also falls back, so the next climb is announced again
    return changes
