"""Admin API - panels routes (split from the former 1,900-line router; paths unchanged)."""

import logging
import uuid
from fastapi import APIRouter
from sqlalchemy import delete, func, select
from melorin.core import audit
from melorin.core.config import get_settings
from melorin.core.crypto import encrypt
from melorin.core.deps import AdminUser, Session
from melorin.core.errors import AppError, NotFound
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import (
    Panel,
    PanelNode,
    PanelOrphan,
    Destination,
    DestinationReservation,
    VpnAccount,
)
from melorin.kernel.models.bundles import Bundle, BundleDestination
from melorin.modules.admin.schemas import (
    CreatePanel,
    CreateDestination,
    PanelOut,
    PanelState,
    DestinationOut,
    UpdateDestination,
)
from melorin.modules.admin.targets import (
    check_target,
    ensure_identity_free,
    require_single_target,
    target_warnings,
)
from melorin.modules.catalog import allocation
from melorin.modules.panel_integrations import capabilities
from melorin.modules.panel_integrations.capacity import (
    active_counts,
    capacity_source_of,
    capacity_view,
    held_counts,
    on_panel_counts,
    reports_usage,
    unseen_counts,
)
from melorin.modules.panel_integrations.targets import capacity_label, effective_destination
from melorin.modules.admin._common import (
    _commit_or_conflict,
    _count,
)

router = APIRouter(prefix="/admin", tags=["admin"])
log = logging.getLogger("melorin.admin")


# ----- Panels / destinations -----
def _panel_out(p: Panel) -> PanelOut:
    out = PanelOut.model_validate(p, from_attributes=True)
    out.has_credentials = bool(p.credentials_enc)
    out.capabilities = {**capabilities.capabilities_out(p), "access": capabilities.access_review(p)}
    return out


async def _probe_capabilities(session, p: Panel) -> None:
    """Best effort: read the panel role/permissions and store what this connection can do. Never blocks panel create/edit."""
    try:
        await capabilities.refresh(p)
        await session.commit()
        await session.refresh(p)
    except Exception:
        await session.rollback()
        log.warning("panel capability probe failed panel=%s", p.id, exc_info=True)


@router.post("/panels", response_model=PanelOut, status_code=201)
async def create_panel(body: CreatePanel, admin: AdminUser, session: Session):
    from urllib.parse import urlparse

    parsed = urlparse(body.base_url)
    if get_settings().env in {"staging", "production"} and parsed.scheme != "https":
        raise AppError("PANEL_HTTPS_REQUIRED", "آدرس پنل در محیط عملیاتی باید HTTPS باشد.", 400)
    if get_settings().env in {"staging", "production"} and body.config.get("verify_tls") is False:
        raise AppError("PANEL_TLS_VERIFY_REQUIRED", "TLS verification در محیط عملیاتی قابل خاموش‌کردن نیست.", 400)
    if body.kind == "pasarguard" and not body.credentials:
        raise AppError("PANEL_CREDENTIALS_REQUIRED", "اعتبارنامه پنل پاسارگارد لازم است.", 400)
    if body.kind == "upstream_bot" and not body.credentials:
        raise AppError("PANEL_CREDENTIALS_REQUIRED", "اعتبارنامه ربات واسط (api_id، api_hash و session) لازم است.", 400)
    p = Panel(
        name=body.name,
        kind=body.kind,
        base_url=body.base_url,
        credentials_enc=encrypt(__import__("json").dumps(body.credentials)),
        config=body.config,
    )
    session.add(p)
    await session.flush()
    audit.record(
        session,
        "panel.created",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="panel",
        entity_id=p.id,
        data={"kind": p.kind, "url": p.base_url},
    )
    await session.commit()
    await session.refresh(p)
    await _probe_capabilities(session, p)
    if (
        p.kind == "pasarguard"
    ):  # a new panel: every store (Main + resellers) gets its Operator admin right away; the worker retries on failure
        from melorin.modules.panelops import panel_admins

        try:
            await panel_admins.sync_all(session, limit=200, panel=p)
        except Exception:
            log.warning("panel admin sync after panel create failed panel=%s", p.id, exc_info=True)
    return _panel_out(p)


