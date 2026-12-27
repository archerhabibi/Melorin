"""Two buyers pay for the last place at the same moment: real PostgreSQL row locks must let exactly one of them in,
both inside one bundle and across two bundles that share the destination (ADR-001, acceptance 4 and 11)."""

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from _db import add_destination, make_bundle_on_sale, make_order, make_product, make_store, make_user, open_schema_engine, pg_url
from melorin.core.errors import AppError
from melorin.kernel.models.bundles import Bundle, BundleDestination
from melorin.kernel.models.orders import Order
from melorin.kernel.models.stores import Store
from melorin.kernel.models.vpn import Destination, DestinationReservation, VpnAccount
from melorin.kernel.models.wallet import LedgerTransaction
from melorin.modules.catalog.allocation import eligibility, reservation
from melorin.modules.orders import service as orders
from melorin.modules.wallet import service as wallet

pytestmark = [
    pytest.mark.concurrency,
    pytest.mark.skipif(pg_url() is None, reason="PostgreSQL lane: set TEST_PG_URL"),
]


async def _seed(factory, *, two_bundles):
    async with factory() as s:
        store, product = await make_store(s), await make_product(s, price=1_000)
        first = await make_bundle_on_sale(s, capacity=1)
        bundles = [first, first]
        if two_bundles:
            destination = await s.scalar(select(Destination.id))
            second = Bundle(name="second", selection_mode="automatic", is_enabled=True)
            s.add(second)
            await s.flush()
            s.add(BundleDestination(bundle_id=second.id, destination_id=destination))
            bundles = [first, second]
        order_ids = []
        for bundle in bundles:
            user = await make_user(s)
            w = await wallet.get_wallet(s, user.id, store.id, currency=store.currency)
            await wallet.post(
                s,
                kind="topup",
                key=f"fund:{w.id}",
                currency=store.currency,
                postings=[wallet.Posting(-5_000, account="gateway:test:clearing"), wallet.Posting(5_000, wallet=w)],
            )
            order = await make_order(s, user=user, store=store, product=product, status="pending")
            order.bundle_id = bundle.id
            order_ids.append(order.id)
        await s.commit()
        return store.id, order_ids


async def _pay(factory, store_id, order_id):
    async with factory() as s:
        store = await s.get(Store, store_id)
        order = await s.get(Order, order_id, with_for_update=True)
        try:
            await orders.pay_with_wallet(s, order, store)
            await s.commit()
            return "paid"
        except AppError as exc:
            await s.rollback()
            return exc.code


@pytest.mark.parametrize("two_bundles", [False, True], ids=["one-bundle", "shared-destination"])
async def test_only_one_of_two_parallel_payments_gets_the_last_place(monkeypatch, two_bundles):
    count = reservation.bundle_candidates

    async def slow_count(*args, **kwargs):
        found = await count(*args, **kwargs)
        await asyncio.sleep(0.5)  # without the row locks both payments would count the same free place
        return found

    monkeypatch.setattr(reservation, "bundle_candidates", slow_count)
    async with open_schema_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        store_id, order_ids = await _seed(factory, two_bundles=two_bundles)
        results = await asyncio.wait_for(asyncio.gather(*[_pay(factory, store_id, o) for o in order_ids]), timeout=45)
        assert sorted(results) == ["BUNDLE_UNAVAILABLE", "paid"]
        async with factory() as s:
            assert await s.scalar(select(func.count()).select_from(DestinationReservation)) == 1
            assert await s.scalar(select(func.count()).select_from(LedgerTransaction).where(LedgerTransaction.kind == "purchase")) == 1


async def test_a_place_stays_counted_while_another_bundle_completes_its_account(monkeypatch):
    """Accounts and holds are two counts. The completion of an order must not slip between them for a buyer who already
    holds the shared destination's lock, or the place is seen in neither and sold twice."""
    async with open_schema_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        store_id, (first_order, second_order) = await _seed(factory, two_bundles=True)
        assert await _pay(factory, store_id, first_order) == "paid"

        async def complete_first():
            async with factory() as s:
                order = await s.get(Order, first_order)
                destination = await s.get(Destination, order.destination_id)
                s.add(
                    VpnAccount(
                        username="first",
                        user_id=order.user_id,
                        store_id=order.store_id,
                        order_id=order.id,
                        product_id=order.product_id,
                        destination_id=destination.id,
                        panel_id=destination.panel_id,
                        status="active",
                    )
                )
                await s.flush()
                await reservation.fulfil_place(s, order, destination.id)
                await s.commit()

        count_holds = eligibility.held_counts
        completion: list[asyncio.Task] = []

        async def count_holds_after_the_completion_tried(session, destination_ids):
            if not completion:  # the accounts are already counted at this point
                completion.append(asyncio.create_task(complete_first()))
                await asyncio.wait(completion, timeout=1)
            return await count_holds(session, destination_ids)

        monkeypatch.setattr(eligibility, "held_counts", count_holds_after_the_completion_tried)
        result = await asyncio.wait_for(_pay(factory, store_id, second_order), timeout=45)
        await asyncio.wait_for(completion[0], timeout=45)
        assert result == "BUNDLE_UNAVAILABLE"


@pytest.mark.parametrize(
    ("balancing", "expected"),
    [("round_robin", [2, 2, 2]), ("least_active", [2, 2, 2]), ("least_fill", [2, 2, 2]), ("fill_first", [0, 0, 6])],
)
async def test_parallel_payments_follow_the_distribution_method(balancing, expected):
    """Six buyers at once: every one must see the places the earlier ones took, whatever the method."""
    async with open_schema_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as s:
            store, product = await make_store(s), await make_product(s, price=1_000)
            bundle = await make_bundle_on_sale(s, capacity=10)
            bundle.balancing = balancing
            await add_destination(s, bundle.id, capacity=10)
            await add_destination(s, bundle.id, capacity=10)
            order_ids = []
            for _ in range(6):
                user = await make_user(s)
                w = await wallet.get_wallet(s, user.id, store.id, currency=store.currency)
                await wallet.post(
                    s,
                    kind="topup",
                    key=f"fund:{w.id}",
                    currency=store.currency,
                    postings=[wallet.Posting(-5_000, account="gateway:test:clearing"), wallet.Posting(5_000, wallet=w)],
                )
                order = await make_order(s, user=user, store=store, product=product, status="pending")
                order.bundle_id = bundle.id
                order_ids.append(order.id)
            await s.commit()
            store_id = store.id
        results = await asyncio.wait_for(asyncio.gather(*[_pay(factory, store_id, o) for o in order_ids]), timeout=45)
        assert results == ["paid"] * 6
        async with factory() as s:
            rows = await s.execute(
                select(func.count(DestinationReservation.id))
                .select_from(Destination)
                .outerjoin(DestinationReservation, DestinationReservation.destination_id == Destination.id)
                .group_by(Destination.id)
            )
            assert sorted(n for (n,) in rows.all()) == expected
