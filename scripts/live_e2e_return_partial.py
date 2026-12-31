"""Partial account return after REAL consumption, on the INSTALLED system and its real panel (MASTER_SKILL section 10.2).

THIS WRITES AND STAYS. Two phases, so that real traffic can be pushed through the new account in between
(``scripts/live_e2e_traffic.py`` on the host, or any VPN client). Consumption must end above the free allowance and
within the allowed share of the plan. Run only where the data is test data.

Run on the server:
    docker exec -i -e E2E_PHASE=buy -e E2E_USER_ID=<users.id> -e E2E_CONFIRM=writes-real-data \
        melorin-api-1 python - < scripts/live_e2e_return_partial.py
    python3 scripts/live_e2e_traffic.py <xray binary> <account id> <MiB>
    docker exec -i -e E2E_PHASE=return -e E2E_ACCOUNT_ID=<account id> -e E2E_CONFIRM=writes-real-data \
        melorin-api-1 python - < scripts/live_e2e_return_partial.py

If the customer's automatic limit is used up, the request is approved through the Core service by ``E2E_ADMIN_ID``
(default: the customer, who must then be a super admin). The admin panel's HTTP route is not exercised.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select

import melorin.models  # noqa: F401  (registers every table)
from melorin.core import db
from melorin.core.deps import main_store, resolve_store_context
from melorin.core.errors import AppError
from melorin.core.scope import StoreScope
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import AccountReturn, Panel, VpnAccount
from melorin.modules.orders import service as orders
from melorin.modules.orders.service import account_return
from melorin.modules.orders.service.refund import refund
from melorin.modules.vpn_accounts import returns as return_policy
from melorin.modules.wallet import service as wallet

MIB = 1024 * 1024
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


async def wait_for(model, row_id: uuid.UUID, done: set[str], seconds: int = 150) -> str:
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


async def code_of(awaitable) -> str:
    """The Core refusal code, or an empty string when the call was accepted."""
    try:
        await awaitable
    except AppError as exc:
        return str(exc.code)
    return ""


async def buy() -> int:
    user_id = uuid.UUID(os.environ["E2E_USER_ID"])
    async with session() as s:
        store = await main_store(s)
        # The most expensive volume product: with small test prices a cheaper one rounds the deduction to zero.
        product = await s.scalar(
            select(Product)
            .where(Product.is_active, ~Product.is_test, Product.archived_at.is_(None), Product.traffic_gb > 0)
            .order_by(Product.main_price.desc())
            .limit(1)
        )
        ctx = await resolve_store_context(s, store.id, await s.get(User, user_id))
        order = await orders.create_order(s, ctx, product_id=product.id, idempotency_key=f"e2e-partial-{uuid.uuid4().hex}", channel="web")
        order_id, total, gigabytes = order.id, int(order.total), product.traffic_gb
    status = await wait_for(Order, order_id, {"completed", "failed", "refunded", "needs_review"})
    check("purchase is provisioned by the worker", status == "completed", f"order ...{str(order_id)[-6:]} {status}")
    if status != "completed":
        return 1
    async with session() as s:
        account_id = await s.scalar(select(VpnAccount.id).where(VpnAccount.order_id == order_id))
        policy = await return_policy.configured_policy(s)
    highest = gigabytes * 1024 * policy.max_usage_percent // 100
    # Smallest consumption whose deduction does not round to zero.
    lowest = policy.free_mb + -(-gigabytes * 1024 // (2 * total))
    print(f"ACCOUNT_ID={account_id}")
    print(f"paid={total} plan_gb={gigabytes} consume_MiB_between={lowest}..{highest}")
    return 0


async def give_back() -> int:
    account_id = uuid.UUID(os.environ["E2E_ACCOUNT_ID"])
    async with session() as s:
        account = await s.get(VpnAccount, account_id)
        user_id, order_id = account.user_id, account.order_id
        total = int((await s.get(Order, order_id)).total)
        limit = int(account.sold_traffic_bytes)
        policy = await return_policy.configured_policy(s)
        admin_id = uuid.UUID(os.environ.get("E2E_ADMIN_ID") or str(user_id))
    used_before = int((await on_panel(account_id)).traffic_used_bytes or 0)
    eligible = used_before > policy.free_bytes and used_before * 100 <= limit * policy.max_usage_percent
    check("real consumption is above the free allowance and within the limit", eligible, f"{used_before / MIB:.1f} MiB")
    if not eligible:
        return 1
    before = await balance_of(user_id)

    async with session() as s:
        store = await main_store(s)
        ctx = await resolve_store_context(s, store.id, await s.get(User, user_id))
        preview = await account_return.preview_return(s, StoreScope.of(ctx), account_id)
    async with session() as s:
        store = await main_store(s)
        ctx = await resolve_store_context(s, store.id, await s.get(User, user_id))
        row = await account_return.request_return(s, StoreScope.of(ctx), account_id, reason="other", confirm=True)
        return_id, status, automatic = row.id, row.status, row.automatic
    print(f"preview={ {k: v for k, v in preview.items() if 'amount' in k or 'refund' in k or 'deduct' in k} }")
    print(f"request={status} automatic={automatic}")

    if status == "pending_admin":
        remote = await on_panel(account_id)
        check("pending account is disabled on the panel", remote is not None and remote.status == "disabled")
        check("no money moves while pending", await balance_of(user_id) == before, before)
        async with session() as s:
            await account_return.approve_return(s, return_id, await s.get(User, admin_id))

    status = await wait_for(AccountReturn, return_id, {"refunded"})
    check("return is finished by the worker", status == "refunded", status)

    async with session() as s:
        row = await s.get(AccountReturn, return_id)
        used, amount, deducted = int(row.used_bytes), int(row.amount), int(row.deducted_amount)
        order = await s.get(Order, order_id)
        order_status, refunded_total = str(order.status), int(order.refunded_total)
        account_status = str((await s.get(VpnAccount, account_id)).status)
        payment = await wallet.find_tx(s, f"order:{order_id}:payment")
        reversal = await wallet.find_tx(s, f"account-return:{return_id}:customer")
    expected = int((Decimal(total) * max(0, used - policy.free_bytes) / Decimal(limit)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    check("final consumption is not lower than what the panel showed before", used >= used_before, f"{used_before} -> {used}")
    check("deduction follows P x max(0, U - F) / V", deducted == expected, f"used={used / MIB:.1f} MiB deducted={deducted} expected={expected}")
    check("the deduction is not zero", deducted > 0, deducted)
    check("refund plus deduction is what was paid", amount + deducted == total, f"{amount} + {deducted} = {total}")
    check("order is partially refunded", order_status == "partially_refunded" and refunded_total == amount, f"{order_status} {refunded_total}")
    check("ledger reversal is linked to the payment", reversal is not None and payment is not None and reversal.reverses_id == payment.id)
    check("wallet got exactly the refund", await balance_of(user_id) == before + amount, f"{before} + {amount}")
    check("local account is revoked", account_status == "revoked", account_status)
    check("account is gone from the panel", await on_panel(account_id) is None)

    async with session() as s:
        code = await code_of(refund(s, await s.get(Order, order_id), await s.get(User, admin_id), "e2e"))
    check("admin full refund of a returned order is refused", code == "INVALID_ORDER_STATE", code)
    async with session() as s:
        code = await code_of(account_return.approve_return(s, return_id, await s.get(User, admin_id)))
    check("approving again is refused", code == "RETURN_NOT_PENDING", code)
    check("nothing is paid twice", await balance_of(user_id) == before + amount, before + amount)
    return 0


async def main() -> int:
    if os.environ.get("E2E_CONFIRM") != "writes-real-data":
        print("refused: set E2E_CONFIRM=writes-real-data")
        return 2
    phase = {"buy": buy, "return": give_back}.get(os.environ.get("E2E_PHASE", ""))
    if phase is None:
        print("refused: set E2E_PHASE=buy or E2E_PHASE=return")
        return 2
    code = await phase()
    print(f"\n{len(FAILED)} failed")
    return 1 if FAILED else code


sys.exit(asyncio.run(main()))
