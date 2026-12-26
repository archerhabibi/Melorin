"""Admin API - destinations (مقصد): what a panel offers (groups, templates, inbounds) and destination slots built from them.

A destination (UI: مقصد) is one panel plus one target plus a capacity. This module lists what the panel really has, checks a
stored target against it (warnings, never a blocker: a panel that is down must not stop an admin from saving) and creates
many slots at once (wizard / sync with the panel).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field

from melorin.modules.panel_integrations.adapters import providers
from melorin.core import audit
from melorin.core.db import utcnow
from melorin.core.deps import AdminUser, Session
from melorin.core.errors import AppError, NotFound
from melorin.core.limits import INT32_MAX
from melorin.kernel.models.vpn import Panel, Destination
from melorin.modules.panelops import panel_preview, queries
from melorin.modules.panelops.panel_probes import fetch_listing, live_group_health
from melorin.modules.panel_integrations.targets import effective_destination, identity_of, normalize_target, validate_target

router = APIRouter(prefix="/admin", tags=["admin"])

DEFAULT_CAPACITY = 500  # the value every group has today; editable per destination afterwards


def api_style(panel: Panel) -> str | None:
    return (panel.config or {}).get("api_style")


def check_target(panel: Panel, target: dict | None) -> dict | None:
    """Normalise and validate a target for ``panel``. Raises a 422 with every problem; returns the stored form (None = inherit)."""
    stored = normalize_target(target)
    problems = validate_target(panel.kind, stored, api_style=api_style(panel))
    if problems:
        raise AppError("INVALID_TARGET", "؛ ".join(problems), 422, {"errors": problems})
    return stored


def listing_warnings(panel: Panel, target: dict | None, listing: dict | None) -> list[str]:
    """Compare ``target`` with the panel's own listing. Only warnings: the panel may change after saving."""
    if not target:
        return []
    if listing is None:
        return ["پنل در دسترس نیست یا فهرست مقصد ندارد؛ وجود مقصد روی پنل بررسی نشد."]
    return providers.target_warnings(panel.kind, target, listing)


async def ensure_identity_free(session, panel: Panel, target: dict | None, *, exclude: uuid.UUID | None = None) -> dict:
    """The identity columns for ``target``; 409 when another destination of the panel already is that object."""
    target_type, remote_id = identity_of(panel.kind, target)
    if remote_id is not None:
        for other in await queries.destinations_of_panel(session, panel.id):
            if other.id != exclude and (other.target_type, other.remote_target_id) == (target_type, remote_id):
                raise AppError(
                    "DESTINATION_EXISTS",
                    f"این مقصد قبلاً ثبت شده است: {other.name}",
                    409,
                    {"destination_id": str(other.id)},
                )
    return {"target_type": target_type, "remote_target_id": remote_id}


async def duplicate_warning(session, panel: Panel, target: dict | None, *, exclude: uuid.UUID | None = None) -> list[str]:
    """Two slots on one panel aimed at the same destination count the same users twice: say so."""
    if not target:
        return []
    rows = await queries.destinations_of_panel(session, panel.id)
    same = [s.name for s in rows if s.id != exclude and normalize_target(s.target) == target]
    return [f"مقصد دیگری روی همین پنل (همین گروه/اینباند) وجود دارد: {', '.join(same)}"] if same else []


async def target_warnings(session, panel: Panel, target: dict | None, *, exclude: uuid.UUID | None = None) -> list[str]:
    if not target:
        return []
    listing = await fetch_listing(panel)
    return [*listing_warnings(panel, target, listing), *await duplicate_warning(session, panel, target, exclude=exclude)]


class TargetsPreview(BaseModel):
    """Where and how to reach a PasarGuard panel that is being added or edited. ``panel_id``: reuse its stored credential."""

    kind: str = Field(default="pasarguard", pattern="^pasarguard$")
    base_url: str = Field(min_length=8, max_length=500)
    credentials: dict[str, Annotated[str, Field(max_length=4096)]] | None = Field(default=None, max_length=4)
    verify_tls: bool = True
    panel_id: uuid.UUID | None = None