@router.get("/panels", response_model=list[PanelOut])
async def panels(_: AdminUser, session: Session):
    rows = (await session.scalars(select(Panel).order_by(Panel.created_at))).all()
    return [_panel_out(p) for p in rows]


@router.patch("/panels/{panel_id}")
async def update_panel(panel_id: uuid.UUID, body: CreatePanel, admin: AdminUser, session: Session):
    p = await session.get(Panel, panel_id)
    if not p:
        raise NotFound("پنل")
    from urllib.parse import urlparse

    parsed = urlparse(body.base_url)
    if get_settings().env in {"staging", "production"} and (parsed.scheme != "https" or body.config.get("verify_tls") is False):
        raise AppError("PANEL_TLS_VERIFY_REQUIRED", "پنل production باید HTTPS و TLS verification فعال داشته باشد.", 400)
    changed = [
        k
        for k, new in (("name", body.name), ("kind", body.kind), ("base_url", body.base_url), ("config", body.config))
        if getattr(p, k) != new
    ]
    p.name, p.base_url, p.kind, p.config = body.name, body.base_url, body.kind, body.config
    if body.credentials:
        p.credentials_enc = encrypt(__import__("json").dumps(body.credentials))
        changed.append("credentials")
    connection_changed = bool(set(changed) - {"name"})
    if connection_changed:
        # Connection details changed: the previous health result and capability snapshot no longer describe this panel.
        p.health_status, p.last_health_at, p.last_health_error = "unknown", None, None
        p.capabilities, p.capabilities_checked_at = None, None
    audit.record(
        session,
        "panel.updated",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="panel",
        entity_id=p.id,
        data={"kind": p.kind, "url": p.base_url, "changed": changed},
    )
    await session.commit()
    if connection_changed:
        await _probe_capabilities(session, p)
    return {"ok": True}


@router.post("/panels/{panel_id}/state")
async def set_panel_state(panel_id: uuid.UUID, body: PanelState, admin: AdminUser, session: Session):
    p = await session.get(Panel, panel_id)
    if not p:
        raise NotFound("پنل")
    if p.is_enabled != body.is_enabled:
        p.is_enabled = body.is_enabled
        audit.record(
            session,
            "panel.enabled" if body.is_enabled else "panel.disabled",
            actor_id=admin.id,
            actor_type="admin",
            entity_type="panel",
            entity_id=p.id,
            data={"kind": p.kind, "url": p.base_url},
        )
        await session.commit()
    return {"ok": True, "is_enabled": p.is_enabled}


def _destination_out(
    s: Destination,
    panel: Panel,
    active: int = 0,
    total: int = 0,
    warnings: list[str] | None = None,
    load: tuple[int, int, int, int] = (0, 0, 0, 0),  # (live accounts, held places, sales the panel count misses, accounts on panel)
) -> DestinationOut:
    return DestinationOut(
        id=s.id,
        name=s.name,
        panel_id=s.panel_id,
        panel_name=panel.name,
        location=s.location,
        capacity=s.capacity,
        allow_test=bool(s.allow_test),
        is_enabled=bool(s.is_enabled),
        active_accounts=active,
        total_accounts=total,
        target=s.target or None,
        target_type=s.target_type or "legacy",
        remote_target_id=s.remote_target_id,
        effective_target=effective_destination(panel.kind, panel.config, s.target),
        capacity_label=capacity_label(panel.kind, s.target),
        last_assigned_at=s.last_assigned_at,
        warnings=warnings or [],
        sellable=bool(s.sellable) if s.sellable is not None else True,
        sellable_reason=s.sellable_reason,
        destination_health=s.destination_health,
        capacity_info=capacity_view(s, *load),
        capacity_source=capacity_source_of(s),
        sale_blocker=allocation.sale_blocker(s, panel, accounts=load[0], held=load[1], unseen=load[2]),
        capacity_checked_at=s.capacity_checked_at,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


async def _destination_counts(session, destination_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int]]:
    """destination_id -> (accounts that count as load, all accounts) in one grouped query.

    "Load" is exactly what the allocation counts (ACTIVE + PROVISIONING), so the fill bar never disagrees with routing."""
    from melorin.domain.order_state import VpnStatus

    if not destination_ids:
        return {}
    rows = await session.execute(
        select(
            VpnAccount.destination_id, func.count(), func.count().filter(VpnAccount.status.in_([VpnStatus.ACTIVE, VpnStatus.PROVISIONING]))
        )
        .where(VpnAccount.destination_id.in_(destination_ids))
        .group_by(VpnAccount.destination_id)
    )
    return {sid: (int(active), int(total)) for sid, total, active in rows.all()}


