"""Admin API - settings routes (split from the former 1,900-line router; paths unchanged)."""

import logging
from fastapi import APIRouter, Query
from sqlalchemy import func, select
from melorin.core import audit, backup_policy, settings_store
from melorin.core.deps import BOT_MANAGEMENT_SETTING, AdminUser, Session
from melorin.core.errors import AppError
from melorin.core.limits import MAX_OFFSET
from melorin.domain.renewal_policy import is_valid_grace_days
from melorin.kernel.models.system import AuditEvent, FeatureFlag
from melorin.modules.admin.schemas import (
    FeatureUpdate,
    SettingUpdate,
    ReturnPolicyUpdate,
)

from melorin.modules.payments import store_config

router = APIRouter(prefix="/admin", tags=["admin"])
log = logging.getLogger("melorin.admin")


@router.get("/feature-flags")
async def list_flags(_: AdminUser, session: Session):
    return [
        {"id": f.id, "key": f.key, "scope_type": f.scope_type, "scope_id": f.scope_id, "enabled": f.enabled, "note": f.note}
        for f in (await session.scalars(select(FeatureFlag))).all()
    ]


@router.put("/feature-flags/{key}")
async def update_flag(key: str, body: FeatureUpdate, admin: AdminUser, session: Session):
    f = await session.scalar(
        select(FeatureFlag).where(FeatureFlag.key == key, FeatureFlag.scope_type == body.scope_type, FeatureFlag.scope_id == body.scope_id)
    )
    if not f:
        f = FeatureFlag(key=key, scope_type=body.scope_type, scope_id=body.scope_id)
        session.add(f)
    f.enabled, f.note = body.enabled, body.note
    audit.record(
        session,
        "feature_flag.updated",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="feature_flag",
        entity_id=f.id,
        data=body.model_dump(),
    )
    await session.commit()
    return {"ok": True}


@router.get("/settings")
async def settings(_: AdminUser, session: Session):
    rows = await settings_store.all_settings(session)
    return {k: v for k, v in rows.items() if not store_config.is_legacy_key(k) and k != backup_policy.SETTING_KEY}


@router.put("/settings/returns-policy")
async def update_return_policy(body: ReturnPolicyUpdate, admin: AdminUser, session: Session):
    """Atomically update the five shared customer-return rules used by Core, website and Telegram."""
    values = {f"returns.{key}": value for key, value in body.model_dump().items()}
    for key, value in values.items():
        await settings_store.set_value(session, key, value)
    audit.record(
        session,
        "account_return.policy_updated",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="system_setting",
        entity_id="returns.policy",
        data=body.model_dump(),
    )
    await session.commit()
    return {"ok": True, "policy": body.model_dump()}


@router.put("/settings/{key:path}")
async def update_setting(key: str, body: SettingUpdate, admin: AdminUser, session: Session):
    if key.startswith("integration."):
        raise AppError("SETTING_RESERVED", "این تنظیم فقط از بخش یکپارچه‌سازی‌ها قابل تغییر است.", 400)
    if key == "renewal.grace_days" and not is_valid_grace_days(body.value):
        raise AppError("BAD_RENEWAL_GRACE", "مهلت تمدید باید عدد صحیحی بین ۰ تا ۳۶۵۰ روز باشد.", 400)
    if key == BOT_MANAGEMENT_SETTING and not isinstance(body.value, bool):
        raise AppError("BAD_BOT_MANAGEMENT_SETTING", "این تنظیم فقط روشن یا خاموش است.", 400)
    return_bounds = {
        "returns.max_days": (1, 3650),
        "returns.max_usage_percent": (1, 100),
        "returns.free_mb": (0, 100_000),
        "returns.auto_limit": (0, 100),
        "returns.window_days": (1, 3650),
    }
    if key in return_bounds:
        low, high = return_bounds[key]
        if isinstance(body.value, bool) or not isinstance(body.value, int) or not low <= body.value <= high:
            raise AppError("BAD_RETURN_SETTING", f"مقدار {key} باید عدد صحیح بین {low} تا {high} باشد.", 400)
    if key == backup_policy.SETTING_KEY:
        raise AppError("SETTING_RESERVED", "زمان‌بندی پشتیبان‌گیری از بخش پشتیبان‌گیری تنظیم می‌شود.", 400)
    if store_config.is_legacy_key(key):
        raise AppError("SETTING_RESERVED", "مقصد پرداخت فروشگاه اصلی از بخش پرداخت‌ها (مقصد پرداخت) تنظیم می‌شود.", 400)
    await settings_store.set_value(session, key, body.value)
    audit.record(
        session,
        "system_setting.updated",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="system_setting",
        entity_id=key,
        data={"value": body.value},
    )
    await session.commit()
    return {"ok": True}


@router.get("/audit")
async def audit_log(
    _: AdminUser,
    session: Session,
    action: str | None = Query(None, max_length=80),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
):
    """One page of the audit log, newest first: ``{total, items}``.

    ``total`` counts every event that matches ``action`` (not just this page) so the screen can say how much history is
    still unloaded. ``id`` breaks ties between events with the same timestamp, which keeps pages from overlapping.
    """
    matching = select(AuditEvent)
    if action:
        matching = matching.where(AuditEvent.action == action)
    total = await session.scalar(select(func.count()).select_from(matching.subquery()))
    rows = (await session.scalars(matching.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit).offset(offset))).all()
    return {
        "total": int(total or 0),
        "items": [
            {
                "id": x.id,
                "actor_id": x.actor_id,
                "action": x.action,
                "entity_type": x.entity_type,
                "entity_id": x.entity_id,
                "store_id": x.store_id,
                "data": x.data,
                "ip": x.ip,
                "created_at": x.created_at,
            }
            for x in rows
        ],
    }
