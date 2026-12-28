import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from _db import make_order, make_product, make_store, make_user, open_session
from melorin.core import events
from melorin.core.db import utcnow
from melorin.core.scope import StoreScope
from melorin.domain.order_state import OrderStatus, VpnStatus
from melorin.kernel.models.loyalty import LoyaltyAccount, LoyaltyTransaction
from melorin.kernel.models.system import OutboxEvent
from melorin.kernel.models.vpn import AccountReturn, Panel, VpnAccount
from melorin.modules.orders.service import account_return
from melorin.modules.panel_integrations.adapters.base import AccountSpec
from melorin.modules.panel_integrations.adapters.mock import MockPanelAdapter
from melorin.modules.vpn_accounts import returns
from melorin.modules.wallet import service as wallet

GB = 1024**3
MB = 1024**2


async def _account_world(s, *, used=2 * GB, total=750_000, user=None, store=None):
    user = user or await make_user(s)
    store = store or await make_store(s)
    product = await make_product(s, price=total)
    order = await make_order(s, user=user, store=store, product=product, total=total, status=OrderStatus.COMPLETED.value)
    order.paid_at = utcnow()
    panel = Panel(
        name=f"return-panel-{uuid.uuid4().hex[:8]}",
        kind="mock",
        base_url="http://mock.panel",
        config={},
        is_enabled=True,
        health_status="healthy",
    )
    s.add(panel)
    await s.flush()
    username = f"return_{uuid.uuid4().hex[:10]}"
    account = VpnAccount(
        username=username,
        user_id=user.id,
        store_id=store.id,
        order_id=order.id,
        product_id=product.id,
        panel_id=panel.id,
        status=VpnStatus.ACTIVE,
        is_test=False,
        sold_traffic_bytes=50 * GB,
        sold_expires_at=utcnow() + dt.timedelta(days=30),
    )
    s.add(account)
    await s.flush()
    order.vpn_account_id = account.id
    adapter = MockPanelAdapter(panel.base_url, panel.config or {})
    remote = await adapter.create_account(AccountSpec(username, account.sold_expires_at, account.sold_traffic_bytes))
    remote.traffic_used_bytes = used
    return user, store, product, order, panel, account, remote, StoreScope(store.id, user.id)


async def _event_center_texts(s):
    rows = await s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.EVENT_CENTER))
    return [row.payload["text"] for row in rows]


def _allow_mock(monkeypatch):
    monkeypatch.setattr(
        account_return,
        "build_adapter",
        lambda panel: MockPanelAdapter(panel.base_url, panel.config or {}),
    )


async def _seed_order_payment(s, user, store, order):
    customer = await wallet.get_wallet(s, user.id, store.id)
    await wallet.post(
        s,
        kind="topup",
        key=f"seed:topup:{order.id}",
        currency=store.currency,
        store_id=store.id,
        postings=[
            wallet.Posting(-int(order.total), account=wallet.acc_store_topup(store.id, "manual_card")),
            wallet.Posting(int(order.total), wallet=customer),
        ],
    )
    await wallet.post(
        s,
        kind="order_payment",
        key=f"order:{order.id}:payment",
        currency=store.currency,
        store_id=store.id,
        order_id=order.id,
        postings=[
            wallet.Posting(-int(order.total), wallet=customer, min_balance=0),
            wallet.Posting(int(order.total), account=wallet.acc_revenue(store.id)),
        ],
    )
    return customer


def test_refund_formula_matches_200_mb_allowance_example():
    deduction, refund = returns.calculate_refund(paid_amount=750_000, used_bytes=2 * GB, limit_bytes=50 * GB, free_bytes=200 * MB)
    assert deduction == 27_070
    assert refund == 722_930
    assert returns.calculate_refund(paid_amount=750_000, used_bytes=100 * MB, limit_bytes=50 * GB, free_bytes=200 * MB) == (0, 750_000)


