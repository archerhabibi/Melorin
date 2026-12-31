"""Refunds and account returns in a reseller store are decided by the reseller: the customer's money is his, and the wholesale
cost he paid the platform comes back only for what was not used."""

import pytest
from sqlalchemy import select

from _db import make_order, make_product, make_store, make_user, open_session
from melorin.core import events, settings_store
from melorin.core.db import utcnow
from melorin.core.errors import AppError
from melorin.domain.order_state import OrderStatus
from melorin.kernel.models.stores import Store
from melorin.kernel.models.system import OutboxEvent
from melorin.modules.orders.service import account_return, reseller_refund
from melorin.modules.reseller.schemas import ResellerOrderOut
from melorin.modules.orders.service.refund import refund as admin_refund
from melorin.modules.panel_integrations.adapters.mock import MockPanelAdapter
from melorin.modules.vpn_accounts import live
from melorin.modules.wallet import service as wallet
from test_account_return import GB, _account_world, _allow_mock, _pending_world, _seed_order_payment

TOTAL, COST = 750_000, 500_000


@pytest.fixture(autouse=True)
def mock_panel(monkeypatch):
    """Both the return saga and the live usage reading talk to the in-memory panel."""
    _allow_mock(monkeypatch)
    monkeypatch.setattr(live, "build_adapter", lambda panel: MockPanelAdapter(panel.base_url, panel.config or {}))
    live.reset_cache() if hasattr(live, "reset_cache") else None


async def _reseller_sale(s, *, used=5 * GB, kind_store="reseller"):
    """A delivered sale of a reseller store: customer paid ``TOTAL``, the reseller paid the platform ``COST``."""
    owner, main = await make_user(s), await make_store(s)
    store = await make_store(s, kind=kind_store, owner=owner)
    user, store, _product, order, _panel, account, remote, _scope = await _account_world(s, used=used, total=TOTAL, store=store)
    order.reseller_cost = COST
    customer = await _seed_order_payment(s, user, store, order)
    owner_wallet = await wallet.get_wallet(s, owner.id, main.id)
    for kind, key, amount, account_name in (
        ("topup", f"seed:owner:{order.id}", COST, wallet.acc_store_topup(main.id, "manual_card")),
        ("reseller_cost", f"order:{order.id}:reseller_cost", -COST, wallet.acc_revenue(main.id)),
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
    return owner, store, order, account, remote, customer, owner_wallet


async def _balances(s, *wallets):
    for w in wallets:
        await s.refresh(w)
    return [w.balance for w in wallets]


async def test_refund_returns_the_whole_price_and_only_the_unused_part_of_the_cost():
    async with open_session() as s:
        owner, store, order, _account, _remote, customer, owner_wallet = await _reseller_sale(s)
        quote = await reseller_refund.quote(s, store.id, order.id)
        assert quote.customer_refund == TOTAL and quote.rule == "unused_volume" and 0 < quote.cost_returned < COST
        assert await _balances(s, customer, owner_wallet) == [0, 0]  # a quote moves nothing

        done = await reseller_refund.refund(s, store.id, order.id, owner, "asked by the customer")
        assert done.cost_returned == quote.cost_returned
        assert await _balances(s, customer, owner_wallet) == [TOTAL, quote.cost_returned]
        await s.refresh(order)
        assert order.status == OrderStatus.REFUNDED and order.reseller_cost_refunded == quote.cost_returned

        again = await reseller_refund.refund(s, store.id, order.id, owner, "second tap")
        assert again.cost_returned == quote.cost_returned
        assert await _balances(s, customer, owner_wallet) == [TOTAL, quote.cost_returned]


async def test_another_store_cannot_see_or_refund_the_order():
    async with open_session() as s:
        _owner, _store, order, _a, _r, customer, owner_wallet = await _reseller_sale(s)
        stranger = await make_user(s)
        other = await make_store(s, kind="reseller", owner=stranger)
        for attempt in (
            reseller_refund.quote(s, other.id, order.id),
            reseller_refund.refund(s, other.id, order.id, stranger, "not mine"),
        ):
            with pytest.raises(AppError) as err:
                await attempt
            assert err.value.status == 404
        assert await reseller_refund.list_orders(s, other.id) == []
        assert await _balances(s, customer, owner_wallet) == [0, 0]


async def test_the_platform_admin_cannot_refund_a_reseller_sale():
    async with open_session() as s:
        _owner, _store, order, _a, _r, customer, _w = await _reseller_sale(s)
        admin = await make_user(s, super_admin=True)
        with pytest.raises(AppError) as err:
            await admin_refund(s, order, admin, "nope")
        assert err.value.code == "STORE_MONEY_OWNER_ONLY"
        assert await _balances(s, customer) == [0]


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_a_waiting_return_is_decided_by_the_reseller_and_by_nobody_else(decision):
    async with open_session() as s:
        _user, order, _account, remote, customer, admin, row = await _pending_world(s)
        owner = await make_user(s)
        store = await s.get(Store, row.store_id)
        store.kind, store.owner_user_id = "reseller", owner.id
        await s.commit()
        stranger = await make_user(s)
        other = await make_store(s, kind="reseller", owner=stranger)

        with pytest.raises(AppError) as err:
            await account_return.approve_return(s, row.id, admin)
        assert err.value.code == "STORE_MONEY_OWNER_ONLY"
        with pytest.raises(AppError) as err:
            await account_return.approve_return(s, row.id, stranger, store_id=other.id)
        assert err.value.status == 404
        listed = await account_return.list_returns(s, store_id=store.id)
        assert [r["id"] for r in listed] == [row.id] and listed[0]["reviewer"] == "reseller"

        if decision == "approve":
            done = await account_return.approve_return(s, row.id, owner, store_id=store.id)
            assert done.reviewed_by == owner.id and done.status in {"refunding", "refunded"}
            assert await _balances(s, customer) == [int(order.total)]
        else:
            done = await account_return.reject_return(s, row.id, owner, "مصرف شده است", store_id=store.id)
            assert done.status == "rejected" and remote.status == "active"
            assert await _balances(s, customer) == [0]


async def test_every_reseller_account_hears_about_a_waiting_return():
    async with open_session() as s:
        _user, _order, account, _remote, _customer, _admin, row = await _pending_world(s)
        owner = await make_user(s)
        store = await s.get(Store, row.store_id)
        store.kind, store.owner_user_id = "reseller", owner.id
        store.bot_token_enc = "encrypted-token"
        await account_return._tell_resellers(s, row, account.username)
        await s.commit()
        sent = (await s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))).all()
        (told,) = [e.payload for e in sent if e.payload.get("user_id") == str(owner.id)]
        # bot management is off by default: no button the store bot would refuse, and the notice says where to go instead
        assert not told.get("reply_markup") and settings_store.WEB_PANEL_HINT in told["body"]


