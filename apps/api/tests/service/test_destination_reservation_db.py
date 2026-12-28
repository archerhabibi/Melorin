"""ADR-001: a paid NEW account keeps one place on its destination from payment until the account exists or the money is
back. SQLite has no row locks; the last-place race is proven in ``postgres/test_destination_reservation_race_postgres``."""

import pytest
from sqlalchemy import select

from _db import add_destination, make_bundle_on_sale, make_order, make_product, make_store, make_user, open_session
from melorin.core.errors import AppError
from melorin.core.db import utcnow
from melorin.kernel.models.bundles import Bundle, BundleDestination, BundleProduct
from melorin.kernel.models.vpn import Destination, DestinationReservation, Panel, VpnAccount
from melorin.modules.admin.orders import attach_account
from melorin.modules.admin.schemas import AttachExistingAccount
from melorin.modules.catalog import allocation
from melorin.modules.orders import service as orders
from melorin.modules.panel_integrations.adapters.base import ErrorKind, PanelError
from melorin.modules.panel_integrations.capacity import active_counts, capacity_view, held_counts, on_panel_counts, unseen_counts
from melorin.modules.wallet import service as wallet


async def _buyer(s, store, funds=10_000):
    user = await make_user(s)
    w = await wallet.get_wallet(s, user.id, store.id, currency=store.currency)
    await wallet.post(
        s,
        kind="topup",
        key=f"fund:{w.id}",
        currency=store.currency,
        postings=[wallet.Posting(-funds, account="gateway:test:clearing"), wallet.Posting(funds, wallet=w)],
    )
    return user, w


async def _order(s, store, user, product, bundle, **kw):
    order = await make_order(s, user=user, store=store, product=product, status="pending", **kw)
    order.bundle_id = bundle.id
    await s.flush()
    return order


async def _world(s, *, capacity=1, **bundle_kw):
    store, product = await make_store(s), await make_product(s)
    bundle = await make_bundle_on_sale(s, capacity=capacity, **bundle_kw)
    destination = await s.scalar(select(Destination).join(BundleDestination).where(BundleDestination.bundle_id == bundle.id))
    return store, product, bundle, destination


async def _holds(s):
    return [(h.order_id, h.destination_id, h.status) for h in (await s.scalars(select(DestinationReservation))).all()]


async def test_payment_holds_the_place_and_the_next_buyer_is_refused_before_any_money_moves():
    async with open_session() as s:
        store, product, bundle, destination = await _world(s)
        (first, _), (second, second_wallet) = await _buyer(s, store), await _buyer(s, store)
        paid = await _order(s, store, first, product, bundle)
        await orders.pay_with_wallet(s, paid, store)
        assert paid.destination_id == destination.id and await _holds(s) == [(paid.id, destination.id, "held")]

        late = await _order(s, store, second, product, bundle)
        with pytest.raises(AppError) as exc:
            await orders.pay_with_wallet(s, late, store)
        assert exc.value.code == "BUNDLE_UNAVAILABLE"
        assert second_wallet.balance == 10_000 and late.status == "pending" and late.destination_id is None
        assert await held_counts(s, [destination.id]) == {destination.id: 1}


async def test_a_payment_that_fails_leaves_no_place_held():
    async with open_session() as s:
        store, product, bundle, destination = await _world(s)
        (poor, _), (rich, _) = await _buyer(s, store, funds=1), await _buyer(s, store)
        order = await _order(s, store, poor, product, bundle)
        await s.commit()
        with pytest.raises(AppError) as exc:
            await orders.pay_with_wallet(s, order, store)
        assert exc.value.status == 402
        await s.rollback()  # what a request does with a refused payment
        for row in (store, product, bundle, destination, rich):
            await s.refresh(row)
        assert await _holds(s) == []

        again = await _order(s, store, rich, product, bundle)
        await orders.pay_with_wallet(s, again, store)
        assert again.status == "paid" and again.destination_id == destination.id


