"""Destination (target) rules, merge over the panel config, and the admin endpoints that use them."""

import types
import uuid

import pytest
from sqlalchemy import select

import melorin.models  # noqa: F401  (registers every table)
from melorin.core import db
from melorin.core.errors import AppError
from melorin.kernel.models.system import AuditEvent
from melorin.kernel.models.vpn import Panel, Destination
from melorin.modules.admin import panels as admin_panels
from melorin.modules.admin import targets as admin_targets
from melorin.modules.admin.schemas import CreateDestination
from melorin.modules.panel_integrations.targets import (
    capacity_label,
    effective_destination,
    identity_of,
    merge_config,
    normalize_target,
    validate_target,
)

ADMIN = types.SimpleNamespace(id=uuid.uuid4())


# ---------------------------------------------------------------- pure rules


@pytest.mark.parametrize(
    "kind,target,ok",
    [
        ("pasarguard", {"group_ids": [2, 3]}, True),
        ("pasarguard", {"user_template_id": 5}, True),
        ("pasarguard", {"user_template_id": 5, "limits_from": "template"}, True),
        ("pasarguard", {"group_ids": [2], "user_template_id": 5}, False),  # exactly one of the two
        ("pasarguard", {"group_ids": []}, False),
        ("pasarguard", {"group_ids": [0]}, False),
        ("pasarguard", {"group_ids": [2], "limits_from": "product"}, False),  # limits_from only with a template
        ("pasarguard", {"inbound_ids": [1]}, False),
        ("sanaei", {"inbound_ids": [4, 5]}, True),
        ("sanaei", {"inbound_ids": []}, False),
        ("sanaei", {"group_ids": [1]}, False),
        ("mock", {"group_ids": [1]}, False),
        ("pasarguard", None, True),  # inherit
        ("sanaei", {}, True),
    ],
)
def test_target_validation_matrix(kind, target, ok):
    assert (validate_target(kind, normalize_target(target)) == []) is ok


def test_legacy_sanaei_accepts_exactly_one_inbound():
    assert validate_target("sanaei", {"inbound_ids": [4]}, api_style="legacy") == []
    assert validate_target("sanaei", {"inbound_ids": [4, 5]}, api_style="legacy")


def test_normalize_makes_ints_and_drops_duplicates_and_empty_means_inherit():
    assert normalize_target({"group_ids": ["2", 2, 3]}) == {"group_ids": [2, 3]}
    assert normalize_target({}) is None and normalize_target(None) is None


def test_target_replaces_every_destination_key_of_the_panel_config_but_keeps_the_rest():
    panel = {"user_template_id": 9, "limits_from": "template", "sub_base_url": "https://s", "verify_tls": True}
    merged = merge_config(panel, {"group_ids": [3]})
    assert merged == {"group_ids": [3], "sub_base_url": "https://s", "verify_tls": True}
    assert merge_config(panel, None) == panel  # no target: the panel config as it was
    assert panel["user_template_id"] == 9  # the input is never mutated


def test_effective_destination_exposes_destination_keys_only():
    cfg = {"group_ids": [1], "sub_base_url": "https://s", "password": "x"}
    assert effective_destination("pasarguard", cfg, {"group_ids": [7]}) == {"group_ids": [7]}
    assert effective_destination("pasarguard", cfg, None) == {"group_ids": [1]}


def test_capacity_label_follows_the_target_kind():
    assert capacity_label("pasarguard", {"group_ids": [1]}) == "ظرفیت گروه"
    assert capacity_label("pasarguard", {"user_template_id": 1}) == "ظرفیت تمپلیت"
    assert capacity_label("sanaei", {"inbound_ids": [1]}) == "ظرفیت اینباند"
    assert capacity_label("sanaei", None) == "ظرفیت مقصد"


# ---------------------------------------------------------------- admin endpoints


@pytest.fixture
async def session(tmp_path):
    db.configure(f"sqlite+aiosqlite:///{tmp_path}/targets.db")
    async with db.engine().begin() as conn:
        await conn.run_sync(lambda c: db.Base.metadata.create_all(c, tables=[Panel.__table__, Destination.__table__, AuditEvent.__table__]))
    async with db.session_factory()() as s:
        yield s
    await db.engine().dispose()


async def _panel(s, kind="pasarguard", config=None):
    p = Panel(name="main", kind=kind, base_url="http://x", is_enabled=True, health_status="healthy", config=config or {"group_ids": [2]})
    s.add(p)
    await s.commit()
    return p


@pytest.fixture
def no_panel_listing(monkeypatch):
    async def none(_panel):
        return None

    monkeypatch.setattr(admin_targets, "fetch_listing", none)
    monkeypatch.setattr(admin_panels, "fetch_listing", none, raising=False)


