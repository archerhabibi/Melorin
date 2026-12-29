import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from _db import make_order, make_product, make_store, make_user, open_session
from melorin.core import events
from melorin.core.db import utcnow
from melorin.core.errors import AppError
from melorin.core.scope import StoreScope
from melorin.domain.order_state import OrderStatus, VpnStatus
from melorin.kernel.models.loyalty import LoyaltyAccount, LoyaltyTransaction
from melorin.kernel.models.orders import Order
from melorin.kernel.models.system import OutboxEvent
from melorin.kernel.models.vpn import AccountReturn, Panel, VpnAccount
from melorin.modules.orders.service import account_return, refund as refund_order
from melorin.modules.panel_integrations.adapters.base import AccountSpec, ErrorKind, PanelError
from melorin.modules.panel_integrations.adapters.mock import MockPanelAdapter
from melorin.modules.vpn_accounts import renewal, returns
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

        # A partly returned order can not be refunded in full on top of that.
        with pytest.raises(AppError) as err:
            await refund_order(s, order, await make_user(s, super_admin=True), "again")
        assert err.value.code == "INVALID_ORDER_STATE"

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


def _panel_that(monkeypatch, **methods):
    """The mock panel with some calls replaced, to stand in for an outage or a panel that ignores a command."""
    adapter = type("BrokenPanel", (MockPanelAdapter,), methods)
    monkeypatch.setattr(account_return, "build_adapter", lambda panel: adapter(panel.base_url, panel.config or {}))


async def _row_for(s, account_id):
    return await s.scalar(select(AccountReturn).where(AccountReturn.vpn_account_id == account_id).execution_options(populate_existing=True))


async def _pending_world(s):
    """A third return inside the window: disabled on the panel, waiting for a manager, money not moved."""
    user, store, _product, order, panel, account, remote, scope = await _account_world(s, used=100 * MB, total=100_000)
    for _ in range(2):
        _u, _s, _p, prior_order, _panel, prior_account, _r, _sc = await _account_world(s, total=100_000, user=user, store=store)
        prior_account.status, prior_order.status = VpnStatus.REVOKED, OrderStatus.REFUNDED
        s.add(
            AccountReturn(
                user_id=user.id,
                store_id=store.id,
                order_id=prior_order.id,
                vpn_account_id=prior_account.id,
                status="refunded",
                requested_at=utcnow(),
                amount=100_000,
                deducted_amount=0,
            )
        )
    customer = await _seed_order_payment(s, user, store, order)
    admin = await make_user(s, super_admin=True)
    await s.commit()
    row = await account_return.request_return(s, scope, account.id, reason="slow_speed", confirm=True)
    assert row.status == "pending_admin"
    return user, order, account, remote, customer, admin, row


async def test_panel_outage_stops_a_return_before_any_change(monkeypatch):
    async def down(self):
        return False

    _panel_that(monkeypatch, health_check=down)
    async with open_session() as s:
        user, store, _product, order, _panel, account, remote, scope = await _account_world(s)
        customer = await _seed_order_payment(s, user, store, order)
        await s.commit()
        for attempt in (
            account_return.preview_return(s, scope, account.id),
            account_return.request_return(s, scope, account.id, reason="other", confirm=True),
        ):
            with pytest.raises(AppError) as err:
                await attempt
            assert err.value.code == "RETURN_PANEL_UNAVAILABLE"
        assert await _row_for(s, account.id) is None
        assert remote.status == "active" and account.status == VpnStatus.ACTIVE
        await s.refresh(customer)
        assert customer.balance == 0


