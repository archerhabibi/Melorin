"""The manager queue of account returns on the INSTALLED system and its real panel (MASTER_SKILL section 10.6).

THIS WRITES AND STAYS. It buys the cheapest product twice from the wallet of ``E2E_USER_ID`` and returns both while the
automatic limit is used up, so both wait for a manager. The first is rejected (the account must come back as it was and no
money moves), the second approved (one refund, account deleted). The rejected account stays on the panel as test data.
The manager's part goes through the admin HTTP routes the panel's buttons call, in this process; only the sign-in is
replaced, so authentication itself is not tested here (CI covers it). After the rejection the script writes the state a
panel outage would leave (``restore_failed``) on that same test request and checks that the retry button's route really
queues the work. No other account is touched. The normal Telegram messages are sent. Run only where the data is test data.

Run on the server, after the automatic limit is used up (for example with ``live_e2e_return.py``):
    docker exec -i -e E2E_USER_ID=<users.id> -e E2E_CONFIRM=writes-real-data melorin-api-1 python - < scripts/live_e2e_return_queue.py
``E2E_ADMIN_ID`` picks the reviewing super admin; it defaults to ``E2E_USER_ID``.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

import httpx
from sqlalchemy import func, select

import melorin.models  # noqa: F401  (registers every table)
from melorin.app import app
from melorin.core import db
from melorin.core.db import utcnow
from melorin.core.deps import Session, main_store, require_admin_session, resolve_store_context
from melorin.core.errors import AppError
from melorin.core.scope import StoreScope
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.vpn import AccountReturn, Panel, VpnAccount
from melorin.modules.orders import service as orders
from melorin.modules.orders.service import account_return
from melorin.modules.orders.service.refund import refund
from melorin.modules.vpn_accounts import renewal
from melorin.modules.vpn_accounts import returns as return_policy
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


async def status_of(model, row_id: uuid.UUID) -> str:
    async with session() as s:
        return str((await s.get(model, row_id)).status)


async def wait_for(model, row_id: uuid.UUID, done: set[str], seconds: int = 150) -> str:
    status = ""
    for _ in range(seconds // 2):
        status = await status_of(model, row_id)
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


async def local_state(account_id: uuid.UUID) -> tuple:
    async with session() as s:
        account = await s.get(VpnAccount, account_id)
        return str(account.status), account.sold_expires_at, int(account.sold_traffic_bytes or 0)


async def code_of(awaitable) -> str:
    """The Core refusal code, or an empty string when the call was accepted."""
    try:
        await awaitable
    except AppError as exc:
        return str(exc.code)
    return ""


async def buy(user_id: uuid.UUID) -> tuple[uuid.UUID, int, uuid.UUID]:
    async with session() as s:
        store = await main_store(s)
        product = await s.scalar(
            select(Product)
            .where(Product.is_active, ~Product.is_test, Product.archived_at.is_(None), Product.traffic_gb > 0)
            .order_by(Product.main_price)
            .limit(1)
        )
        ctx = await resolve_store_context(s, store.id, await s.get(User, user_id))
        order = await orders.create_order(s, ctx, product_id=product.id, idempotency_key=f"e2e-queue-{uuid.uuid4().hex}", channel="web")
        order_id, total = order.id, int(order.total)
    status = await wait_for(Order, order_id, {"completed", "failed", "refunded", "needs_review"})
    check("purchase is provisioned by the worker", status == "completed", f"order ...{str(order_id)[-6:]} {status}")
    if status != "completed":
        raise SystemExit(1)
    async with session() as s:
        account_id = await s.scalar(select(VpnAccount.id).where(VpnAccount.order_id == order_id))
    return order_id, total, account_id


async def ask_return(user_id: uuid.UUID, account_id: uuid.UUID) -> tuple[uuid.UUID, str]:
    async with session() as s:
        store = await main_store(s)
        ctx = await resolve_store_context(s, store.id, await s.get(User, user_id))
        row = await account_return.request_return(s, StoreScope.of(ctx), account_id, reason="other", confirm=True)
        return row.id, row.status


async def panel_call(admin_id: uuid.UUID, method: str, path: str, **kwargs) -> httpx.Response:
    """One admin-panel request through the real app (routing, validation, error envelope); only the sign-in is replaced."""

    async def signed_in(session: Session):
        return await session.get(User, admin_id)

    app.dependency_overrides[require_admin_session] = signed_in
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api") as client:
            return await client.request(method, f"/api/v1/admin/account-returns{path}", **kwargs)
    finally:
        app.dependency_overrides.pop(require_admin_session, None)


def refusal(response: httpx.Response) -> str:
    """The error code of a refused panel request, or an empty string when it was accepted."""
    if response.is_success:
        return ""
    return str((response.json().get("error") or {}).get("code") or response.status_code)


async def approve(return_id: uuid.UUID, admin_id: uuid.UUID) -> str:
    return refusal(await panel_call(admin_id, "POST", f"/{return_id}/approve"))


async def reject(return_id: uuid.UUID, admin_id: uuid.UUID) -> str:
    return refusal(await panel_call(admin_id, "POST", f"/{return_id}/reject", json={"reason": "آزمایش رد درخواست"}))


async def set_state(return_id: uuid.UUID, status: str, target: str | None) -> None:
    async with session() as s:
        row = await s.get(AccountReturn, return_id)
        row.status, row.restore_target_status = status, target
        await s.commit()


async def retry_stuck_restore(return_id: uuid.UUID, account_id: uuid.UUID, admin_id: uuid.UUID) -> None:
    code = refusal(await panel_call(admin_id, "POST", f"/{return_id}/retry"))
    check("a decided request cannot be retried", code == "RETURN_NOT_RETRYABLE", code)
    before = await on_panel(account_id)
    await set_state(return_id, "restore_failed", "rejected")
    try:
        code = refusal(await panel_call(admin_id, "POST", f"/{return_id}/retry"))
        check("retry of a stuck restore is accepted", code == "", code)
        status = await wait_for(AccountReturn, return_id, {"rejected"}, seconds=60)
        check("the queued retry really reaches the worker", status == "rejected", status)
    finally:
        if await status_of(AccountReturn, return_id) != "rejected":
            await set_state(return_id, "rejected", None)
    after = await on_panel(account_id)
    check(
        "the retried restore leaves the account as it was",
        after is not None and after.status == before.status == "active",
        getattr(after, "status", None),
    )


async def admin_refund(order_id: uuid.UUID, admin_id: uuid.UUID) -> None:
    async with session() as s:
        await refund(s, await s.get(Order, order_id), await s.get(User, admin_id), "e2e")


async def renewal_check(user_id: uuid.UUID, account_id: uuid.UUID) -> None:
    async with session() as s:
        store = await main_store(s)
        await renewal.check_renewable(s, await s.get(VpnAccount, account_id), user_id=user_id, store_id=store.id)


async def has_ledger(key: str) -> bool:
    async with session() as s:
        return await wallet.find_tx(s, key) is not None


async def queued_return(user_id: uuid.UUID, admin_id: uuid.UUID) -> tuple:
    """Buy, ask for the return and check everything that must hold while a manager has not decided."""
    order_id, total, account_id = await buy(user_id)
    paid = await balance_of(user_id)
    before = await on_panel(account_id)
    local_before = await local_state(account_id)
    return_id, status = await ask_return(user_id, account_id)
    check("return waits for a manager", status == "pending_admin", status)
    if status != "pending_admin":
        raise SystemExit(1)
    remote = await on_panel(account_id)
    check("pending account is disabled on the panel", remote is not None and remote.status == "disabled", getattr(remote, "status", None))
    check("pending account is suspended locally", (await local_state(account_id))[0] == "suspended", (await local_state(account_id))[0])
    check("no money moves while pending", await balance_of(user_id) == paid, paid)
    check("order stays completed while pending", await status_of(Order, order_id) == "completed")
    again_id, _ = await ask_return(user_id, account_id)
    check("a second tap returns the same request", again_id == return_id)
    code = await code_of(renewal_check(user_id, account_id))
    check("renewal is refused while pending", code == "ACCOUNT_RETURN_PENDING", code)
    code = await code_of(admin_refund(order_id, admin_id))
    check("admin full refund is held while pending", code == "ORDER_RETURN_OPEN", code)
    return order_id, total, account_id, return_id, paid, before, local_before


async def main() -> int:
    if os.environ.get("E2E_CONFIRM") != "writes-real-data":
        print("refused: set E2E_CONFIRM=writes-real-data")
        return 2
    user_id = uuid.UUID(os.environ["E2E_USER_ID"])
    admin_id = uuid.UUID(os.environ.get("E2E_ADMIN_ID") or str(user_id))
    async with session() as s:
        store = await main_store(s)
        admin = await s.get(User, admin_id)
        policy = await return_policy.configured_policy(s)
        count = await return_policy.recent_return_count(s, user_id, store.id, now=utcnow(), policy=policy)
        if not admin.is_super_admin:
            print("refused: the reviewer is not a super admin")
            return 2
        if count < policy.auto_limit:
            print(f"refused: {count} of {policy.auto_limit} automatic returns used; the next one would not be queued")
            return 2
        others_before = await s.scalar(select(func.count()).select_from(VpnAccount).where(VpnAccount.status == "active"))

    print("--- reject")
    order_id, total, account_id, return_id, paid, before, local_before = await queued_return(user_id, admin_id)
    listed = await panel_call(admin_id, "GET", "")
    shown = next((r for r in listed.json() if r["id"] == str(return_id)), None) if listed.is_success else None
    check("the request is in the manager's list", shown is not None and shown["status"] == "pending_admin", listed.status_code)
    check("the list shows the returns used in the window", shown is not None and shown["returns_in_window"] > 0)
    code = await reject(return_id, admin_id)
    check("the reject button's route accepts", code == "", code)
    status = await wait_for(AccountReturn, return_id, {"rejected"})
    check("request is rejected", status == "rejected", status)
    after = await on_panel(account_id)
    check("panel account is active again", after is not None and after.status == before.status == "active", getattr(after, "status", None))
    check("panel expiry is unchanged", after.expire_at == before.expire_at, (before.expire_at, after.expire_at))
    check("panel volume is unchanged", after.traffic_limit_bytes == before.traffic_limit_bytes, after.traffic_limit_bytes)
    local_after = await local_state(account_id)
    check("local status, expiry and volume are restored", local_after == local_before, (local_after[0], local_after[2]))
    check("rejection moves no money", await balance_of(user_id) == paid, paid)
    check("rejection writes no refund transaction", not await has_ledger(f"account-return:{return_id}:customer"))
    check("order stays completed", await status_of(Order, order_id) == "completed")
    code = await code_of(renewal_check(user_id, account_id))
    check("renewal is allowed again", code == "", code)
    again_id, again = await ask_return(user_id, account_id)
    check("a rejected order opens no second request", (again_id, again) == (return_id, "rejected"), again)
    code = await approve(return_id, admin_id)
    check("a rejected request cannot be approved", code == "RETURN_NOT_PENDING", code)

    print("--- retry")
    await retry_stuck_restore(return_id, account_id, admin_id)

    print("--- approve")
    order_id, total, account_id, return_id, paid, _, _ = await queued_return(user_id, admin_id)
    code = await approve(return_id, admin_id)
    check("the approve button's route accepts", code == "", code)
    status = await wait_for(AccountReturn, return_id, {"refunded"})
    check("worker finishes the approved return", status == "refunded", status)
    async with session() as s:
        row = await s.get(AccountReturn, return_id)
        check(
            "unused account is refunded in full",
            (int(row.amount), int(row.deducted_amount)) == (total, 0),
            (row.amount, row.deducted_amount),
        )
        check("the reviewer is recorded", row.reviewed_by == admin_id and row.reviewed_at is not None and not row.automatic)
    check("order is refunded", await status_of(Order, order_id) == "refunded")
    check("local account is revoked", (await local_state(account_id))[0] == "revoked")
    check("account is gone from the panel", await on_panel(account_id) is None)
    check("wallet got the refund", await balance_of(user_id) == paid + total, total)
    code = await approve(return_id, admin_id)
    check("a second approval is refused", code == "RETURN_NOT_PENDING", code)
    await admin_refund(order_id, admin_id)
    check("admin refund afterwards pays nothing again", await balance_of(user_id) == paid + total, paid + total)

    async with session() as s:
        others_after = await s.scalar(select(func.count()).select_from(VpnAccount).where(VpnAccount.status == "active"))
    check("only the rejected account was added", others_after == others_before + 1, (others_before, others_after))
    print(f"\n{len(FAILED)} failed")
    return 1 if FAILED else 0


sys.exit(asyncio.run(main()))