class PreviewGroup(BaseModel):
    id: int
    name: str
    disabled: bool | None = None  # None: the panel role may only read names
    total_users: int | None = None
    inbound_tags: list[str] | None = None  # includes the inbounds of the hosts the group names
    host_ids: list[int] | None = None  # hosts the group names one by one (empty: whole inbounds only)


class PreviewTemplate(BaseModel):
    id: int
    name: str
    data_limit: int = 0
    expire_duration: int = 0
    group_ids: list[int] = []
    disabled: bool = False


class TargetsPreviewOut(BaseModel):
    groups: list[PreviewGroup]
    templates: list[PreviewTemplate]
    details_available: bool
    templates_available: bool


@router.post("/panels/targets-preview", response_model=TargetsPreviewOut)
async def preview_panel_targets(body: TargetsPreview, _: AdminUser, session: Session):
    """The groups and user templates of a panel by name, before it is saved. Stores nothing."""
    credentials = body.credentials
    if not credentials:
        panel = await session.get(Panel, body.panel_id) if body.panel_id else None
        if not panel:
            raise AppError("PANEL_CREDENTIALS_REQUIRED", "برای دریافت گروه‌ها، اعتبارنامه‌ی پنل را وارد کنید.", 422)
        credentials = panel_preview.reusable_credentials(panel, kind=body.kind, base_url=body.base_url, verify_tls=body.verify_tls)
    return await panel_preview.preview_listing(kind=body.kind, base_url=body.base_url, credentials=credentials, verify_tls=body.verify_tls)


@router.get("/panels/{panel_id}/targets")
async def panel_targets(panel_id: uuid.UUID, _: AdminUser, session: Session):
    """The panel's own groups/templates (PasarGuard) or inbounds (Sanaei), each marked with the destinations already using it."""
    panel = await session.get(Panel, panel_id)
    if not panel:
        raise NotFound("پنل")
    listing = await fetch_listing(panel)
    if listing is None:
        raise AppError("TARGETS_UNAVAILABLE", "فهرست گروه/اینباند از پنل خوانده نشد (پنل در دسترس نیست یا پشتیبانی نمی‌کند).", 502)
    destinations = await queries.destinations_of_panel(session, panel.id)

    targets = [(s, normalize_target(s.target)) for s in destinations]
    # A destination without a target of its own sells on the panel's config. That is reported apart from ``used_by``, which
    # decides what the wizard still offers.
    default = normalize_target(effective_destination(panel.kind, panel.config, None)) or {}
    if "user_template_id" in default:
        default.pop("group_ids", None)  # the template decides the groups

    def holds(target: dict, key: str, value: int) -> bool:
        have = target.get(key)
        return value in have if isinstance(have, list) else have == value

    def ref(destination: Destination) -> dict:
        return {"id": str(destination.id), "name": destination.name}

    def used(key: str, value: int) -> list[dict]:
        return [ref(s) for s, target in targets if target and holds(target, key, value)]

    def by_default(key: str, value: int) -> list[dict]:
        return [ref(s) for s, target in targets if not target] if holds(default, key, value) else []

    health = await live_group_health(panel) or {}  # PG-08: each group with its real state (a broken one is flagged, not hidden)
    for g in listing.get("groups", []):
        g["health"] = health.get(g["id"])
        g["used_by"] = used("group_ids", g["id"])
        g["default_of"] = by_default("group_ids", g["id"])
    for t in listing.get("templates", []):
        t["used_by"] = used("user_template_id", t["id"])
        t["default_of"] = by_default("user_template_id", t["id"])
    for i in listing.get("inbounds", []):
        i["used_by"] = used("inbound_ids", i["id"])
    return {"panel_id": panel.id, "panel_kind": panel.kind, "capacity_default": DEFAULT_CAPACITY, **listing}


