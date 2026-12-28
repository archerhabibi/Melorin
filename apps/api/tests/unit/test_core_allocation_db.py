"""Core allocation against a real (SQLite) database: order-time group rules, provisioning-time selection,
bulk load queries and the admin rules around a product's default group."""

import types
import uuid

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import melorin.models  # noqa: F401  (registers every table)
from melorin.core.db import Base
from melorin.core.errors import AppError
from melorin.modules.admin.products import create_product, update_product
from melorin.modules.admin.bundles import update_bundle
from melorin.modules.admin.schemas import CreateProduct, ProductPatch, UpdateBundle
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.system import AuditEvent
from melorin.modules.panel_integrations.adapters.base import PanelError
from melorin.modules.catalog.allocation import bundle_candidates, eligible, resolve_allocation, resolve_order_group
from melorin.kernel.models.bundles import Bundle, BundleDestination, BundleProduct, StoreBundle
from melorin.kernel.models.vpn import Panel, Destination, VpnAccount


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    # Tables are created one by one: the bot_store_bindings model declares one index twice, which
    # makes Base.metadata.create_all fail on SQLite (pre-existing, unrelated to allocation).
    for table in Base.metadata.sorted_tables:
        try:
            async with engine.begin() as conn:
                await conn.run_sync(lambda sync_conn, t=table: t.create(sync_conn, checkfirst=True))
        except Exception:
            pass
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        s.engine_ref = engine
        yield s
    await engine.dispose()


async def make_group(s, *, mode="automatic", enabled=True, panels=(("P1", "healthy"),), destinations=(("S1", "P1", {}),), sales_limit=None):
    group = Bundle(name="G", selection_mode=mode, is_enabled=enabled, sales_limit=sales_limit)
    s.add(group)
    by_name = {}
    for name, health in panels:
        panel = Panel(name=name, kind="mock", base_url="http://x", is_enabled=True, health_status=health)
        s.add(panel)
        by_name[name] = panel
    await s.flush()
    order = [name for name, _ in panels]
    for sname, pname, kw in destinations:
        destination = Destination(id=uuid.uuid4(), name=sname, panel_id=by_name[pname].id, **kw)
        s.add(destination)
        await s.flush()  # the membership row references it
        s.add(BundleDestination(bundle_id=group.id, destination_id=destination.id, sort=order.index(pname)))
        by_name[sname] = destination
    await s.flush()
    return group, by_name


def make_product(group=None, code="10"):
    return Product(
        code=code,
        name="plan",
        duration_days=30,
        traffic_gb=10,
        main_price=1,
        reseller_price=1,
        default_bundle_id=group.id if group else None,
    )


async def sell(s, product, *groups):
    """Persist the product and make every given bundle sell it (what the admin does when filling a bundle)."""
    s.add(product)
    await s.flush()
    for g in groups:
        s.add(BundleProduct(bundle_id=g.id, product_id=product.id))
    await s.flush()
    return product


def order_for(group, *, kind="purchase", selected=None, store_id=None):
    return types.SimpleNamespace(
        id=uuid.uuid4(),
        destination_id=None,
        bundle_id=group.id if group else None,
        selected_destination_id=selected,
        store_id=store_id,
        kind=kind,
    )


# ---------------------------------------------------------------- order-time rule (every channel)


async def test_product_default_group_applies_when_order_names_none(session):
    group, _ = await make_group(session)
    product = await sell(session, make_product(group), group)
    assert await resolve_order_group(session, store_id=None, product=product) == (group.id, None)


async def test_explicit_group_wins_over_product_default(session):
    default, _ = await make_group(session)
    other, _ = await make_group(session, panels=(("P9", "healthy"),), destinations=(("S9", "P9", {}),))
    product = await sell(session, make_product(default), default, other)
    assert (await resolve_order_group(session, store_id=None, product=product, bundle_id=other.id))[0] == other.id


async def test_there_is_no_bundle_less_route(session):
    product = await sell(session, make_product(None))
    with pytest.raises(AppError) as e:
        await resolve_order_group(session, store_id=None, product=product, selected_destination_id=uuid.uuid4())
    assert e.value.code == "BUNDLE_REQUIRED"