async def test_preview_estimates_the_refund_and_changes_nothing(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        _user, _store, _product, _order, _panel, account, remote, scope = await _account_world(s)
        estimate = await account_return.preview_return(s, scope, account.id)
        assert (estimate["estimated_refund"], estimate["estimated_deduction"]) == (722_930, 27_070)
        assert remote.status == "active" and await _row_for(s, account.id) is None
        # A panel that disagrees with Melorin about the account is never acted on.
        remote.status = "disabled"
        for attempt in (
            account_return.preview_return(s, scope, account.id),
            account_return.request_return(s, scope, account.id, reason="other", confirm=True),
        ):
            with pytest.raises(AppError) as err:
                await attempt
            assert err.value.code == "RETURN_PANEL_STATE_MISMATCH"


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("test_account", "ACCOUNT_NOT_RETURNABLE"),
        ("free_order", "ACCOUNT_NOT_RETURNABLE"),
        ("unlimited", "RETURN_UNLIMITED"),
        ("too_old", "RETURN_TOO_OLD"),
        ("too_much_used", "RETURN_TOO_MUCH_USED"),
        ("renewed", "RETURN_RENEWED"),
    ],
)
async def test_an_ineligible_account_is_refused_before_it_is_disabled(monkeypatch, case, code):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        user, store, product, order, _panel, account, remote, scope = await _account_world(s)
        if case == "test_account":
            account.is_test = True
        elif case == "free_order":
            order.payment_method = "free"
        elif case == "unlimited":
            account.sold_traffic_bytes = 0
        elif case == "too_old":
            order.paid_at = utcnow() - dt.timedelta(days=3, minutes=1)
        elif case == "too_much_used":
            remote.traffic_used_bytes = 3 * GB  # 6% of 50 GB
        else:
            renewal = await make_order(s, user=user, store=store, product=product, total=1_000, status=OrderStatus.COMPLETED.value)
            renewal.kind, renewal.vpn_account_id = "renewal", account.id
        await s.commit()
        with pytest.raises(AppError) as err:
            await account_return.request_return(s, scope, account.id, reason="other", confirm=True)
        assert err.value.code == code
        assert remote.status == "active" and await _row_for(s, account.id) is None


