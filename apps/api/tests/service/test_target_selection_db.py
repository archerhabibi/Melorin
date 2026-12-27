"""Auto target selection on a real (SQLite) schema: even spread, pinning on retry, renewal never allocates, placement, migration 0039."""

import datetime as dt
import importlib.util
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from _db import open_session
from melorin.kernel.models.bundles import Bundle, BundleDestination, BundleProduct
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.stores import Store
from melorin.kernel.models.vpn import Panel, Destination, VpnAccount
from melorin.modules.catalog.allocation import consume_place, resolve_allocation
from melorin.modules.orders import provisioning as vpn
from melorin.modules.panel_integrations.adapters.base import PanelError
from test_provisioning_db import ScriptedPanel, _world, panel_factory  # noqa: F401,F811

ROOT = Path(__file__).resolve().parents[2]


async def _pool(s, *, targets=4, balancing="round_robin", capacity=500):
    group = Bundle(name="G", selection_mode="automatic", is_enabled=True, balancing=balancing)
    panel = Panel(name="P1", kind="pasarguard", base_url="http://x", is_enabled=True, health_status="healthy", config={"group_ids": [1]})
    s.add_all([group, panel])
    await s.flush()
    destinations = []
    for i in range(targets):
        srv = Destination(
            id=uuid.uuid4(),
            name=f"G{i}",
            panel_id=panel.id,
            capacity=capacity,
            target={"group_ids": [10 + i]},
            target_type="group",
            remote_target_id=str(10 + i),
            capacity_source="melorin",  # these tests are about the rotation over Melorin's own accounts, not the panel's count
        )
        s.add(srv)
        await s.flush()  # the membership row references it
        s.add(BundleDestination(bundle_id=group.id, destination_id=srv.id, sort=0))
        destinations.append(srv)
    product = Product(code="10", name="p", duration_days=30, traffic_gb=10, main_price=1, reseller_price=1, default_bundle_id=group.id)
    s.add(product)
    await s.flush()
    s.add(BundleProduct(bundle_id=group.id, product_id=product.id))
    await s.flush()
    return group, panel, destinations, product


async def _order(s, group, product):
    """A real order of ``group``: the place reserved for it has a foreign key to it (PostgreSQL checks it, SQLite does not)."""
    from _db import make_order, make_store, make_user

    store = await s.scalar(select(Store).limit(1)) or await make_store(s)
    user = await s.scalar(select(User).limit(1)) or await make_user(s)
    order = await make_order(s, user=user, store=store, product=product, total=1, status="paid")
    order.bundle_id = group.id
    await s.flush()
    return order


async def _sell(s, group, product, n):
    """n new sales; every one becomes an ACTIVE account so load counts move like in production."""
    from _db import make_order, make_store, make_user

    store, user = await make_store(s), await make_user(s)
    host = await make_order(s, user=user, store=store, product=product, total=1, status="paid", number="HOST")
    picked = []
    for _ in range(n):
        destination, panel, _g = await resolve_allocation(s, await _order(s, group, product), product)
        s.add(
            VpnAccount(
                user_id=user.id,
                store_id=store.id,
                order_id=host.id,
                product_id=product.id,
                username=f"u{uuid.uuid4().hex[:10]}",
                destination_id=destination.id,
                panel_id=panel.id,
                status="active",
            )
        )
        picked.append(destination.id)
        await s.flush()
    return picked


async def test_100_new_sales_spread_over_4_destinations_within_one_of_each_other():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s)
        picked = await _sell(s, group, product, 100)
        counts = [picked.count(x.id) for x in destinations]
        assert max(counts) - min(counts) <= 1 and sum(counts) == 100


async def test_least_fill_follows_the_ratio_not_the_turn():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s, balancing="least_fill")
        destinations[0].capacity = 1000  # same load, bigger destination = emptier ratio
        for srv in destinations[1:]:
            srv.capacity = 100
        await s.flush()
        picked = await _sell(s, group, product, 40)
        counts = {x.id: picked.count(x.id) for x in destinations}
        assert counts[destinations[0].id] > counts[destinations[1].id]


