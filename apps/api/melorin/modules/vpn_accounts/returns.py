"""Core-owned customer account-return policy and refund arithmetic.

This module decides eligibility only. The cross-domain saga (panel disable, partial ledger refund, reward reversal and
panel deletion) lives in ``modules.orders.service.account_return`` so no channel can bypass the shared workflow.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import func, select

from melorin.core import settings_store
from melorin.core.db import utcnow
from melorin.core.errors import AppError
from melorin.core.scope import StoreScope
from melorin.domain.order_state import OrderStatus, VpnStatus
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import AccountReturn, VpnAccount
from melorin.modules.vpn_accounts import inquiry

RETURN_MAX_DAYS = 3
RETURN_MAX_USAGE_PERCENT = 5
RETURN_FREE_MB = 200
RETURN_AUTO_LIMIT = 2
RETURN_WINDOW_DAYS = 30
RULES_TEXT = (
    "مرجوعی فقط برای اکانت حجمیِ خریداری‌شده با پول، حداکثر تا ۳ روز پس از خرید و با مصرف حداکثر ۵٪ حجم پلن ممکن است. "
    "۲۰۰ مگابایت مصرف اولیه رایگان است و مبلغ باقی‌مانده طبق مصرف نهایی از مبلغ برگشتی کسر می‌شود. "
    "دو مرجوعی در هر ۳۰ روز به‌صورت خودکار انجام می‌شود؛ درخواست‌های بیشتر برای بررسی مدیر ثبت می‌شوند. مبلغ به کیف پول همین فروشگاه برمی‌گردد."
)
_DEAD_ORDER = (OrderStatus.CANCELLED, OrderStatus.REFUNDED, OrderStatus.PAYMENT_FAILED)
_ACTIVE_RETURN_STATES = {
    "requested",
    "disabling",
    "pending_admin",
    "refunding",
    "restoring",
    "restore_failed",
    "refunded",
    "rejected",
}
_COUNTED_RETURN_STATES = {"requested", "disabling", "pending_admin", "refunding", "restoring", "restore_failed", "refunded"}


@dataclasses.dataclass(frozen=True)
class ReturnPolicy:
    max_days: int = RETURN_MAX_DAYS
    max_usage_percent: int = RETURN_MAX_USAGE_PERCENT
    free_mb: int = RETURN_FREE_MB
    auto_limit: int = RETURN_AUTO_LIMIT
    window_days: int = RETURN_WINDOW_DAYS

    @property
    def free_bytes(self) -> int:
        return self.free_mb * 1024 * 1024

    def snapshot(self) -> dict[str, int]:
        return {
            "max_days": self.max_days,
            "max_usage_percent": self.max_usage_percent,
            "free_mb": self.free_mb,
            "free_bytes": self.free_bytes,
            "auto_limit": self.auto_limit,
            "window_days": self.window_days,
        }


@dataclasses.dataclass(frozen=True)
class Eligibility:
    ok: bool
    code: str | None = None
    message: str | None = None

    def raise_if_not_ok(self) -> None:
        if not self.ok:
            raise AppError(self.code or "ACCOUNT_NOT_RETURNABLE", self.message or "این اکانت قابل مرجوع نیست.", 409)


def _no(code: str, message: str) -> Eligibility:
    return Eligibility(False, code, message)


def _setting_int(value, default: int, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return default
    return value


async def configured_policy(session) -> ReturnPolicy:
    """Return the validated global return policy; the database values are admin-controlled SystemSettings."""
    values = {
        key: await settings_store.get(session, f"returns.{key}")
        for key in ("max_days", "max_usage_percent", "free_mb", "auto_limit", "window_days")
    }
    return ReturnPolicy(
        max_days=_setting_int(values["max_days"], RETURN_MAX_DAYS, 1, 3650),
        max_usage_percent=_setting_int(values["max_usage_percent"], RETURN_MAX_USAGE_PERCENT, 1, 100),
        free_mb=_setting_int(values["free_mb"], RETURN_FREE_MB, 0, 100_000),
        auto_limit=_setting_int(values["auto_limit"], RETURN_AUTO_LIMIT, 0, 100),
        window_days=_setting_int(values["window_days"], RETURN_WINDOW_DAYS, 1, 3650),
    )


def evaluate(
    account: VpnAccount,
    order: Order | None,
    *,
    renewed: bool,
    now: dt.datetime | None = None,
    used_bytes: int | None = None,
    policy: ReturnPolicy = ReturnPolicy(),
) -> Eligibility:
    """Pure eligibility rule. ``used_bytes=None`` is list-only/advisory; money decisions always pass a fresh panel reading."""
    now = now or utcnow()
    if account.is_test:
        return _no("ACCOUNT_NOT_RETURNABLE", "اکانت تست قابل مرجوعی نیست.")
    if account.status in (VpnStatus.REVOKED, VpnStatus.ARCHIVED) or account.archived_at is not None:
        return _no("ACCOUNT_NOT_RETURNABLE", "این اکانت قابل مرجوعی نیست.")
    if account.status not in (VpnStatus.ACTIVE, VpnStatus.SUSPENDED, VpnStatus.EXPIRED, VpnStatus.LIMITED):
        return _no("ACCOUNT_NOT_RETURNABLE", "وضعیت فعلی اکانت برای مرجوعی مناسب نیست.")
    if (
        order is None
        or order.kind != "purchase"
        or order.status != OrderStatus.COMPLETED
        or order.payment_method == "free"
        or int(order.total or 0) <= 0
    ):
        return _no("ACCOUNT_NOT_RETURNABLE", "فقط اکانت خریداری‌شده با پرداخت موفق قابل مرجوعی است.")
    limit = int(account.sold_traffic_bytes or 0)
    if limit <= 0:
        return _no("RETURN_UNLIMITED", "اکانت نامحدود قابل مرجوعی نیست.")
    if renewed:
        return _no("RETURN_RENEWED", "اکانتی که تمدیدِ مستردنشده دارد قابل مرجوعی نیست.")
    bought = order.paid_at or order.created_at or account.created_at
    if bought is not None:
        if bought.tzinfo is None:
            bought = bought.replace(tzinfo=dt.UTC)
        if now - bought > dt.timedelta(days=policy.max_days):
            return _no("RETURN_TOO_OLD", f"مهلت مرجوعی ({policy.max_days} روز از زمان خرید) تمام شده است.")
    if used_bytes is not None and int(used_bytes) * 100 > limit * policy.max_usage_percent:
        return _no("RETURN_TOO_MUCH_USED", f"مصرف اکانت بیش از {policy.max_usage_percent} درصد حجم پلن است.")
    return Eligibility(True)


def calculate_refund(*, paid_amount: int, used_bytes: int, limit_bytes: int, free_bytes: int) -> tuple[int, int]:
    """Return (deducted, refunded) using half-up rounding in the store's currency unit."""
    paid_amount, used_bytes, limit_bytes, free_bytes = map(int, (paid_amount, used_bytes, limit_bytes, free_bytes))
    if paid_amount < 0 or used_bytes < 0 or limit_bytes <= 0 or free_bytes < 0:
        raise AppError("BAD_RETURN_AMOUNT", "اطلاعات محاسبه مرجوعی معتبر نیست.", 409)
    billable = max(0, used_bytes - free_bytes)
    deduction = int((Decimal(paid_amount) * Decimal(billable) / Decimal(limit_bytes)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    deduction = min(paid_amount, max(0, deduction))
    return deduction, paid_amount - deduction


async def recent_return_count(session, user_id: uuid.UUID, store_id: uuid.UUID, *, now: dt.datetime, policy: ReturnPolicy) -> int:
    since = now - dt.timedelta(days=policy.window_days)
    return int(
        await session.scalar(
            select(func.count(AccountReturn.id)).where(
                AccountReturn.user_id == user_id,
                AccountReturn.store_id == store_id,
                AccountReturn.requested_at >= since,
                AccountReturn.status.in_(_COUNTED_RETURN_STATES),
            )
        )
        or 0
    )


async def eligibility_for(
    session, scope: StoreScope, accounts: list[VpnAccount], *, used: dict[uuid.UUID, int | None] | None = None
) -> dict[uuid.UUID, Eligibility]:
    """Batch eligibility for account cards. Quota affects auto-vs-admin routing, not customer eligibility."""
    if not accounts:
        return {}
    policy = await configured_policy(session)
    now = utcnow()
    ids = [a.id for a in accounts]
    order_ids = [a.order_id for a in accounts]
    orders = {o.id: o for o in await session.scalars(select(Order).where(Order.id.in_(order_ids)))}
    renewed = set(
        await session.scalars(
            select(Order.vpn_account_id).where(Order.vpn_account_id.in_(ids), Order.kind == "renewal", Order.status.not_in(_DEAD_ORDER))
        )
    )
    existing = {
        r.vpn_account_id: r.status for r in await session.scalars(select(AccountReturn).where(AccountReturn.vpn_account_id.in_(ids)))
    }
    used_by = used or {}
    result = {}
    for account in accounts:
        eligibility = evaluate(
            account,
            orders.get(account.order_id),
            renewed=account.id in renewed,
            now=now,
            used_bytes=used_by.get(account.id),
            policy=policy,
        )
        prior_status = existing.get(account.id)
        if eligibility.ok and prior_status in _ACTIVE_RETURN_STATES:
            eligibility = _no("RETURN_ALREADY_REQUESTED", "برای این اکانت قبلاً درخواست مرجوعی ثبت شده است.")
        result[account.id] = eligibility
    return result


def account_view(account: VpnAccount, elig: Eligibility | None, *, grace_days: int = 30):
    """``VpnAccountOut`` with the return fields filled from Core eligibility."""
    out = inquiry.account_out(account, grace_days=grace_days)
    if elig is not None:
        out.can_return, out.return_note = elig.ok, None if elig.ok else elig.message
    return out