async def _destination_loads(session, destination_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int, int, int]]:
    """destination_id -> (accounts that occupy a place, held places, sales the panel count misses) as routing counts them,
    plus every account of ours still on the panel."""
    accounts = await active_counts(session, destination_ids)
    held = await held_counts(session, destination_ids)
    unseen = await unseen_counts(session, destination_ids)
    on_panel = await on_panel_counts(session, destination_ids)
    return {did: (accounts.get(did, 0), held.get(did, 0), unseen.get(did, 0), on_panel.get(did, 0)) for did in destination_ids}


@router.get("/destinations", response_model=list[DestinationOut])
async def destinations(_: AdminUser, session: Session):
    rows = (
        await session.execute(select(Destination, Panel).join(Panel, Panel.id == Destination.panel_id).order_by(Destination.created_at))
    ).all()
    counts = await _destination_counts(session, [s.id for s, _ in rows])
    loads = await _destination_loads(session, [s.id for s, _ in rows])
    return [_destination_out(s, panel, *counts.get(s.id, (0, 0)), load=loads.get(s.id, (0, 0, 0, 0))) for s, panel in rows]


@router.post("/destinations", response_model=dict, status_code=201)
async def create_destination(body: CreateDestination, admin: AdminUser, session: Session):
    panel = await session.get(Panel, body.panel_id)
    if not panel:
        raise NotFound("پنل")
    target = check_target(panel, body.target)  # 422 with every problem; the panel itself is only asked for warnings
    require_single_target(panel, target)
    body = body.model_copy(update={"target": target})
    data = body.model_dump(exclude={"capacity_source"} if body.capacity_source is None else None)
    s = Destination(**data, **await ensure_identity_free(session, panel, target))
    if body.capacity_source == "panel" and not reports_usage(s):
        raise AppError("CAPACITY_SOURCE_UNAVAILABLE", "پنل فقط برای مقصدی که یک گروه است تعداد کاربر می‌دهد.", 422)
    session.add(s)
    await session.flush()
    audit.record(
        session,
        "destination.created",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="destination",
        entity_id=s.id,
        data={"target": target},
    )
    warnings = await target_warnings(session, panel, target, exclude=s.id)
    await session.commit()
    return {"id": s.id, "warnings": warnings}


async def _in_use(session, destination_id: uuid.UUID) -> bool:
    """An account lives on this destination, or a paid order is still waiting for its place here."""
    if await session.scalar(select(VpnAccount.id).where(VpnAccount.destination_id == destination_id).limit(1)):
        return True
    held = select(DestinationReservation.id).where(
        DestinationReservation.destination_id == destination_id, DestinationReservation.status == "held"
    )
    return await session.scalar(held.limit(1)) is not None