async def test_only_the_owner_in_the_same_store_may_return_and_must_confirm(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        user, store, _product, _order, _panel, account, remote, scope = await _account_world(s)
        stranger, other_store = await make_user(s), await make_store(s)
        await s.commit()
        for foreign in (StoreScope(store.id, stranger.id), StoreScope(other_store.id, user.id)):
            with pytest.raises(AppError) as err:
                await account_return.request_return(s, foreign, account.id, reason="other", confirm=True)
            assert err.value.code == "NOT_FOUND"
        for kwargs, code in (
            ({"reason": "other", "confirm": False}, "RETURN_CONFIRMATION_REQUIRED"),
            ({"reason": "because", "confirm": True}, "RETURN_REASON_INVALID"),
        ):
            with pytest.raises(AppError) as err:
                await account_return.request_return(s, scope, account.id, **kwargs)
            assert err.value.code == code
        assert remote.status == "active"


async def test_usage_crossing_the_limit_while_disabling_restores_the_account_and_may_be_retried(monkeypatch):
    async def disable_after_a_burst(self, username):
        await MockPanelAdapter.suspend_account(self, username)
        (await self.get_account(username)).traffic_used_bytes = 3 * GB

    _panel_that(monkeypatch, suspend_account=disable_after_a_burst)
    async with open_session() as s:
        user, store, _product, order, _panel, account, remote, scope = await _account_world(s)
        customer = await _seed_order_payment(s, user, store, order)
        await s.commit()
        account_id = account.id
        with pytest.raises(AppError) as err:
            await account_return.request_return(s, scope, account_id, reason="other", confirm=True)
        assert err.value.code == "RETURN_TOO_MUCH_USED"
        first = await _row_for(s, account_id)
        assert first.status == "failed" and remote.status == "active"
        await s.refresh(customer)
        assert customer.balance == 0

        _allow_mock(monkeypatch)
        remote.traffic_used_bytes = 2 * GB
        again = await account_return.request_return(s, scope, account_id, reason="other", confirm=True)
        assert (again.id, again.status, again.attempts) == (first.id, "refunding", 2)
        await s.refresh(customer)
        assert customer.balance == 722_930


async def test_manager_approval_refunds_once_even_after_the_customer_window_closed(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        _user, order, _account, _remote, customer, admin, row = await _pending_world(s)
        # Asked on day two, reviewed on day five: the customer was on time.
        order.paid_at = utcnow() - dt.timedelta(days=5)
        row.requested_at = utcnow() - dt.timedelta(days=3)
        await s.commit()

        approved = await account_return.approve_return(s, row.id, admin)
        assert approved.status == "refunding" and approved.reviewed_by == admin.id
        await s.refresh(customer)
        assert customer.balance == 100_000
        for again in (account_return.approve_return(s, row.id, admin), account_return.reject_return(s, row.id, admin, "late")):
            with pytest.raises(AppError) as err:
                await again
            assert err.value.code == "RETURN_NOT_PENDING"

        # The same payment can not be given back a second time, by the order refund or by the ledger itself.
        payment = await wallet.find_tx(s, f"order:{order.id}:payment")
        with pytest.raises(AppError) as err:
            await wallet.reverse(s, payment, key=f"order:{order.id}:refund")
        assert err.value.code == "LEDGER_PARTIALLY_REVERSED"
        assert order.status == OrderStatus.REFUNDED  # under the free allowance, so the return was in full
        await refund_order(s, order, admin, "twice")  # a repeated refund is a no-op
        await s.refresh(customer)
        assert customer.balance == 100_000


@pytest.mark.parametrize(
    ("what_changed", "code"),
    [("enabled_again", "RETURN_ACCOUNT_NOT_DISABLED"), ("used_more", "RETURN_TOO_MUCH_USED")],
)
async def test_approval_rechecks_the_panel_and_rejects_when_a_rule_no_longer_holds(monkeypatch, what_changed, code):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        _user, _order, account, remote, customer, admin, row = await _pending_world(s)
        account_id, return_id = account.id, row.id
        if what_changed == "enabled_again":
            remote.status = "active"
        else:
            remote.traffic_used_bytes = 3 * GB
        with pytest.raises(AppError) as err:
            await account_return.approve_return(s, return_id, admin)
        assert err.value.code == code
        assert (await _row_for(s, account_id)).status == "rejected"
        assert remote.status == "active"
        await s.refresh(customer)
        assert customer.balance == 0


async def test_an_approved_refund_that_fails_restores_the_account(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        _user, _order, account, remote, customer, admin, row = await _pending_world(s)
        account_id, return_id = account.id, row.id

        async def boom(*_args, **_kwargs):
            raise RuntimeError("ledger unavailable")

        monkeypatch.setattr(account_return, "_commit_refund", boom)
        with pytest.raises(RuntimeError):
            await account_return.approve_return(s, return_id, admin)
        assert (await _row_for(s, account_id)).status == "failed"
        assert remote.status == "active"
        await s.refresh(customer)
        assert customer.balance == 0


async def test_an_unconfirmed_panel_deletion_is_retried_without_refunding_twice(monkeypatch):
    async def ignores_delete(self, username):
        return None

    _panel_that(monkeypatch, revoke_account=ignores_delete)
    async with open_session() as s:
        user, store, _product, order, _panel, account, _remote, scope = await _account_world(s)
        customer = await _seed_order_payment(s, user, store, order)
        await s.commit()
        account_id = account.id
        return_id = (await account_return.request_return(s, scope, account_id, reason="other", confirm=True)).id
        with pytest.raises(AppError) as err:
            await account_return.finalize_return(s, return_id)
        assert err.value.code == "RETURN_DELETE_UNCONFIRMED"
        await s.rollback()  # what the outbox worker does before it tries again
        assert (await _row_for(s, account_id)).status == "refunding"
        await s.refresh(customer)
        assert customer.balance == 722_930

        _allow_mock(monkeypatch)
        for _ in range(2):
            done = await account_return.finalize_return(s, return_id)
            await s.commit()
            assert done.status == "refunded"
        await s.refresh(customer)
        assert customer.balance == 722_930


async def test_a_rejection_waits_for_an_unreachable_panel_and_then_finishes(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        _user, _order, account, remote, customer, admin, row = await _pending_world(s)
        account_id, return_id = account.id, row.id

        async def unreachable(self, username):
            raise PanelError(ErrorKind.TRANSIENT, "panel down")

        _panel_that(monkeypatch, resume_account=unreachable)
        queued = await account_return.reject_return(s, return_id, admin, "service is healthy")
        assert (queued.status, queued.restore_target_status) == ("restore_failed", "rejected")
        topics = list(await s.scalars(select(OutboxEvent.topic)))
        assert events.ACCOUNT_RETURN_RESTORE in topics
        with pytest.raises(PanelError):
            await account_return.restore_return(s, return_id)
        await s.rollback()

        _allow_mock(monkeypatch)
        restored = await account_return.restore_return(s, return_id)
        await s.commit()
        assert restored.status == "rejected" and restored.completed_at is not None
        assert remote.status == "active"
        assert (await _row_for(s, account_id)).status == "rejected"
        await s.refresh(customer)
        assert customer.balance == 0


async def test_an_admin_refund_waits_while_a_return_is_open(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        _user, order, _account, _remote, customer, admin, row = await _pending_world(s)
        order_id, return_id = order.id, row.id
        with pytest.raises(AppError) as err:
            await refund_order(s, order, admin, "goodwill")
        assert err.value.code == "ORDER_RETURN_OPEN"
        await s.rollback()
        assert (await s.get(Order, order_id, populate_existing=True)).status == OrderStatus.COMPLETED

        await s.refresh(admin)
        await account_return.reject_return(s, return_id, admin, "full refund instead")
        await refund_order(s, await s.get(Order, order_id), admin, "goodwill")
        await s.refresh(customer)
        assert customer.balance == 100_000


async def test_a_stuck_restore_never_blocks_the_admin_refund_nor_revives_the_account(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        _user, order, account, remote, customer, admin, row = await _pending_world(s)
        account_id, order_id, return_id = account.id, order.id, row.id

        async def unreachable(self, username):
            raise PanelError(ErrorKind.TRANSIENT, "panel down")

        _panel_that(monkeypatch, resume_account=unreachable)
        assert (await account_return.reject_return(s, return_id, admin, "service is healthy")).status == "restore_failed"
        await s.refresh(admin)
        await refund_order(s, await s.get(Order, order_id), admin, "the panel is gone")

        _allow_mock(monkeypatch)
        closed = await account_return.restore_return(s, return_id)
        await s.commit()
        assert closed.status == "rejected"
        assert remote.status == "disabled"  # left for the revoke that the refund queued
        assert (await _row_for(s, account_id)).completed_at is not None
        await s.refresh(customer)
        assert customer.balance == 100_000


@pytest.mark.parametrize("cost_in_ledger", [True, False])
async def test_the_reseller_cost_comes_back_in_the_same_proportion(monkeypatch, cost_in_ledger):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        owner, main = await make_user(s), await make_store(s)
        reseller = await make_store(s, kind="reseller", owner=owner)
        user, store, _product, order, _panel, account, remote, scope = await _account_world(s, store=reseller)
        order.reseller_cost = 500_000
        customer = await _seed_order_payment(s, user, store, order)
        owner_wallet = await wallet.get_wallet(s, owner.id, main.id)
        if cost_in_ledger:
            for kind, key, amount, account_name in (
                ("topup", f"seed:owner:{order.id}", 500_000, wallet.acc_store_topup(main.id, "manual_card")),
                ("reseller_cost", f"order:{order.id}:reseller_cost", -500_000, wallet.acc_revenue(main.id)),
            ):
                await wallet.post(
                    s,
                    kind=kind,
                    key=key,
                    currency=main.currency,
                    store_id=main.id,
                    order_id=order.id,
                    postings=[wallet.Posting(amount, wallet=owner_wallet), wallet.Posting(-amount, account=account_name)],
                )
        await s.commit()
        account_id = account.id
        if cost_in_ledger:
            await account_return.request_return(s, scope, account_id, reason="other", confirm=True)
            await s.refresh(owner_wallet)
            await s.refresh(order)
            expected = 481_953  # 500_000 * 722_930 / 750_000, half up
            assert owner_wallet.balance == expected == order.reseller_cost_refunded
        else:
            with pytest.raises(AppError) as err:
                await account_return.request_return(s, scope, account_id, reason="other", confirm=True)
            assert err.value.code == "RETURN_RESELLER_LEDGER_MISSING"
            assert remote.status == "active"
            await s.refresh(customer)
            assert customer.balance == 0


@pytest.mark.asyncio
async def test_managers_are_told_once_about_a_return_that_stays_unfinished(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        user, store, _product, order, _panel, account, _remote, scope = await _account_world(s)
        await _seed_order_payment(s, user, store, order)
        await s.commit()
        row = await account_return.request_return(s, scope, account.id, reason="not_connecting", confirm=True)
        assert row.status == "refunding"
        alerts = select(OutboxEvent).where(OutboxEvent.dedup_key.like(f"ec:account-return-stuck:{row.id}:%"))

        await account_return.recover_stranded_returns(s)
        assert (await s.scalars(alerts)).all() == []  # the normal deletion still has time

        row.updated_at = utcnow() - account_return.STRANDED_AFTER - dt.timedelta(minutes=1)
        await s.commit()
        await account_return.recover_stranded_returns(s)
        await account_return.recover_stranded_returns(s)
        sent = (await s.scalars(alerts)).all()
        assert len(sent) == 1 and sent[0].topic == events.EVENT_CENTER and account.username in sent[0].payload["text"]


@pytest.mark.asyncio
async def test_a_pending_return_blocks_renewal_and_a_second_request(monkeypatch):
    _allow_mock(monkeypatch)
    async with open_session() as s:
        user, store, _product, _order, _panel, account, _remote, scope = await _pending_world(s)
        row = await account_return.request_return(s, scope, account.id, reason="other", confirm=True)
        assert row.status == "pending_admin"
        with pytest.raises(AppError) as err:
            await renewal.check_renewable(s, account, user_id=user.id, store_id=store.id)
        assert err.value.code == "ACCOUNT_RETURN_PENDING"
        again = await account_return.request_return(s, scope, account.id, reason="other", confirm=True)
        assert again.id == row.id and again.status == "pending_admin"