async def test_bundle_that_does_not_sell_the_package_is_rejected(session):
    group, _ = await make_group(session)
    other, _ = await make_group(session, panels=(("P9", "healthy"),), destinations=(("S9", "P9", {}),))
    product = await sell(session, make_product(group), group)  # sold in `group` only
    with pytest.raises(AppError) as e:
        await resolve_order_group(session, store_id=None, product=product, bundle_id=other.id)
    assert e.value.code == "PRODUCT_NOT_IN_BUNDLE"


async def test_a_package_hidden_in_the_bundle_is_refused_before_payment(session):
    """Hiding it from the list alone did not stop an old bot button or a request that named it."""
    group, _ = await make_group(session)
    product = await sell(session, make_product(group), group)
    row = await session.scalar(select(BundleProduct).where(BundleProduct.bundle_id == group.id))
    row.is_listed = False
    await session.flush()
    for named in (group.id, None):  # named by the client, or reached through the product's default bundle
        with pytest.raises(AppError) as e:
            await resolve_order_group(session, store_id=None, product=product, bundle_id=named)
        assert e.value.code == "PRODUCT_NOT_IN_BUNDLE"


async def test_manual_default_group_is_rejected_before_payment(session):
    group, _ = await make_group(session, mode="manual", destinations=(("S1", "P1", {}), ("S2", "P1", {})))
    product = await sell(session, make_product(group), group)
    with pytest.raises(AppError) as e:  # two possible destinations and the customer chose none
        await resolve_order_group(session, store_id=None, product=product)
    assert e.value.code == "BUNDLE_UNAVAILABLE"


async def test_disabled_group_is_rejected_before_payment(session):
    group, _ = await make_group(session, enabled=False)
    with pytest.raises(AppError):
        await resolve_order_group(session, store_id=None, product=make_product(group))


async def test_full_group_is_rejected_before_payment(session):
    group, _ = await make_group(session, sales_limit=1)
    group.sold_count = 1
    await session.flush()
    with pytest.raises(AppError):
        await resolve_order_group(session, store_id=None, product=make_product(group))


async def test_store_that_lost_access_to_group_is_rejected(session):
    group, _ = await make_group(session)
    store_id = uuid.uuid4()
    session.add(StoreBundle(store_id=store_id, bundle_id=group.id, is_enabled=False))
    await session.flush()
    with pytest.raises(AppError):
        await resolve_order_group(session, store_id=store_id, product=make_product(group))


async def test_manual_bundle_requires_one_of_its_own_destinations(session):
    group, made = await make_group(session, mode="manual", destinations=(("S1", "P1", {}), ("S2", "P1", {})))
    foreign, other = await make_group(session, panels=(("P9", "healthy"),), destinations=(("S9", "P9", {}),))
    product = await sell(session, make_product(None), group, foreign)
    ok = await resolve_order_group(session, store_id=None, product=product, bundle_id=group.id, selected_destination_id=made["S2"].id)
    assert ok == (group.id, made["S2"].id)
    with pytest.raises(AppError) as e:  # two to choose from: the customer has to say which
        await resolve_order_group(session, store_id=None, product=product, bundle_id=group.id)
    assert e.value.code == "BUNDLE_UNAVAILABLE"
    with pytest.raises(AppError) as e:  # another bundle's destination cannot be smuggled in
        await resolve_order_group(session, store_id=None, product=product, bundle_id=group.id, selected_destination_id=other["S9"].id)
    assert e.value.code == "DESTINATION_NOT_IN_BUNDLE"


async def test_manual_bundle_with_one_usable_destination_needs_no_choice(session):
    group, made = await make_group(session, mode="manual", destinations=(("S1", "P1", {}), ("S2", "P1", dict(capacity=0))))
    product = await sell(session, make_product(None), group)
    assert await resolve_order_group(session, store_id=None, product=product, bundle_id=group.id) == (group.id, made["S1"].id)
    with pytest.raises(AppError) as e:
        await resolve_order_group(session, store_id=None, product=product, bundle_id=group.id, selected_destination_id=made["S2"].id)
    assert e.value.code == "DESTINATION_UNAVAILABLE"