class ServersFromTargets(BaseModel):
    """Wizard / sync: one destination slot per chosen group, template or inbound (or per ``set`` of inbounds)."""

    kind: str = Field(pattern="^(group|template|inbound)$")
    ids: list[Annotated[int, Field(ge=0, le=INT32_MAX)]] = Field(min_length=1, max_length=200)
    capacity: int = Field(default=DEFAULT_CAPACITY, gt=0, le=100000)
    allow_test: bool = True
    limits_from: str | None = Field(default=None, pattern="^(product|template)$")  # templates only
    group_as_one: bool = False  # inbound only: put ALL chosen inbounds in ONE slot (a set) instead of one slot each


def _target_for(kind: str, value: list[int] | int, limits_from: str | None) -> dict:
    if kind == "group":
        return {"group_ids": [value]}
    if kind == "template":
        return {"user_template_id": value, **({"limits_from": limits_from} if limits_from else {})}
    return {"inbound_ids": value if isinstance(value, list) else [value]}


@router.post("/panels/{panel_id}/destinations/from-targets", status_code=201)
async def create_servers_from_targets(panel_id: uuid.UUID, body: ServersFromTargets, admin: AdminUser, session: Session):
    panel = await session.get(Panel, panel_id)
    if not panel:
        raise NotFound("پنل")
    if body.kind in ("group", "template") and body.kind not in providers.target_kinds(panel.kind):
        raise AppError("INVALID_TARGET", "گروه و تمپلیت فقط برای پنل پاسارگارد است.", 422)
    if body.kind == "inbound" and "inbound" not in providers.target_kinds(panel.kind):
        raise AppError("INVALID_TARGET", "اینباند فقط برای پنل سنایی است.", 422)
    read_at = utcnow()  # before the call: a sale completing during it is counted twice for one round, never missed
    listing = await fetch_listing(panel) or {}
    group_users = {g["id"]: g.get("total_users") for g in listing.get("groups", [])}
    names = {
        "group": {g["id"]: g["name"] for g in listing.get("groups", [])},
        "template": {t["id"]: t["name"] for t in listing.get("templates", [])},
        "inbound": {i["id"]: (i.get("remark") or f"inbound {i['id']}") for i in listing.get("inbounds", [])},
    }[body.kind]
    label = {"group": "گروه", "template": "تمپلیت", "inbound": "اینباند"}[body.kind]

    units: list[list[int] | int] = (
        [list(dict.fromkeys(body.ids))] if (body.kind == "inbound" and body.group_as_one) else list(dict.fromkeys(body.ids))
    )
    registered = await queries.destinations_of_panel(session, panel.id)
    existing = [normalize_target(s.target) for s in registered]
    taken = {(s.target_type, s.remote_target_id) for s in registered}
    created, skipped = [], []
    for unit in units:
        target = check_target(panel, _target_for(body.kind, unit, body.limits_from))
        identity = identity_of(panel.kind, target)
        if target in existing or (identity[1] is not None and identity in taken):
            skipped.append({"target": target, "reason": "این مقصد قبلاً ثبت شده است."})
            continue
        ids = unit if isinstance(unit, list) else [unit]
        title = " + ".join(str(names.get(i, i)) for i in ids)
        destination = Destination(
            name=f"{panel.name} · {label} {title}"[:100],
            panel_id=panel.id,
            capacity=body.capacity,
            allow_test=body.allow_test,
            target=target,
            target_type=identity[0],
            remote_target_id=identity[1],
        )
        if body.kind == "group" and ids[0] in names:  # the listing just read is the first dated reading of this group
            destination.remote_name, destination.remote_state = str(names[ids[0]])[:120], "present"
            if isinstance(users := group_users.get(ids[0]), int):
                destination.remote_usage, destination.remote_usage_at = users, read_at
        session.add(destination)
        await session.flush()
        existing.append(target)
        taken.add(identity)
        created.append({"id": destination.id, "name": destination.name, "target": target})
        audit.record(
            session,
            "destination.created",
            actor_id=admin.id,
            actor_type="admin",
            entity_type="destination",
            entity_id=destination.id,
            data={"via": "from_targets", "target": target},
        )
    await session.commit()
    return {"created": created, "skipped": skipped}