async def test_nothing_of_the_cost_returns_for_a_used_up_or_renewed_account():
    async with open_session() as s:
        owner, store, order, account, _r, _c, _w = await _reseller_sale(s, used=60 * GB)
        assert (await reseller_refund.quote(s, store.id, order.id)).cost_returned == 0
        renewal_order = await make_order(s, user=owner, store=store, product=await make_product(s), total=1000, status="completed")
        renewal_order.kind, renewal_order.vpn_account_id, renewal_order.completed_at = "renewal", account.id, utcnow()
        await s.commit()
        quote = await reseller_refund.quote(s, store.id, order.id)
        assert quote.cost_returned == 0 and quote.rule == "consumed"


async def test_an_unreachable_panel_refuses_the_refund_before_any_money_moves(monkeypatch):
    async def down(session, accounts, **kwargs):
        return {}

    async with open_session() as s:
        owner, store, order, _a, _r, customer, owner_wallet = await _reseller_sale(s)
        monkeypatch.setattr(live, "read", down)
        with pytest.raises(AppError) as err:
            await reseller_refund.refund(s, store.id, order.id, owner, "panel is down")
        assert err.value.status >= 409
        assert await _balances(s, customer, owner_wallet) == [0, 0]


async def test_the_listed_rows_match_the_api_shapes():
    async with open_session() as s:
        _owner, store, order, _a, _r, _c, _w = await _reseller_sale(s)
        rows = await reseller_refund.list_orders(s, store.id, q=order.number)
        assert [ResellerOrderOut(**row).id for row in rows] == [order.id] and rows[0]["refundable"]