async def _sell_one(s, group, product) -> uuid.UUID:
    """One sale the way production ends it: the place is held, the account is made, the hold is consumed."""
    order = await _order(s, group, product)
    destination, panel, _g = await resolve_allocation(s, order, product)
    s.add(
        VpnAccount(
            user_id=order.user_id,
            store_id=order.store_id,
            order_id=order.id,
            product_id=product.id,
            username=f"u{uuid.uuid4().hex[:10]}",
            destination_id=destination.id,
            panel_id=panel.id,
            status="active",
        )
    )
    await s.flush()
    await consume_place(s, order.id)
    await s.flush()
    return destination.id


async def test_least_active_levels_the_destinations_by_accounts_in_service():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s, targets=3, balancing="least_active")
        a, b, c = destinations
        for d, live, total in ((a, 4, 4), (b, 1, 9), (c, 2, 2)):  # b has many ended users, few in service
            d.capacity_source, d.remote_usage, d.remote_active, d.remote_usage_at = "panel", total, live, dt.datetime.now(dt.UTC)
        await s.flush()
        picked = [await _sell_one(s, group, product) for _ in range(8)]
        names = {d.id: d.name for d in destinations}
        assert names[picked[0]] == b.name  # fewest in service, although it holds the most users
        counts = {d.name: picked.count(d.id) for d in destinations}
        assert counts == {a.name: 1, b.name: 4, c.name: 3}  # 4+1 = 1+4 = 2+3: level
        assert [names[x] for x in picked[:3]].count(a.name) == 0  # the busiest waits until the others reach it


async def test_least_active_counts_a_paid_place_before_its_account_exists():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s, targets=3, balancing="least_active")
        picked = [(await resolve_allocation(s, await _order(s, group, product), product))[0].id for _ in range(3)]
        assert sorted(picked) == sorted(d.id for d in destinations)  # three waiting orders, three destinations


async def test_round_robin_without_account_rows_still_rotates():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s)
        picked = []
        for _ in range(8):
            destination, _panel, _g = await resolve_allocation(s, await _order(s, group, product), product)
            picked.append(destination.id)
        assert [picked.count(x.id) for x in destinations] == [2, 2, 2, 2]
        assert picked[:4] == picked[4:]  # the same cycle repeats


async def test_a_retry_reuses_the_pinned_destination_and_does_not_spend_a_turn():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s)
        order = await _order(s, group, product)
        first, _panel, _g = await resolve_allocation(s, order, product)
        stamp = first.last_assigned_at
        assert order.destination_id == first.id
        for _ in range(3):
            again, _panel, _g = await resolve_allocation(s, order, product)
            assert again.id == first.id
        assert first.last_assigned_at == stamp
        nxt, _panel, _g = await resolve_allocation(s, await _order(s, group, product), product)
        assert nxt.id != first.id  # the retries did not waste the turn: the next order moves on


async def test_a_full_or_disabled_destination_leaves_the_rotation():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s)
        destinations[0].capacity = 0
        destinations[1].is_enabled = False
        await s.flush()
        picked = {(await resolve_allocation(s, await _order(s, group, product), product))[0].id for _ in range(6)}
        assert picked == {destinations[2].id, destinations[3].id}


async def test_fill_first_sticks_to_the_first_destination_until_it_is_full():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s, balancing="fill_first")
        picked = {(await resolve_allocation(s, await _order(s, group, product), product))[0].id for _ in range(5)}
        assert len(picked) == 1
        for srv in destinations:
            await s.refresh(srv)


async def test_no_destination_available_is_a_clear_error():
    async with open_session() as s:
        group, _p, destinations, product = await _pool(s, targets=2)
        for srv in destinations:
            srv.is_enabled = False
        await s.flush()
        with pytest.raises(PanelError) as exc:
            await resolve_allocation(s, await _order(s, group, product), product)
        assert "no healthy compatible destination" in exc.value.message