async def test_an_invalid_target_is_refused_with_422_and_nothing_is_stored(session, no_panel_listing):
    p = await _panel(session)
    body = CreateDestination(name="DE-1", panel_id=p.id, capacity=50, target={"group_ids": [1], "user_template_id": 2})
    with pytest.raises(AppError) as exc:
        await admin_panels.create_destination(body, ADMIN, session)
    assert exc.value.status == 422 and exc.value.code == "INVALID_TARGET"
    assert (await session.scalars(select(Destination))).all() == []


async def test_a_valid_target_is_stored_normalised(session, no_panel_listing):
    p = await _panel(session)
    await admin_panels.create_destination(
        CreateDestination(name="DE-1", panel_id=p.id, capacity=50, target={"group_ids": ["3", 3]}), ADMIN, session
    )
    s = (await session.scalars(select(Destination))).one()
    assert s.target == {"group_ids": [3]} and s.last_assigned_at is None
    assert (s.target_type, s.remote_target_id) == ("group", "3")


@pytest.mark.parametrize(
    "kind,target,code",
    [
        ("pasarguard", None, "TARGET_REQUIRED"),  # inheriting the panel's groups is no longer a destination
        ("pasarguard", {}, "TARGET_REQUIRED"),
        ("pasarguard", {"group_ids": [3, 4]}, "TARGET_NOT_SINGLE"),
        ("sanaei", None, "TARGET_REQUIRED"),
        ("sanaei", {"inbound_ids": [4, 5]}, "TARGET_NOT_SINGLE"),
    ],
)
async def test_a_new_destination_names_exactly_one_panel_object(session, no_panel_listing, kind, target, code):
    p = await _panel(session, kind=kind)
    with pytest.raises(AppError) as exc:
        await admin_panels.create_destination(CreateDestination(name="DE-1", panel_id=p.id, capacity=50, target=target), ADMIN, session)
    assert (exc.value.status, exc.value.code) == (422, code)
    assert (await session.scalars(select(Destination))).all() == []


async def test_wizard_creates_one_destination_per_group_skips_existing_and_uses_default_capacity(session, monkeypatch):
    p = await _panel(session)

    async def listing(_panel):
        return {"kind": "pasarguard", "groups": [{"id": i, "name": f"g{i}", "disabled": False} for i in range(1, 25)], "templates": []}

    async def live(_panel, ids):
        return {}

    monkeypatch.setattr(admin_targets, "fetch_listing", listing)
    monkeypatch.setattr(admin_targets, "fetch_live_users", live)
    body = admin_targets.DestinationsFromTargets(kind="group", ids=[1, 2, 3])
    out = await admin_targets.create_destinations_from_targets(p.id, body, ADMIN, session)
    assert [c["target"] for c in out["created"]] == [{"group_ids": [1]}, {"group_ids": [2]}, {"group_ids": [3]}]
    rows = (await session.scalars(select(Destination))).all()
    assert {s.capacity for s in rows} == {admin_targets.DEFAULT_CAPACITY}
    again = await admin_targets.create_destinations_from_targets(
        p.id, admin_targets.DestinationsFromTargets(kind="group", ids=[3, 4]), ADMIN, session
    )
    assert len(again["created"]) == 1 and len(again["skipped"]) == 1  # sync: only the new group is added


async def test_wizard_refuses_a_kind_the_panel_does_not_have(session, no_panel_listing):
    p = await _panel(session)
    with pytest.raises(AppError) as exc:
        await admin_targets.create_destinations_from_targets(
            p.id, admin_targets.DestinationsFromTargets(kind="inbound", ids=[1]), ADMIN, session
        )
    assert exc.value.status == 422


async def test_sanaei_wizard_makes_one_destination_per_inbound(session, no_panel_listing):
    p = await _panel(session, kind="sanaei", config={"inbound_ids": [1]})
    out = await admin_targets.create_destinations_from_targets(
        p.id, admin_targets.DestinationsFromTargets(kind="inbound", ids=[4, 5, 4]), ADMIN, session
    )
    assert [c["target"] for c in out["created"]] == [{"inbound_ids": [4]}, {"inbound_ids": [5]}]


async def test_a_legacy_destination_covers_a_group_without_owning_it(session, monkeypatch):
    p = await _panel(session, config={"group_ids": [2, 3]})
    session.add_all(
        [
            Destination(name="inherits", panel_id=p.id, capacity=10),
            Destination(name="several", panel_id=p.id, capacity=10, target={"group_ids": [3, 4]}),
            Destination(name="own", panel_id=p.id, capacity=10, target={"group_ids": [3]}, target_type="group", remote_target_id="3"),
        ]
    )
    await session.commit()

    async def listing(_panel):
        return {"kind": "pasarguard", "groups": [{"id": i, "name": str(i)} for i in (2, 3, 4)], "templates": [{"id": 2, "name": "t"}]}

    monkeypatch.setattr(admin_targets, "fetch_listing", listing)
    out = await admin_targets.panel_targets(p.id, ADMIN, session)
    seen = {g["id"]: ([u["name"] for u in g["used_by"]], sorted(u["name"] for u in g["legacy_of"])) for g in out["groups"]}
    assert seen == {2: ([], ["inherits"]), 3: (["own"], ["inherits", "several"]), 4: ([], ["several"])}
    assert out["templates"][0]["legacy_of"] == []  # template 2 is not group 2
    # a covered but unowned group can still be registered on its own
    made = await admin_targets.create_destinations_from_targets(
        p.id, admin_targets.DestinationsFromTargets(kind="group", ids=[2, 3, 4]), ADMIN, session
    )
    assert [c["target"] for c in made["created"]] == [{"group_ids": [2]}, {"group_ids": [4]}]