@pytest.mark.parametrize("mode", ["automatic", "manual"])
@pytest.mark.parametrize(
    "destination_kw",
    [dict(capacity=0), dict(is_enabled=False), dict(sellable=False), dict(remote_state="missing")],
)
async def test_a_bundle_with_no_usable_destination_is_refused_before_payment(session, mode, destination_kw):
    group, _ = await make_group(session, mode=mode, destinations=(("S1", "P1", destination_kw),))
    product = await sell(session, make_product(None), group)
    with pytest.raises(AppError) as e:
        await resolve_order_group(session, store_id=None, product=product, bundle_id=group.id)
    assert e.value.code == "BUNDLE_UNAVAILABLE" and e.value.status == 409


async def test_a_bundle_without_any_destination_is_refused_before_payment(session):
    group, _ = await make_group(session, destinations=())
    product = await sell(session, make_product(None), group)
    with pytest.raises(AppError) as e:
        await resolve_order_group(session, store_id=None, product=product, bundle_id=group.id)
    assert e.value.code == "BUNDLE_UNAVAILABLE"


async def test_a_destination_shared_by_bundles_is_counted_once_and_switched_off_per_bundle(session):
    group, made = await make_group(session, destinations=(("S1", "P1", dict(capacity=1)),))
    second = Bundle(name="second", selection_mode="automatic", is_enabled=True)
    session.add(second)
    await session.flush()
    link = BundleDestination(bundle_id=second.id, destination_id=made["S1"].id)
    session.add(link)
    await session.flush()
    for bundle in (group, second):
        assert [c.active_on_destination for c in await bundle_candidates(session, bundle.id)] == [0]
    session.add(
        VpnAccount(
            username="one",
            user_id=uuid.uuid4(),
            store_id=uuid.uuid4(),
            order_id=uuid.uuid4(),
            product_id=uuid.uuid4(),
            destination_id=made["S1"].id,
            panel_id=made["P1"].id,
            status="active",
        )
    )
    await session.flush()
    for bundle in (group, second):
        assert [c.active_on_destination for c in await bundle_candidates(session, bundle.id)] == [1]
        assert eligible(await bundle_candidates(session, bundle.id)) == []
    made["S1"].capacity = 2
    link.is_enabled = False
    await session.flush()
    assert len(eligible(await bundle_candidates(session, group.id))) == 1
    assert eligible(await bundle_candidates(session, second.id)) == []


# ---------------------------------------------------------------- provisioning-time selection


@pytest.mark.parametrize(
    "destination_kw, kind, fragment",
    [
        (dict(capacity=0), "purchase", "ظرفیت"),
        (dict(allow_test=False), "test", "تست"),
        (dict(is_enabled=False), "purchase", "غیرفعال"),
    ],
)
async def test_group_routing_applies_the_same_eligibility_as_direct_routing(session, destination_kw, kind, fragment):
    group, _ = await make_group(session, destinations=(("S1", "P1", destination_kw),))
    with pytest.raises(PanelError) as e:
        await resolve_allocation(session, order_for(group, kind=kind), make_product(group))
    assert fragment in e.value.message and "S1" in e.value.message


async def test_group_routing_skips_ineligible_server_and_uses_the_next_one(session):
    group, _ = await make_group(session, destinations=(("S1", "P1", dict(is_enabled=False)), ("S2", "P1", dict())))
    destination, panel, g = await resolve_allocation(session, order_for(group), make_product(group))
    assert (destination.name, panel.name, g.id) == ("S2", "P1", group.id)


async def test_group_with_unhealthy_panel_explains_why(session):
    group, _ = await make_group(session, panels=(("P1", "unknown"),))
    with pytest.raises(PanelError) as e:
        await resolve_allocation(session, order_for(group), make_product(group))
    assert "پنل سالم نیست" in e.value.message


async def test_provisioning_rechecks_group_state_changed_after_checkout(session):
    group, _ = await make_group(session)
    order = order_for(group)
    group.is_enabled = False
    await session.flush()
    with pytest.raises(PanelError):
        await resolve_allocation(session, order, make_product(group))


async def test_provisioning_refuses_an_order_without_a_bundle(session):
    await make_group(session, destinations=(("S1", "P1", {}),))
    with pytest.raises(PanelError) as e:
        await resolve_allocation(session, order_for(None), make_product(None))
    assert "بسته" in e.value.message