@pytest.mark.asyncio
async def test_return_is_partially_refunded_once_and_account_is_removed_after_financial_commit(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        user, store, _product, order, _panel, account, remote, scope = await _account_world(s)
        customer = await _seed_order_payment(s, user, store, order)
        row = await account_return.request_return(s, scope, account.id, reason="not_connecting", confirm=True)
        assert row.status == "refunding"
        assert row.amount == 722_930
        assert row.deducted_amount == 27_070
        assert account.status == VpnStatus.SUSPENDED
        assert remote.status == "disabled"
        assert order.status == OrderStatus.PARTIALLY_REFUNDED
        assert order.refunded_total == 722_930
        await s.refresh(customer)
        assert customer.balance == 722_930
        audit = await wallet.ledger_audit(s)
        assert audit["ok"] is True

        # A duplicate tap returns the same return row; it cannot reverse the same payment twice.
        duplicate = await account_return.request_return(s, scope, account.id, reason="other", confirm=True)
        assert duplicate.id == row.id
        await s.refresh(customer)
        assert customer.balance == 722_930

        completed = await account_return.finalize_return(s, row.id)
        await s.commit()
        assert completed.status == "refunded"
        assert account.status == VpnStatus.REVOKED
        assert await MockPanelAdapter("http://mock.panel").get_account(account.username) is None

        (text,) = [t for t in await _event_center_texts(s) if order.number in t]
        assert text.count("\n") == 3 and "\\n" not in text


@pytest.mark.asyncio
async def test_third_return_waits_for_admin_and_rejection_restores_original_panel_state_without_money_move(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        user, store, _product, order, _panel, account, remote, scope = await _account_world(s, used=100 * MB, total=100_000)
        # Two successful returns in the rolling 30-day window consume the automatic allowance.
        for _ in range(2):
            prior_user, prior_store, prior_product, prior_order, _p, prior_account, _remote, _scope = await _account_world(
                s, used=100 * MB, total=100_000, user=user, store=store
            )
            prior_account.status = VpnStatus.REVOKED
            prior_order.status = OrderStatus.REFUNDED
            s.add(
                AccountReturn(
                    user_id=prior_user.id,
                    store_id=prior_store.id,
                    order_id=prior_order.id,
                    vpn_account_id=prior_account.id,
                    status="refunded",
                    requested_at=utcnow(),
                    amount=100_000,
                    deducted_amount=0,
                    used_bytes=100 * MB,
                    limit_bytes=50 * GB,
                )
            )
        await s.flush()
        admin = await make_user(s, super_admin=True)

        pending = await account_return.request_return(s, scope, account.id, reason="slow_speed", confirm=True)
        assert pending.status == "pending_admin"
        assert pending.automatic is False
        assert account.status == VpnStatus.SUSPENDED
        assert remote.status == "disabled"
        assert pending.amount == 100_000
        (text,) = [t for t in await _event_center_texts(s) if order.number in t]
        assert text.count("\n") == 3 and "\\n" not in text

        rejected = await account_return.reject_return(s, pending.id, admin, "بررسی فنی نشان داد سرویس سالم است")
        await s.commit()
        assert rejected.status == "rejected"
        assert account.status == VpnStatus.ACTIVE
        assert remote.status == "active"
        assert rejected.amount == 100_000  # estimate only; no refund transaction was posted
        assert await wallet.find_tx(s, f"order:{order.id}:payment") is None


@pytest.mark.asyncio
async def test_recent_return_count_uses_requested_at_and_excludes_failed_or_rejected_requests():
    async with open_session() as s:
        user, store, _product, _order, _panel, account, _remote, _scope = await _account_world(s)
        for status in ("refunded", "pending_admin", "restore_failed", "failed", "rejected"):
            other_user, other_store, other_product, other_order, _p, other_account, _r, _sc = await _account_world(
                s, user=user, store=store, total=1_000
            )
            s.add(
                AccountReturn(
                    user_id=other_user.id,
                    store_id=other_store.id,
                    order_id=other_order.id,
                    vpn_account_id=other_account.id,
                    status=status,
                    requested_at=utcnow(),
                    amount=1_000,
                    deducted_amount=0,
                )
            )
        await s.flush()
        policy = await returns.configured_policy(s)
        count = await returns.recent_return_count(s, user.id, store.id, now=utcnow(), policy=policy)
        assert count == 3


@pytest.mark.asyncio
async def test_customer_return_fully_reverses_points_with_future_earning_clawback():
    from melorin.modules.loyalty.earning import _earn, on_order_returned

    async with open_session() as s:
        user, store, _product, order, _panel, _account, _remote, _scope = await _account_world(s, total=1_000)
        points = LoyaltyAccount(user_id=user.id, store_id=store.id, balance=5, lifetime_earned=100, debt=0)
        s.add(points)
        await s.flush()
        s.add(
            LoyaltyTransaction(
                user_id=user.id,
                store_id=store.id,
                account_id=points.id,
                kind="order_earn",
                amount=100,
                balance_after=100,
                order_id=order.id,
                idempotency_key=f"loyalty:earn:{order.id}",
                debt_recovered=0,
            )
        )
        await s.flush()
        await on_order_returned(s, order.id)
        await on_order_returned(s, order.id)
        await s.refresh(points)
        assert points.balance == 0
        assert points.lifetime_earned == 0
        assert points.debt == 95
        future = await _earn(s, points, 100, kind="order_earn", key=f"loyalty:future:{order.id}", order_id=None, memo="future earning")
        await s.flush()
        await s.refresh(points)
        assert future.amount == 5
        assert future.debt_recovered == 95
        assert points.balance == 5
        assert points.debt == 0
        assert points.lifetime_earned == 100
        reversals = (
            await s.scalars(
                select(LoyaltyTransaction).where(LoyaltyTransaction.order_id == order.id, LoyaltyTransaction.kind == "return_reversal")
            )
        ).all()
        assert len(reversals) == 1
        assert reversals[0].amount == -5


class _ProcessDied(BaseException):
    """Stands in for a restart: nothing in the request gets to compensate."""


@pytest.mark.asyncio
async def test_a_return_stranded_mid_saga_is_restored_without_moving_money(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        user, store, _product, order, _panel, account, remote, scope = await _account_world(s)
        customer = await _seed_order_payment(s, user, store, order)
        await s.commit()
        account_id = account.id

        async def die(*_args, **_kwargs):
            raise _ProcessDied

        async def no_compensation(*_args, **_kwargs):
            return None

        with monkeypatch.context() as dead:
            dead.setattr(account_return, "_commit_refund", die)
            dead.setattr(account_return, "_restore_or_queue", no_compensation)
            with pytest.raises(_ProcessDied):
                await account_return.request_return(s, scope, account_id, reason="not_connecting", confirm=True)
        await s.rollback()
        row = await s.scalar(select(AccountReturn).where(AccountReturn.vpn_account_id == account_id))
        assert row.status == "disabling"
        assert remote.status == "disabled"

        assert await account_return.recover_stranded_returns(s) == 0  # a live request is left alone
        row.updated_at = utcnow() - account_return.STRANDED_AFTER - dt.timedelta(minutes=1)
        await s.commit()
        assert await account_return.recover_stranded_returns(s) == 1
        assert row.status == "restore_failed"

        restored = await account_return.restore_return(s, row.id)
        await s.commit()
        assert restored.status == "failed"
        assert remote.status == "active"
        await s.refresh(account)
        assert account.status == VpnStatus.ACTIVE
        await s.refresh(customer)
        assert customer.balance == 0


@pytest.mark.asyncio
async def test_a_failure_before_the_refund_restores_the_account_and_still_raises(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        user, store, _product, order, _panel, account, remote, scope = await _account_world(s)
        customer = await _seed_order_payment(s, user, store, order)
        await s.commit()
        account_id = account.id

        async def boom(*_args, **_kwargs):
            raise RuntimeError("ledger unavailable")

        monkeypatch.setattr(account_return, "_commit_refund", boom)
        with pytest.raises(RuntimeError):
            await account_return.request_return(s, scope, account_id, reason="other", confirm=True)
        row = await s.scalar(
            select(AccountReturn).where(AccountReturn.vpn_account_id == account_id).execution_options(populate_existing=True)
        )
        assert row.status == "failed"
        assert remote.status == "active"
        await s.refresh(customer)
        assert customer.balance == 0
