"""Real purchase -> account return on the INSTALLED system and its real panel (MASTER_SKILL section 10).

UNLIKE ``live_smoke_rollback.py`` THIS WRITES AND STAYS: it buys the cheapest product from the wallet of ``E2E_USER_ID``, waits for
the worker to create the account on the panel, returns that same NEW account and checks refund, ledger, order and panel. No other
account is touched. The customer and the admin channel receive the normal Telegram messages. Run only where the data is test data.

Run on the server:
    docker exec -i -e E2E_USER_ID=<users.id> -e E2E_CONFIRM=writes-real-data melorin-api-1 python - < scripts/live_e2e_return.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

from sqlalchemy import func, select

import melorin.models  # noqa: F401  (registers every table)
from melorin.core import db
from melorin.core.deps import main_store, resolve_store_context
from melorin.core.scope import StoreScope
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import AccountReturn, Panel, VpnAccount
from melorin.modules.orders import service as orders
from melorin.modules.orders.service import account_return
from melorin.modules.wallet import service as wallet

FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" else ""), flush=True)
    if not ok:
        FAILED.append(name)


def session():
    return db.session_factory()()


async def balance_of(user_id: uuid.UUID) -> int:
    async with session() as s:
        store = await main_store(s)
        return int((await wallet.get_wallet(s, user_id, store.id, currency=store.currency)).balance)


async def wait_for(model, row_id, done: set[str], seconds: int = 150) -> str:
    status = ""
    for _ in range(seconds // 2):
        async with session() as s:
            status = str((await s.get(model, row_id)).status)
        if status in done:
            break
        await asyncio.sleep(2)
    return status


async def on_panel(account_id: uuid.UUID):
    async with session() as s:
        account = await s.get(VpnAccount, account_id)
        panel = await s.get(Panel, account.panel_id)
        adapter = account_return.build_adapter(panel)
        account_return.seed_adapter(adapter, panel)
        try:
            return await adapter.get_account(account.username)
        finally:
            await account_return.close_adapter(adapter)


async def main() -> int:
    if os.environ.get("E2E_CONFIRM") != "writes-real-data":
        print("refused: set E2E_CONFIRM=writes-real-data")
        return 2
    user_id = uuid.UUID(os.environ["E2E_USER_ID"])
    before = await balance_of(user_id)
    async with session() as s:
        others_before = await s.scalar(select(func.count()).select_from(VpnAccount).where(VpnAccount.status == "active"))
        store = await main_store(s)
        product = await s.scalar(
            select(Product)
            .where(Product.is_active, ~Product.is_test, Product.archived_at.is_(None), Product.traffic_gb > 0)
            .order_by(Product.main_price)
            .limit(1)
        )
        price = int(product.main_price)
        if before < price:
            print(f"refused: balance {before} is below the price {price}")
            return 2
        ctx = await resolve_store_context(s, store.id, await s.get(User, user_id))
        order = await orders.create_order(s, ctx, product_id=product.id, idempotency_key=f"e2e-return-{uuid.uuid4().hex}", channel="web")
        order_id, total = order.id, int(order.total)
    status = await wait_for(Order, order_id, {"completed", "failed", "refunded", "needs_review"})
    check("purchase is provisioned by the worker", status == "completed", f"order ...{str(order_id)[-6:]} {status}")
    if status != "completed":
        return 1
    check("wallet paid the order total", await balance_of(user_id) == before - total, total)
    async with session() as s:
        account_id = await s.scalar(select(VpnAccount.id).where(VpnAccount.order_id == order_id))
    remote = await on_panel(account_id)
    check("new account exists on the panel", remote is not None and remote.status == "active", getattr(remote, "status", None))

    async def run_return() -> tuple[uuid.UUID, str]:
        async with session() as s:
            store = await main_store(s)
            ctx = await resolve_store_context(s, store.id, await s.get(User, user_id))
            row = await account_return.request_return(s, StoreScope.of(ctx), account_id, reason="other", confirm=True)
            return row.id, row.status

    return_id, first = await run_return()
    check("return is accepted automatically", first in {"refunding", "refunded"}, first)
    if first == "pending_admin":
        print("INFO  the automatic limit is used up; approve or reject it in the admin panel")
        return 1
    again_id, _ = await run_return()
    check("a second tap returns the same request", again_id == return_id)
    status = await wait_for(AccountReturn, return_id, {"refunded"})
    check("worker finishes the deletion", status == "refunded", status)

    async with session() as s:
        row = await s.get(AccountReturn, return_id)
        order = await s.get(Order, order_id)
        account = await s.get(VpnAccount, account_id)
        check("unused account is refunded in full", (int(row.amount), int(row.deducted_amount)) == (total, 0), (row.amount, row.deducted_amount))
        check("order is refunded", str(order.status) == "refunded" and int(order.refunded_total) == total, order.status)
        check("local account is revoked", str(account.status) == "revoked", account.status)
        others_after = await s.scalar(select(func.count()).select_from(VpnAccount).where(VpnAccount.status == "active"))
    check("account is gone from the panel", await on_panel(account_id) is None)
    check("wallet is back to its starting balance", await balance_of(user_id) == before, before)
    check("other active accounts are untouched", others_after == others_before, (others_before, others_after))
    print(f"\n{len(FAILED)} failed")
    return 1 if FAILED else 0


sys.exit(asyncio.run(main()))