async def test_load_figures_cost_a_constant_number_of_queries(session):
    counter = {"n": 0}
    event.listen(session.engine_ref.sync_engine, "before_cursor_execute", lambda *a, **k: counter.__setitem__("n", counter["n"] + 1))

    async def cost(n_servers):
        group, _ = await make_group(session, destinations=[(f"S{n_servers}-{i}", "P1", {}) for i in range(n_servers)])
        counter["n"] = 0
        await resolve_allocation(session, order_for(group), make_product(group))
        return counter["n"]

    small, large = await cost(2), await cost(20)
    assert small == large


# ---------------------------------------------------------------- admin rules for the default group


class _Admin:
    id = uuid.uuid4()


async def _persist(session, *objs):
    session.add_all(objs)
    await session.flush()


async def test_setting_default_group_writes_a_json_safe_audit_row(session):
    group, _ = await make_group(session)
    product = make_product(None)
    await _persist(session, product)
    out = await update_product(product.id, ProductPatch(default_bundle_id=group.id), _Admin(), session)
    assert out.default_bundle_id == group.id
    audit_rows = (await session.scalars(select(AuditEvent).where(AuditEvent.action == "product.updated"))).all()
    assert audit_rows and audit_rows[0].data["after"]["default_bundle_id"] == str(group.id)


async def test_default_group_must_be_automatic_and_enabled(session):
    manual, _ = await make_group(session, mode="manual")
    off, _ = await make_group(session, enabled=False, panels=(("P2", "healthy"),), destinations=(("S2", "P2", {}),))
    product = make_product(None)
    await _persist(session, product)
    for bad, code in ((manual, "DEFAULT_GROUP_MANUAL"), (off, "DEFAULT_GROUP_DISABLED")):
        with pytest.raises(AppError) as e:
            await update_product(product.id, ProductPatch(default_bundle_id=bad.id), _Admin(), session)
        assert e.value.code == code


async def test_default_group_can_be_cleared_with_explicit_null(session):
    group, _ = await make_group(session)
    product = make_product(group)
    await _persist(session, product)
    out = await update_product(product.id, ProductPatch(default_bundle_id=None), _Admin(), session)
    assert out.default_bundle_id is None


async def test_create_product_accepts_and_returns_default_group(session):
    group, _ = await make_group(session)
    body = CreateProduct(
        code="new-1", name="plan", duration_days=30, traffic_gb=10, main_price=1, reseller_price=1, default_bundle_id=group.id
    )
    out = await create_product(body, _Admin(), session)
    assert out.default_bundle_id == group.id


async def test_group_used_as_a_default_cannot_become_manual(session):
    group, _ = await make_group(session)
    await _persist(session, make_product(group))
    with pytest.raises(AppError) as e:
        await update_bundle(group.id, UpdateBundle(selection_mode="manual"), _Admin(), session)
    assert e.value.code == "DEFAULT_GROUP_IN_USE"


async def test_a_bundle_is_switched_on_only_with_a_package_and_a_real_destination(session):
    group, made = await make_group(session, enabled=False, destinations=(("S1", "P1", {}),))
    group_id, destination_id = group.id, made["S1"].id
    await session.commit()  # the refused calls below are rolled back, as the request session would
    with pytest.raises(AppError) as e:  # nothing to sell yet
        await update_bundle(group_id, UpdateBundle(is_enabled=True), _Admin(), session)
    assert (e.value.code, e.value.status) == ("BUNDLE_NOT_READY", 409)
    await session.rollback()
    await sell(session, make_product(None), await session.get(Bundle, group_id))
    (await session.get(Destination, destination_id)).remote_state = "missing"  # the panel no longer has the group
    await session.commit()
    with pytest.raises(AppError) as e:
        await update_bundle(group_id, UpdateBundle(is_enabled=True), _Admin(), session)
    assert e.value.code == "BUNDLE_NOT_READY"
    await session.rollback()
    assert (await session.get(Bundle, group_id)).is_enabled is False
    (await session.get(Destination, destination_id)).remote_state = "present"
    await session.commit()
    out = await update_bundle(group_id, UpdateBundle(is_enabled=True), _Admin(), session)
    assert out["is_enabled"] is True