async def test_three_renewals_stay_on_the_original_destination_and_never_allocate(panel_factory, monkeypatch):  # noqa: F811
    async with open_session() as s:
        w = await _world(s)
        other = Destination(id=uuid.uuid4(), name="C", panel_id=w["panel"].id)  # an empty destination a new sale would prefer
        s.add(other)
        await s.flush()  # the membership row references it
        s.add(BundleDestination(bundle_id=w["order"].bundle_id, destination_id=other.id, sort=1))
        await s.commit()
        panel_factory(ScriptedPanel())
        await vpn.provision_order(s, w["order"].id)
        first = await s.get(Order, w["order"].id)
        acc = await s.get(VpnAccount, first.vpn_account_id)
        home, stamp = acc.destination_id, (await s.get(Destination, acc.destination_id)).last_assigned_at
        assert acc.placement and acc.placement["destination"]["id"] == str(home) and acc.placement["selected_by"] == "automatic"
        snapshot = dict(acc.placement)

        async def boom(*a, **k):
            raise AssertionError("a renewal must never allocate")

        monkeypatch.setattr(vpn, "resolve_allocation", boom)
        from _db import make_order

        for n in range(3):
            r = await make_order(s, user=w["user"], store=w["store"], product=w["product"], total=2_000, status="paid", number=f"R{n}")
            r.kind, r.vpn_account_id = "renewal", acc.id
            acc.sold_expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=3)
            await s.commit()
            assert await vpn.provision_order(s, r.id) == "completed", r.last_error
            await s.refresh(acc)
            assert acc.destination_id == home and r.destination_id is None
        assert (await s.get(Destination, home)).last_assigned_at == stamp
        assert acc.placement == snapshot  # written once at creation, never by a renewal


async def test_a_renewal_of_an_account_without_a_server_goes_to_review_instead_of_allocating(panel_factory, monkeypatch):  # noqa: F811
    async with open_session() as s:
        w = await _world(s)
        panel_factory(ScriptedPanel())
        await vpn.provision_order(s, w["order"].id)
        acc = await s.get(VpnAccount, (await s.get(Order, w["order"].id)).vpn_account_id)
        acc.destination_id = None

        async def boom(*a, **k):
            raise AssertionError("a renewal must never allocate")

        monkeypatch.setattr(vpn, "resolve_allocation", boom)
        from _db import make_order

        r = await make_order(s, user=w["user"], store=w["store"], product=w["product"], total=2_000, status="paid", number="RX")
        r.kind, r.vpn_account_id = "renewal", acc.id
        await s.commit()
        assert await vpn.provision_order(s, r.id) == "needs_review"
        await s.refresh(r)
        assert r.needs_review is True


async def test_new_account_is_created_with_its_servers_target_and_records_the_placement(monkeypatch):
    async with open_session() as s:
        w = await _world(s)
        w["panel"].kind, w["panel"].config = "pasarguard", {"group_ids": [1]}
        w["destination"].target = {"group_ids": [7]}
        w["destination"].target_type, w["destination"].remote_target_id = "group", "7"
        await s.commit()
        seen = {}
        panel = ScriptedPanel()

        def fake_build(p, destination=None):
            seen["destination"] = destination
            return panel

        monkeypatch.setattr(vpn, "build_adapter", fake_build)
        await vpn.provision_order(s, w["order"].id)
        acc = await s.scalar(select(VpnAccount))
        assert seen["destination"] is not None and seen["destination"].id == w["destination"].id
        assert acc.placement["target"] == {"group_ids": [7]}
        assert acc.placement["panel"]["kind"] == "pasarguard" and acc.placement["remote_ref"] == acc.panel_ref
        assert "password" not in str(acc.placement).lower() and "token" not in str(acc.placement).lower()


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "alembic/versions" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
