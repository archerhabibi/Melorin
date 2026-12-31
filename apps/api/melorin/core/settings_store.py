"""Runtime business settings stored in DB (admin-editable), with safe defaults."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.kernel.models.system import SystemSetting

BOT_MANAGEMENT = "reseller.bot_management_enabled"
# said under a reseller's notice that would otherwise carry a management button, while the switch above is off
WEB_PANEL_HINT = "برای رسیدگی، به «پنل نماینده» در وب‌سایت فروشگاه اصلی بروید."

DEFAULTS: dict[str, object] = {
    "referral.signup_reward": 0,
    "referral.commission_bp": 500,  # 5% in basis points
    "test.enabled": True,
    "test.product_code": "TEST",
    "test.max_per_user": 1,
    "test.cooldown_hours": 720,
    "provisioning.max_attempts": 4,  # 1 initial + 3 retries
    "provisioning.backoff_seconds": [5, 7, 10],  # seconds before retry 2, 3, 4
    "debt.near_ratio": 0.8,
    # «🏪 مدیریت فروشگاه» in reseller bots: one platform-wide switch, off until the main administrator turns it on
    BOT_MANAGEMENT: False,
    "vpn.near_expiry_hours": 48,
    "renewal.grace_days": 30,
    "returns.max_days": 3,
    "returns.max_usage_percent": 5,
    "returns.free_mb": 200,
    "returns.auto_limit": 2,
    "returns.window_days": 30,
    "terms.version": "1.0",
    "vpn.live_view": True,  # mediator rework: numbers come from the panel (there is no stored copy to fall back on; off = no numbers)
    "privacy.verification_code_retention_days": 7,
    "privacy.outbox_retention_days": 30,  # processed outbox events (T51)
    "privacy.webhook_delivery_retention_days": 30,  # delivered / finally failed webhook deliveries (T51)
}


async def get(session: AsyncSession, key: str):
    v = await session.scalar(select(SystemSetting.value).where(SystemSetting.key == key))
    return DEFAULTS.get(key) if v is None else v


async def bot_management_on(session: AsyncSession) -> bool:
    return await get(session, BOT_MANAGEMENT) is True


async def set_value(session: AsyncSession, key: str, value) -> None:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if row:
        row.value = value
    else:
        session.add(SystemSetting(key=key, value=value))


async def all_settings(session: AsyncSession) -> dict:
    rows = (await session.scalars(select(SystemSetting).where(~SystemSetting.key.startswith("integration.")))).all()
    out = dict(DEFAULTS)
    out.update({r.key: r.value for r in rows})
    return out