@router.patch("/destinations/{destination_id}", response_model=DestinationOut)
async def update_destination(destination_id: uuid.UUID, body: UpdateDestination, admin: AdminUser, session: Session):
    s = await session.get(Destination, destination_id)
    if not s:
        raise NotFound("مقصد")
    patch = body.model_dump(exclude_unset=True)
    for required in ("name", "panel_id", "capacity", "allow_test"):
        if required in patch and patch[required] is None:
            raise AppError("VALIDATION_ERROR", "این فیلد نمی‌تواند خالی باشد.", 422, {"field": required})
    if "location" in patch and patch["location"] is not None:
        patch["location"] = patch["location"].strip() or None
    if "name" in patch:
        patch["name"] = patch["name"].strip()
        if not patch["name"]:
            raise AppError("VALIDATION_ERROR", "نام مقصد نمی‌تواند خالی باشد.", 422, {"field": "name"})
    if "panel_id" in patch and patch["panel_id"] != s.panel_id:
        if not await session.get(Panel, patch["panel_id"]):
            raise NotFound("پنل")
        # Accounts keep the panel they were created on; moving the destination would orphan them.
        if await _in_use(session, s.id):
            raise AppError(
                "DESTINATION_HAS_ACCOUNTS", "این مقصد اکانت دارد و پنل آن قابل تغییر نیست. مقصد جدید بسازید و این را غیرفعال کنید.", 409
            )
    target_panel = await session.get(Panel, patch.get("panel_id") or s.panel_id)
    if target_panel is None:
        raise NotFound("پنل")
    if "target" in patch or "panel_id" in patch:
        # a new panel needs its target re-checked against that panel's kind even when the target itself was not sent
        patch["target"] = check_target(target_panel, patch["target"] if "target" in patch else s.target)
    changed = [k for k, v in patch.items() if getattr(s, k) != v]
    # Only a real move re-derives the identity, so renaming an old duplicate never trips over the row that owns the object.
    identity: dict = {}
    if "target" in changed or "panel_id" in changed:
        require_single_target(target_panel, patch["target"])
        identity = await ensure_identity_free(session, target_panel, patch["target"], exclude=s.id)
        # Another object under the same accounts or held places would silently re-map them: make a new destination instead.
        if (identity["target_type"], identity["remote_target_id"]) != (s.target_type, s.remote_target_id):
            if await _in_use(session, s.id):
                raise AppError(
                    "DESTINATION_HAS_ACCOUNTS",
                    "این مقصد اکانت یا سفارش در انتظار دارد و گروه/اینباند آن قابل تغییر نیست. مقصد جدید بسازید و این را غیرفعال کنید.",
                    409,
                )
    for k in changed:
        setattr(s, k, patch[k])
    if identity:  # another object: whatever the panel said about the old one no longer applies
        for k, v in {
            **identity,
            "remote_name": None,
            "remote_state": "unknown",
            "remote_usage": None,
            "remote_usage_at": None,
            "remote_active": None,
        }.items():
            setattr(s, k, v)
    if changed:
        audit.record(
            session,
            "destination.updated",
            actor_id=admin.id,
            actor_type="admin",
            entity_type="destination",
            entity_id=s.id,
            data={"changed": changed, **({"target": s.target} if "target" in changed else {})},
        )
    if patch.get("capacity_source") == "panel" and not reports_usage(s):
        raise AppError("CAPACITY_SOURCE_UNAVAILABLE", "پنل فقط برای مقصدی که یک گروه است تعداد کاربر می‌دهد.", 422)
    warnings = await target_warnings(session, target_panel, s.target, exclude=s.id) if "target" in changed else []
    await session.commit()
    await session.refresh(s)
    counts = (await _destination_counts(session, [s.id])).get(s.id, (0, 0))
    load = (await _destination_loads(session, [s.id])).get(s.id, (0, 0, 0, 0))
    return _destination_out(s, target_panel, *counts, warnings, load=load)


@router.post("/destinations/{destination_id}/state")
async def set_destination_state(destination_id: uuid.UUID, body: PanelState, admin: AdminUser, session: Session):
    s = await session.get(Destination, destination_id)
    if not s:
        raise NotFound("مقصد")
    if s.is_enabled != body.is_enabled:
        s.is_enabled = body.is_enabled
        audit.record(
            session,
            "destination.enabled" if body.is_enabled else "destination.disabled",
            actor_id=admin.id,
            actor_type="admin",
            entity_type="destination",
            entity_id=s.id,
        )
        await session.commit()
    return {"ok": True, "is_enabled": s.is_enabled}


async def _orders_of(session, destination_ids: list[uuid.UUID]) -> int:
    if not destination_ids:
        return 0
    return await _count(session, Order, Order.destination_id.in_(destination_ids) | Order.selected_destination_id.in_(destination_ids))


async def _leave_bundles(session, destination_ids: list[uuid.UUID]) -> int:
    """Remove destinations that are about to be deleted from their bundles; a manual bundle is never left without one."""
    if not destination_ids:
        return 0
    members = (await session.scalars(select(BundleDestination).where(BundleDestination.destination_id.in_(destination_ids)))).all()
    for bundle_id in {m.bundle_id for m in members}:
        bundle = await session.get(Bundle, bundle_id)
        others = await _count(
            session,
            BundleDestination,
            (BundleDestination.bundle_id == bundle_id) & (BundleDestination.destination_id.not_in(destination_ids)),
        )
        if bundle and bundle.selection_mode == "manual" and not others:
            raise AppError(
                "DESTINATION_LAST_IN_MANUAL_BUNDLE",
                f"این تنها مقصد بسته فروش دستی «{bundle.name}» است. ابتدا مقصد دیگری به آن بسته اضافه کنید یا بسته را حذف کنید.",
                409,
                {"bundle": bundle.name},
            )
    for m in members:
        await session.delete(m)
    return len({m.bundle_id for m in members})


