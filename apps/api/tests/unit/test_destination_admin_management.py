import types
import uuid

import pytest

import melorin.models  # noqa: F401  (registers every table so FKs resolve)
from melorin.core import db
from melorin.core.errors import AppError
from melorin.modules.admin import panels as admin_panels
from melorin.modules.admin.schemas import CreateDestination, PanelState, UpdateDestination
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.system import AuditEvent
from melorin.kernel.models.vpn import Destination, DestinationReservation, Panel, VpnAccount

ADMIN = types.SimpleNamespace(id=uuid.uuid4())


@pytest.fixture
async def session(tmp_path):
    db.configure(f"sqlite+aiosqlite:///{tmp_path}/destinations.db")
    async with db.engine().begin() as conn:
        tables = [m.__table__ for m in (Panel, Destination, DestinationReservation, VpnAccount, Product, AuditEvent)]
        await conn.run_sync(lambda c: db.Base.metadata.create_all(c, tables=tables))
    async with db.session_factory()() as s:
        yield s
    await db.engine().dispose()


async def _panel(session, name="P1"):
    p = Panel(name=name, kind="mock", base_url="https://p.example.com", config={})
    session.add(p)
    await session.flush()
    return p


async def _product(session, code):
    session.add(Product(code=code, name=code, duration_days=30, traffic_gb=10, main_price=1, reseller_price=1, currency="IRT"))
    await session.flush()


async def _account(session, destination_id, panel_id, status):
    n = str(uuid.uuid4())[:8]
    session.add(
        VpnAccount(
            username=f"u{n}",
            user_id=uuid.uuid4(),
            store_id=uuid.uuid4(),
            order_id=uuid.uuid4(),
            product_id=uuid.uuid4(),
            destination_id=destination_id,
            panel_id=panel_id,
            status=status,
        )
    )
    await session.flush()


async def _server(session, panel, **over):
    body = dict(name="DE-1", panel_id=panel.id, capacity=10)
    body.update(over)
    out = await admin_panels.create_destination(CreateDestination(**body), ADMIN, session)
    return out["id"]


async def test_list_includes_panel_name_and_account_counts(session):
    p = await _panel(session)
    sid = await _server(session, p)
    other = await _server(session, p, name="DE-2")
    listed = {x.id: x for x in await admin_panels.destinations(ADMIN, session)}
    assert listed[sid].panel_name == "P1" and (listed[sid].active_accounts, listed[sid].total_accounts, listed[sid].is_enabled) == (
        0,
        0,
        True,
    )
    await _account(session, sid, p.id, "active")
    await _account(session, sid, p.id, "active")
    await _account(session, sid, p.id, "expired")
    await session.commit()
    listed = {x.id: x for x in await admin_panels.destinations(ADMIN, session)}
    assert (listed[sid].active_accounts, listed[sid].total_accounts) == (2, 3)
    assert (listed[other].active_accounts, listed[other].total_accounts) == (0, 0)


async def test_update_is_partial_and_audited(session):
    p = await _panel(session)
    sid = await _server(session, p, location="DE")
    out = await admin_panels.update_destination(sid, UpdateDestination(capacity=50), ADMIN, session)
    assert out.capacity == 50 and out.name == "DE-1" and out.location == "DE"  # untouched fields stay
    out = await admin_panels.update_destination(sid, UpdateDestination(location=None, allow_test=False), ADMIN, session)
    assert out.location is None and out.allow_test is False
    from sqlalchemy import select

    events = (await session.scalars(select(AuditEvent).where(AuditEvent.action == "destination.updated"))).all()
    assert len(events) == 2 and events[0].data["changed"] == ["capacity"]


async def test_update_noop_writes_no_audit_event(session):
    p = await _panel(session)
    sid = await _server(session, p)
    await admin_panels.update_destination(sid, UpdateDestination(name="DE-1"), ADMIN, session)
    from sqlalchemy import select

    assert (await session.scalars(select(AuditEvent).where(AuditEvent.action == "destination.updated"))).all() == []


async def test_update_rejects_null_required_fields_and_blank_name(session):
    p = await _panel(session)
    sid = await _server(session, p)
    for body in (
        UpdateDestination.model_validate({"name": None}),
        UpdateDestination.model_validate({"capacity": None}),
        UpdateDestination(name="   "),
    ):
        with pytest.raises(AppError) as e:
            await admin_panels.update_destination(sid, body, ADMIN, session)
        assert e.value.status == 422


async def test_server_api_has_no_product_codes_field(session):
    from melorin.modules.admin.schemas import DestinationOut

    for model in (CreateDestination, UpdateDestination, DestinationOut):
        assert "product_codes" not in model.model_fields


