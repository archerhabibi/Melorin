"""Behaviour smoke of MASTER_SKILL sections 6, 7, 8 and 10 against the INSTALLED database, leaving no rows behind.

Everything runs inside ONE outer transaction that is always rolled back: the services' own ``commit()`` only releases a
savepoint. The only panel calls are the reads made by the return preview. Outbox rows are rolled back, so nothing is sent.

Run on the server:  docker exec -i melorin-api-1 python - < scripts/live_smoke_rollback.py
Exit code 0 = every check passed and the money/settings tables are unchanged afterwards. A real customer paying while it runs
makes only the last (unchanged-tables) check fail; run it again. Ids and rows of the installation are used, never printed in full.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import sys
import types
import uuid

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import melorin.models  # noqa: F401  (registers every table)
from melorin.core import db, settings_store
from melorin.core.errors import AppError
from melorin.core.scope import StoreScope
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.identity import User
from melorin.kernel.models.payments import Payment
from melorin.kernel.models.stores import Store, StoreMembership
from melorin.kernel.models.system import SystemSetting
from melorin.kernel.models.vpn import AccountReturn, VpnAccount
from melorin.kernel.models.wallet import LedgerEntry, LedgerTransaction, Wallet
from melorin.modules.orders.service import account_return
from melorin.modules.payments import router as payment_routes
from melorin.modules.payments import service as payments
from melorin.modules.payments.schemas import PurchaseIntentIn
from melorin.modules.vpn_accounts import renewal, returns
from melorin.modules.wallet.manual_adjustment import adjust_customer_wallet
from melorin.modules.wallet import service as wallet

FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" else ""))
    if not ok:
        FAILED.append(name)


async def code_of(coro) -> str:
    try:
        await coro
    except AppError as exc:
        return exc.code
    return "NO_ERROR"


async def stored(s: AsyncSession, key_like: str) -> bool:
    return await s.scalar(select(SystemSetting.id).where(SystemSetting.key.like(key_like)).limit(1)) is not None


async def snapshot() -> tuple:
    async with db.session_factory()() as s:
        counts = [
            await s.scalar(select(func.count()).select_from(m))
            for m in (LedgerTransaction, LedgerEntry, Payment, SystemSetting, AccountReturn)
        ]
        balances = await s.scalar(select(func.coalesce(func.sum(Wallet.balance), 0)))
    return (*counts, int(balances))


async def wallet_section(s: AsyncSession, store: Store, user_id: uuid.UUID) -> None:
    async def adjust(amount: int, key: str, reason: str = "live smoke"):
        return await adjust_customer_wallet(
            s, store, user_id, amount=amount, reason=reason, reference=None,
            idempotency_key=key, actor_id=user_id, actor_type="admin",
        )  # fmt: skip

    start = (await wallet.get_wallet(s, user_id, store.id, currency=store.currency)).balance
    run = uuid.uuid4().hex
    up = await adjust(1000, f"{run}-credit")
    check("6 credit adds the amount", up["balance"] == start + 1000, up["balance"] - start)
    down = await adjust(-400, f"{run}-debit")
    check("6 debit removes the amount", down["balance"] == start + 600, down["balance"] - start)
    again = await adjust(1000, f"{run}-credit")
    check("6 same key is applied once", again["balance"] == start + 600, again["balance"] - start)
    check("6 reused key with another amount is refused", await code_of(adjust(999, f"{run}-credit")) == "IDEMPOTENCY_KEY_REUSE")
    check("6 overdraft is refused", await code_of(adjust(-(start + 601), f"{run}-over")) == "INSUFFICIENT_FUNDS")
    check("6 missing reason is refused", await code_of(adjust(5, f"{run}-reason", reason=" ")) == "BAD_REASON")


async def renewal_section(s: AsyncSession) -> None:
    now = dt.datetime.now(dt.UTC)

    def may_renew(days_ago: float, grace: int) -> bool:
        account = types.SimpleNamespace(
            is_test=False, status="expired", archived_at=None, panel_id=1, destination_id=1,
            sold_expires_at=now - dt.timedelta(days=days_ago),
        )  # fmt: skip
        return renewal.eligibility(account, now=now, grace_days=grace).ok

    configured = await renewal.configured_grace_days(s)
    if await stored(s, "renewal.grace_days"):
        print(f"INFO  7 the admin has set the grace window to {configured} days")
    else:
        check("7 configured grace is 30 by default", configured == 30, configured)
    check("7 one day and exactly 30 days after expiry renew", may_renew(1, 30) and may_renew(30, 30))
    check("7 30 days + 1 minute does not renew", not may_renew(30 + 1 / 1440, 30))
    check("7 zero grace: still valid renews, expired does not", may_renew(-1, 0) and not may_renew(0.001, 0))
    for value in (0, 45):
        await settings_store.set_value(s, "renewal.grace_days", value)
        await s.flush()
        got = await renewal.configured_grace_days(s)
        check(f"7 admin value {value} is read by Core", got == value, got)


async def checkout_section(s: AsyncSession, store: Store, user: User) -> None:
    product = await s.scalar(select(Product).limit(1))
    intent = PurchaseIntentIn(product_id=product.id, account_name="smoke", coupon_code="SMOKE").model_dump(mode="json")
    key = f"live-smoke-{uuid.uuid4().hex}"
    args = dict(user=user, store=store, amount=100_000, provider="manual_card", idempotency_key=key)
    payment, _ = await payments.create_intent(s, **args, purchase_intent=intent)
    ctx = types.SimpleNamespace(store=store, user=user)
    read = lambda: payment_routes.get_purchase_intent(payment.id, ctx, s)  # noqa: E731
    check("8 intent is hidden before approval", await code_of(read()) == "TOPUP_NOT_CONFIRMED")
    changed = {**intent, "account_name": "other"}
    conflict = await code_of(payments.create_intent(s, **args, purchase_intent=changed))
    check("8 same key with another selection is refused", conflict != "NO_ERROR", conflict)
    await payments.mark_succeeded(s, payment.id)
    got = await read()
    check("8 approval restores the exact selection", got["purchase_intent"] == intent)
    stranger = types.SimpleNamespace(store=store, user=types.SimpleNamespace(id=uuid.uuid4()))
    other = await code_of(payment_routes.get_purchase_intent(payment.id, stranger, s))
    check("8 another customer cannot read it", other != "NO_ERROR", other)
    row = await s.get(Payment, payment.id)
    row.meta = {**row.meta, "purchase_intent_expires_at": (dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)).isoformat()}
    await s.flush()
    check("8 expired intent is refused", await code_of(read()) == "PURCHASE_INTENT_EXPIRED")


async def return_section(s: AsyncSession, store: Store) -> None:
    gib, mib = 1024**3, 1024**2
    got = returns.calculate_refund(paid_amount=750_000, used_bytes=2 * gib, limit_bytes=50 * gib, free_bytes=200 * mib)
    check("10 owner's example: 750000, 50 GB, 2 GB used", got == (27_070, 722_930), got)
    free = returns.calculate_refund(paid_amount=750_000, used_bytes=200 * mib, limit_bytes=50 * gib, free_bytes=200 * mib)
    check("10 exactly 200 MB is free", free == (0, 750_000), free)
    policy = await returns.configured_policy(s)
    values = (policy.max_days, policy.max_usage_percent, policy.free_mb, policy.auto_limit, policy.window_days)
    if await stored(s, "returns.%"):
        print(f"INFO  10 the admin has changed the return policy: {values}")
    else:
        check("10 default policy is 3 days, 5%, 200 MB, 2 per 30 days", values == (3, 5, 200, 2, 30), values)
    accounts = list(await s.scalars(select(VpnAccount).where(VpnAccount.store_id == store.id, VpnAccount.archived_at.is_(None))))
    for account in accounts:
        scope = types.SimpleNamespace(store=store, user=types.SimpleNamespace(id=account.user_id))
        try:
            detail = await account_return.preview_return(s, StoreScope.of(scope), account.id)
        except AppError as exc:
            detail = exc.code
        print(f"INFO  10 preview on real account ...{str(account.id)[-6:]}: {detail}")


async def http_section(user_id: uuid.UUID) -> None:
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=10) as client:
        for method, path in (
            ("GET", f"/api/v1/admin/users/{user_id}/wallet"),
            ("POST", f"/api/v1/admin/users/{user_id}/wallet"),
            ("GET", "/api/v1/admin/account-returns"),
            ("PUT", "/api/v1/admin/settings/returns-policy"),
        ):
            status = (await client.request(method, path, json={})).status_code
            check(f"live API refuses anonymous {method} {path.replace(str(user_id), '{id}')}", status in (401, 403), status)


async def main() -> int:
    db.configure()
    before = await snapshot()
    async with db.engine().connect() as connection:
        outer = await connection.begin()
        try:
            async with AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as s:
                store = await s.scalar(select(Store).where(Store.kind == "main"))
                user_id = await s.scalar(
                    select(StoreMembership.user_id)
                    .where(StoreMembership.store_id == store.id, StoreMembership.role == "customer", StoreMembership.status == "active")
                    .limit(1)
                )
                user = await s.get(User, user_id)
                for section in (
                    wallet_section(s, store, user_id),
                    renewal_section(s),
                    checkout_section(s, store, user),
                    return_section(s, store),
                ):
                    await section
        finally:
            await outer.rollback()
    await http_section(user_id)
    after = await snapshot()
    check("rollback: ledger, payments, settings, returns and balances unchanged", before == after, f"{before} -> {after}")
    await db.engine().dispose()
    print(f"\n{len(FAILED)} failed")
    return 1 if FAILED else 0


sys.exit(asyncio.run(main()))