async def test_the_worker_gets_the_reserved_destination_and_never_another():
    async with open_session() as s:
        store, product, bundle, destination = await _world(s, capacity=5)
        other = await add_destination(s, bundle.id, capacity=5, sort=1)
        user, _ = await _buyer(s, store)
        order = await _order(s, store, user, product, bundle)
        await orders.pay_with_wallet(s, order, store)
        reserved, spare = order.destination_id, other if order.destination_id == destination.id else destination
        row = await s.get(Destination, reserved)

        row.capacity = 0  # lowered after the sale: the paid place stays where it is
        got, _panel, _bundle = await allocation.resolve_allocation(s, order, product)
        assert got.id == reserved

        row.is_enabled = False  # cannot be used now: wait (and in the end refund), never move silently
        with pytest.raises(PanelError) as exc:
            await allocation.resolve_allocation(s, order, product)
        assert exc.value.kind == ErrorKind.TRANSIENT
        assert order.destination_id == reserved != spare.id and await _holds(s) == [(order.id, reserved, "held")]


async def test_one_destination_in_two_bundles_has_one_capacity():
    async with open_session() as s:
        store, product, bundle, destination = await _world(s)
        other = Bundle(name="other", selection_mode="automatic", is_enabled=True)
        s.add(other)
        await s.flush()
        s.add(BundleDestination(bundle_id=other.id, destination_id=destination.id))
        (first, _), (second, _) = await _buyer(s, store), await _buyer(s, store)
        await orders.pay_with_wallet(s, await _order(s, store, first, product, bundle), store)
        with pytest.raises(AppError) as exc:
            await orders.pay_with_wallet(s, await _order(s, store, second, product, other), store)
        assert exc.value.code == "BUNDLE_UNAVAILABLE"


async def test_a_refund_gives_the_place_back():
    async with open_session() as s:
        store, product, bundle, destination = await _world(s)
        admin = await make_user(s, super_admin=True)
        (first, _), (second, _) = await _buyer(s, store), await _buyer(s, store)
        paid = await _order(s, store, first, product, bundle)
        await orders.pay_with_wallet(s, paid, store)
        paid.status = "provisioning_failed"
        await orders.refund(s, paid, admin, "test")
        assert await held_counts(s, [destination.id]) == {}

        again = await _order(s, store, second, product, bundle)
        await orders.pay_with_wallet(s, again, store)
        assert again.status == "paid"


async def test_held_sales_use_up_the_bundle_sales_limit():
    async with open_session() as s:
        store, product, bundle, _ = await _world(s, capacity=100)
        bundle.sales_limit = 1
        (first, _), (second, wallet_two) = await _buyer(s, store), await _buyer(s, store)
        await orders.pay_with_wallet(s, await _order(s, store, first, product, bundle), store)
        with pytest.raises(AppError):
            await orders.pay_with_wallet(s, await _order(s, store, second, product, bundle), store)
        assert wallet_two.balance == 10_000


async def test_manual_attach_ends_the_hold_and_counts_the_account_where_it_really_is():
    async with open_session() as s:
        store, product, bundle, destination = await _world(s)
        other = await add_destination(s, bundle.id, capacity=5, sort=1)
        admin = await make_user(s, super_admin=True)
        buyer, _ = await _buyer(s, store)
        order = await _order(s, store, buyer, product, bundle)
        await orders.pay_with_wallet(s, order, store)
        held_on = order.destination_id
        attached_to = other.id if held_on == destination.id else destination.id
        order.status = "manual_review"
        await s.commit()

        body = AttachExistingAccount(
            destination_id=attached_to,
            username="attached_1",
            panel_ref="ref-1",
            subscription_url="https://sub.test/a",
            reason="created by hand on the panel",
        )
        await attach_account(order.id, body, admin, s)

        assert await held_counts(s, [destination.id, other.id]) == {}
        assert await active_counts(s, [destination.id, other.id]) == {attached_to: 1}
        assert order.destination_id == attached_to
        assert await _holds(s) == [(order.id, attached_to, "consumed")]  # no stale reference to the other destination
        assert (await s.get(Bundle, bundle.id)).sold_count == 1
        member = await s.scalar(select(BundleDestination).where(BundleDestination.destination_id == attached_to))
        assert member.sold_count == 1