@router.delete("/panels/{panel_id}")
async def delete_panel(panel_id: uuid.UUID, admin: AdminUser, session: Session):
    p = await session.get(Panel, panel_id)
    if not p:
        raise NotFound("پنل")
    destinations = (await session.scalars(select(Destination).where(Destination.panel_id == p.id))).all()
    destination_ids = [s.id for s in destinations]
    accounts = await _count(
        session,
        VpnAccount,
        (VpnAccount.panel_id == p.id) | (VpnAccount.destination_id.in_(destination_ids))
        if destination_ids
        else VpnAccount.panel_id == p.id,
    )
    orders = await _orders_of(session, destination_ids)
    if accounts or orders:
        raise AppError(
            "PANEL_HAS_HISTORY",
            f"روی این پنل {accounts} اکانت ساخته شده و {orders} سفارش به آن وصل است؛ حذفش اکانت‌ها را بی‌پنل می‌کند. به‌جای حذف، پنل را غیرفعال کنید.",
            409,
            {"accounts": accounts, "orders": orders},
        )
    left = await _leave_bundles(session, destination_ids)
    for s in destinations:
        await session.delete(s)
    await session.execute(delete(PanelNode).where(PanelNode.panel_id == p.id))
    await session.execute(delete(PanelOrphan).where(PanelOrphan.panel_id == p.id))
    audit.record(
        session,
        "panel.deleted",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="panel",
        entity_id=p.id,
        data={"kind": p.kind, "url": p.base_url, "name": p.name, "destinations_deleted": len(destinations), "bundles_left": left},
    )
    await session.delete(p)
    await _commit_or_conflict(session, "این پنل")
    return {"ok": True, "destinations_deleted": len(destinations), "bundles_left": left}


@router.delete("/destinations/{destination_id}")
async def delete_destination(destination_id: uuid.UUID, admin: AdminUser, session: Session):
    s = await session.get(Destination, destination_id)
    if not s:
        raise NotFound("مقصد")
    accounts = await _count(session, VpnAccount, VpnAccount.destination_id == s.id)
    if accounts:
        raise AppError(
            "DESTINATION_HAS_ACCOUNTS",
            f"روی این مقصد {accounts} اکانت ساخته شده؛ حذفش آن‌ها را بی‌مقصد می‌کند. به‌جای حذف، مقصد را غیرفعال کنید.",
            409,
            {"accounts": accounts},
        )
    if orders := await _orders_of(session, [s.id]):
        raise AppError(
            "DESTINATION_HAS_HISTORY",
            f"{orders} سفارش به این مقصد وصل است؛ به‌جای حذف، مقصد را غیرفعال کنید.",
            409,
            {"orders": orders},
        )
    await _leave_bundles(session, [s.id])
    audit.record(
        session,
        "destination.deleted",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="destination",
        entity_id=s.id,
        data={"name": s.name, "panel_id": str(s.panel_id)},
    )
    await session.delete(s)
    await _commit_or_conflict(session, "این مقصد")
    return {"ok": True}


@router.post("/panels/{panel_id}/health")
async def panel_health(panel_id: uuid.UUID, _: AdminUser, session: Session):
    """Explicit health check: panel answers AND its nodes (PG-01). ``healthy`` = the panel can serve customers (healthy or degraded)."""
    from melorin.modules.panel_integrations import health
    from melorin.modules.panelops.panel_probes import check_health_now

    p = await session.get(Panel, panel_id)
    if not p:
        raise NotFound("پنل")
    result = await check_health_now(session, p)
    await session.commit()
    usable = result.status in health.SELLABLE_STATES
    if usable:  # an explicit health check is also the moment to re-read what the credential may do
        await _probe_capabilities(session, p)
    return {"healthy": usable, "status": result.status, "error": result.error, "detail": result.detail}