async def test_panel_targets_endpoint_marks_groups_already_used_and_reports_an_unreachable_panel(session, monkeypatch):
    p = await _panel(session)
    session.add(Destination(name="S", panel_id=p.id, capacity=10, target={"group_ids": [2]}, target_type="group", remote_target_id="2"))
    await session.commit()

    async def listing(_panel):
        return {"kind": "pasarguard", "groups": [{"id": 2, "name": "a"}, {"id": 3, "name": "b"}], "templates": []}

    monkeypatch.setattr(admin_targets, "fetch_listing", listing)
    out = await admin_targets.panel_targets(p.id, ADMIN, session)
    used = {g["id"]: [u["name"] for u in g["used_by"]] for g in out["groups"]}
    assert used == {2: ["S"], 3: []}

    async def down(_panel):
        return None

    monkeypatch.setattr(admin_targets, "fetch_listing", down)
    with pytest.raises(AppError) as exc:
        await admin_targets.panel_targets(p.id, ADMIN, session)
    assert exc.value.status == 502


@pytest.mark.parametrize(
    ("kind", "target", "identity"),
    [
        ("pasarguard", {"group_ids": [5]}, ("group", "5")),
        ("pasarguard", {"user_template_id": "7"}, ("template", "7")),
        ("pasarguard", {"group_ids": [5, 6]}, ("legacy", None)),
        ("pasarguard", None, ("legacy", None)),
        ("sanaei", {"inbound_ids": [4]}, ("inbound", "4")),
        ("sanaei", {"inbound_ids": [4, 5]}, ("legacy", None)),
        ("mock", None, ("none", None)),
        ("upstream_bot", None, ("none", None)),
    ],
)
def test_identity_exists_only_for_exactly_one_panel_object(kind, target, identity):
    assert identity_of(kind, target) == identity


async def test_wizard_stores_the_users_in_service_of_a_new_group_destination(session, monkeypatch):
    p = await _panel(session)

    async def listing(_panel):
        return {"kind": "pasarguard", "groups": [{"id": 1, "name": "g1", "total_users": 9}], "templates": []}

    async def live(_panel, ids):
        return {1: 4}

    monkeypatch.setattr(admin_targets, "fetch_listing", listing)
    monkeypatch.setattr(admin_targets, "fetch_live_users", live)
    await admin_targets.create_destinations_from_targets(p.id, admin_targets.DestinationsFromTargets(kind="group", ids=[1]), ADMIN, session)
    row = (await session.scalars(select(Destination))).one()
    assert (row.remote_usage, row.remote_active) == (9, 4)


def test_every_distribution_method_the_core_knows_is_accepted_by_the_admin_api():
    from pydantic import ValidationError

    from melorin.modules.admin.schemas import CreateBundle, UpdateBundle
    from melorin.modules.catalog.allocation import BALANCING_MODES

    for mode in BALANCING_MODES:
        assert CreateBundle(name="bundle", balancing=mode).balancing == UpdateBundle(balancing=mode).balancing == mode
    with pytest.raises(ValidationError):
        UpdateBundle(balancing="weighted")


async def test_a_new_destination_is_filled_by_the_panel_count_unless_melorins_is_chosen(session, no_panel_listing):
    p = await _panel(session)
    for name, group, source in (("DE-1", 1, None), ("DE-2", 2, "melorin")):
        body = CreateDestination(name=name, panel_id=p.id, capacity=50, target={"group_ids": [group]}, capacity_source=source)
        await admin_panels.create_destination(body, ADMIN, session)
    rows = (await session.scalars(select(Destination).order_by(Destination.name))).all()
    assert [s.capacity_source for s in rows] == ["panel", "melorin"]


async def test_the_panel_count_is_refused_for_a_destination_that_is_not_one_group(session, no_panel_listing):
    p = await _panel(session)
    body = CreateDestination(name="T", panel_id=p.id, capacity=50, target={"user_template_id": 2}, capacity_source="panel")
    with pytest.raises(AppError) as exc:
        await admin_panels.create_destination(body, ADMIN, session)
    assert (exc.value.status, exc.value.code) == (422, "CAPACITY_SOURCE_UNAVAILABLE")
    assert (await session.scalars(select(Destination))).all() == []