async def test_a_test_account_in_a_manual_bundle_is_placed_without_a_picker():
    async with open_session() as s:
        store, product, bundle, _ = await _world(s)
        await add_destination(s, bundle.id, sort=1)
        bundle.selection_mode = "manual"
        user = await make_user(s)
        order = await _order(s, store, user, product, bundle)
        order.kind = "test"
        hold = await allocation.hold_place(s, order)
        assert order.destination_id == hold.destination_id is not None

        sale = await _order(s, store, user, product, bundle)
        with pytest.raises(AppError):  # a paid sale in a manual bundle still needs the customer's choice
            await allocation.hold_place(s, sale)


async def test_only_sales_completed_after_the_panel_reading_are_missing_from_it():
    async with open_session() as s:
        store, product, bundle, destination = await _world(s, capacity=100)
        destination.remote_usage, destination.remote_usage_at = 40, utcnow()
        buyer, _ = await _buyer(s, store)
        order = await _order(s, store, buyer, product, bundle)
        await orders.pay_with_wallet(s, order, store)
        assert await unseen_counts(s, [destination.id]) == {}  # still held: counted as a hold, not twice

        await allocation.consume_place(s, order.id)
        await s.commit()
        assert await unseen_counts(s, [destination.id]) == {destination.id: 1}

        destination.remote_usage, destination.remote_usage_at = 41, utcnow()  # the next reading includes it
        await s.commit()
        assert await unseen_counts(s, [destination.id]) == {}


async def test_an_ended_account_melorin_sold_is_not_a_user_from_outside():
    """The panel's ``total_users`` includes expired and limited accounts; the "made outside Melorin" figure must not
    name Melorin's own ones. What fills the destination is unchanged: only live accounts."""
    async with open_session() as s:
        store, product, bundle, destination = await _world(s, capacity=10)
        user, _ = await _buyer(s, store)
        panel = await s.get(Panel, destination.panel_id)
        for n, status in enumerate(("active", "expired", "limited", "suspended", "revoked", "archived", "pending")):
            order = await make_order(s, user=user, store=store, product=product, status="completed")
            s.add(
                VpnAccount(
                    order_id=order.id,
                    user_id=user.id,
                    store_id=store.id,
                    product_id=product.id,
                    panel_id=panel.id,
                    destination_id=destination.id,
                    username=f"u{n}",
                    status=status,
                )
            )
        await s.flush()
        assert await on_panel_counts(s, [destination.id]) == {destination.id: 4}
        assert await active_counts(s, [destination.id]) == {destination.id: 1}

        destination.target_type, destination.capacity_source = "group", "panel"
        destination.remote_usage, destination.remote_usage_at = 6, utcnow()
        view = capacity_view(destination, 1, on_panel=4)
        assert (view["used"], view["outside_melorin"], view["melorin_accounts"]) == (6, 2, 1)


async def test_a_bundle_closed_to_resellers_is_not_sold_through_a_reseller_store():
    """«فعال برای نمایندگان» off hid the bundle from the list only: a request that named it was still sold."""
    async with open_session() as s:
        store, product, bundle, _ = await _world(s, capacity=5)
        s.add(BundleProduct(bundle_id=bundle.id, product_id=product.id))
        reseller = await make_store(s, kind="reseller")
        bundle.reseller_enabled = False
        await s.flush()
        with pytest.raises(AppError) as exc:
            await allocation.resolve_order_group(s, store_id=reseller.id, product=product, bundle_id=bundle.id)
        assert exc.value.code == "BUNDLE_UNAVAILABLE"
        assert (await allocation.resolve_order_group(s, store_id=store.id, product=product, bundle_id=bundle.id))[0] == bundle.id

        order = await _order(s, reseller, await make_user(s), product, bundle)  # closed after the order was made
        with pytest.raises(AppError) as exc:
            await allocation.hold_place(s, order)
        assert exc.value.code == "BUNDLE_UNAVAILABLE" and await _holds(s) == []