async def test_moving_server_to_other_panel_is_blocked_once_it_has_accounts(session):
    p1, p2 = await _panel(session, "P1"), await _panel(session, "P2")
    sid = await _server(session, p1)
    out = await admin_panels.update_destination(sid, UpdateDestination(panel_id=p2.id), ADMIN, session)  # no accounts yet: allowed
    assert out.panel_id == p2.id and out.panel_name == "P2"
    with pytest.raises(AppError) as e:
        await admin_panels.update_destination(sid, UpdateDestination(panel_id=uuid.uuid4()), ADMIN, session)
    assert e.value.status == 404  # unknown panel
    await _account(session, sid, p2.id, "expired")
    await session.commit()
    with pytest.raises(AppError) as e:
        await admin_panels.update_destination(sid, UpdateDestination(panel_id=p1.id), ADMIN, session)
    assert e.value.code == "DESTINATION_HAS_ACCOUNTS" and e.value.status == 409
    out = await admin_panels.update_destination(
        sid, UpdateDestination(panel_id=p2.id, capacity=7), ADMIN, session
    )  # same panel: not a move
    assert out.capacity == 7


async def test_unknown_server_is_404(session):
    with pytest.raises(AppError) as e:
        await admin_panels.update_destination(uuid.uuid4(), UpdateDestination(capacity=5), ADMIN, session)
    assert e.value.status == 404
    with pytest.raises(AppError):
        await admin_panels.set_destination_state(uuid.uuid4(), PanelState(is_enabled=False), ADMIN, session)


async def test_server_enable_disable_is_idempotent_and_reflected_in_list(session):
    p = await _panel(session)
    sid = await _server(session, p)
    assert (await admin_panels.set_destination_state(sid, PanelState(is_enabled=False), ADMIN, session))["is_enabled"] is False
    assert (await admin_panels.set_destination_state(sid, PanelState(is_enabled=False), ADMIN, session))["is_enabled"] is False
    assert [x.is_enabled for x in await admin_panels.destinations(ADMIN, session)] == [False]
    from sqlalchemy import select

    assert len((await session.scalars(select(AuditEvent).where(AuditEvent.action == "destination.disabled"))).all()) == 1
    assert (await session.get(Destination, sid)).is_enabled is False


async def test_one_panel_object_can_only_be_registered_once(session):
    panel = Panel(name="PG", kind="pasarguard", base_url="https://pg.example.com", config={"group_ids": [1]})
    session.add(panel)
    await session.flush()
    first = await _server(session, panel, name="VIP1", target={"group_ids": [1]})
    with pytest.raises(AppError) as exc:
        await _server(session, panel, name="VIP1 again", target={"group_ids": ["1"]})
    assert exc.value.code == "DESTINATION_EXISTS" and exc.value.status == 409
    other = await _server(session, panel, name="VIP2", target={"group_ids": [2]})
    with pytest.raises(AppError) as exc:
        await admin_panels.update_destination(other, UpdateDestination(target={"group_ids": [1]}), ADMIN, session)
    assert exc.value.code == "DESTINATION_EXISTS"
    row = await session.get(Destination, first)
    assert (row.target_type, row.remote_target_id) == ("group", "1")
    row.remote_name, row.remote_usage = "old name", 7
    await session.commit()
    out = await admin_panels.update_destination(first, UpdateDestination(target={"group_ids": [3]}), ADMIN, session)
    assert (out.target_type, out.remote_target_id) == ("group", "3")
    row = await session.get(Destination, first)
    assert row.remote_name is None and row.remote_usage is None


@pytest.mark.parametrize("occupant", ["account", "held"])
async def test_the_panel_object_cannot_change_under_accounts_or_held_places(session, occupant):
    panel = Panel(name="PG", kind="pasarguard", base_url="https://pg.example.com", config={"group_ids": [1]})
    session.add(panel)
    await session.flush()
    sid = await _server(session, panel, name="VIP1", target={"group_ids": [1]})
    if occupant == "account":
        await _account(session, sid, panel.id, "expired")
    else:
        session.add(DestinationReservation(order_id=uuid.uuid4(), destination_id=sid, bundle_id=uuid.uuid4()))
    await session.commit()
    with pytest.raises(AppError) as exc:
        await admin_panels.update_destination(sid, UpdateDestination(target={"group_ids": [2]}), ADMIN, session)
    assert (exc.value.status, exc.value.code) == (409, "DESTINATION_HAS_ACCOUNTS")
    await session.rollback()
    out = await admin_panels.update_destination(sid, UpdateDestination(capacity=20), ADMIN, session)  # the rest stays editable
    assert out.capacity == 20 and out.target == {"group_ids": [1]}


async def test_an_old_destination_stays_editable_but_cannot_be_set_to_inherit_again(session):
    panel = Panel(name="PG", kind="pasarguard", base_url="https://pg.example.com", config={"group_ids": [1]})
    session.add(panel)
    await session.flush()
    old = Destination(name="old", panel_id=panel.id, capacity=10)
    session.add(old)
    await session.commit()
    assert (await admin_panels.update_destination(old.id, UpdateDestination(name="old DE"), ADMIN, session)).name == "old DE"
    out = await admin_panels.update_destination(old.id, UpdateDestination(target={"group_ids": [5]}), ADMIN, session)
    assert (out.target_type, out.remote_target_id) == ("group", "5")
    with pytest.raises(AppError) as exc:
        await admin_panels.update_destination(old.id, UpdateDestination(target=None), ADMIN, session)
    assert exc.value.code == "TARGET_REQUIRED"
