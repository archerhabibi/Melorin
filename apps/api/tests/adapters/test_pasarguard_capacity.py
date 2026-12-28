"""PasarGuard Phase 3 / PG-08: real destination health (group -> host -> node), the sell-guard and capacity sources/alerts."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from _db import open_schema_engine
from melorin.core.db import utcnow
from melorin.kernel.models.vpn import Panel, Destination
from melorin.modules.catalog.allocation.routing import Candidate, select_allocation
from melorin.modules.panelops.panel_notices import capacity_text, sell_blocked_text
from melorin.modules.panel_integrations import capacity as cap
from melorin.modules.panel_integrations.adapters.base import Capabilities, ErrorKind, PanelError
from melorin.modules.panel_integrations.adapters.reach import group_hosts
from melorin.modules.panel_integrations.targets import identity_of

GROUP = {"id": 1, "name": "VIP1", "is_disabled": False, "inbound_tags": ["vless", "trojan"], "total_users": 7}
HOSTS = [{"inbound_tag": "vless", "is_disabled": False}, {"inbound_tag": "trojan", "is_disabled": False}]
NODES = [{"id": 1, "status": "connected", "core_config_id": 1}]


# ------------------------------------------------------------------------------------------------------------- pure rules
def test_healthy_group_is_sellable_with_hosts_and_nodes_counted():
    a = cap.assess_group(GROUP, HOSTS, NODES)
    assert a.status == cap.OK and a.sellable and a.score == 100 and a.hosts == 2 and a.nodes == 1 and a.total_users == 7


def test_disabled_group_is_blocked_with_a_reason():
    a = cap.assess_group({**GROUP, "is_disabled": True}, HOSTS, NODES)
    assert a.status == cap.BLOCKED and not a.sellable and "غیرفعال" in a.reasons[0]


def test_group_without_inbounds_or_without_enabled_host_is_blocked():
    assert cap.assess_group({**GROUP, "inbound_tags": []}, HOSTS, NODES).status == cap.BLOCKED
    off = [{"inbound_tag": "vless", "is_disabled": True}, {"inbound_tag": "trojan", "is_disabled": True}]
    blocked = cap.assess_group(GROUP, off, NODES)
    assert blocked.status == cap.BLOCKED and "هاست" in blocked.reasons[0]


def test_group_of_single_hosts_sells_without_inbound_tags():
    hosts = [{"id": 1, "inbound_tag": "ws-a"}, {"id": 2, "inbound_tag": "ws-a", "is_disabled": True}]
    group = {"id": 2, "name": "VIP1", "inbound_tags": [], "host_ids": [1]}
    a = cap.assess_group(group, hosts, NODES)
    assert a.status == cap.OK and a.sellable and a.hosts == 1 and not a.reasons

    only_off = cap.assess_group({**group, "host_ids": [2]}, hosts, NODES)  # its own host is off; a neighbour does not count
    assert only_off.status == cap.BLOCKED and "هاست" in only_off.reasons[0]
    assert cap.assess_group({**group, "host_ids": [99]}, hosts, NODES).status == cap.BLOCKED  # host deleted on the panel


def test_a_named_host_narrows_its_inbound_and_other_inbounds_stay_whole():
    hosts = [{"id": 1, "inbound_tag": "a"}, {"id": 2, "inbound_tag": "a"}, {"id": 3, "inbound_tag": "b"}]
    assert [h["id"] for h in group_hosts({"inbound_tags": ["a", "b"], "host_ids": [2]}, hosts)] == [2, 3]
    assert [h["id"] for h in group_hosts({"inbound_tags": ["a"]}, hosts)] == [1, 2]


def test_group_with_only_failing_nodes_is_blocked_but_unknown_nodes_never_block():
    err = [{"id": 1, "status": "error", "core_config_id": 1}, {"id": 2, "status": "disabled"}]
    assert cap.assess_group(GROUP, HOSTS, err).status == cap.BLOCKED
    assert cap.assess_group(GROUP, HOSTS, []).status == cap.OK  # this credential cannot read nodes: no verdict, fail open


def test_partly_broken_group_is_degraded_and_still_sells():
    nodes = NODES + [{"id": 2, "status": "error", "core_config_id": 1}]
    a = cap.assess_group(GROUP, HOSTS, nodes)
    assert a.status == cap.DEGRADED and a.sellable and 0 < a.score < 100
    one_tag = cap.assess_group(GROUP, HOSTS[:1], NODES)
    assert one_tag.status == cap.DEGRADED and any("trojan" in r for r in one_tag.reasons)


def test_nodes_of_other_cores_do_not_count_when_the_panel_names_the_core():
    cores = cap.tag_cores([{"tag": "vless", "core_config_id": 1}, {"tag": "trojan", "core_config_id": 1}])
    other = [{"id": 9, "status": "connected", "core_config_id": 2}, {"id": 1, "status": "error", "core_config_id": 1}]
    assert cap.assess_group(GROUP, HOSTS, other, cores).status == cap.BLOCKED
    degraded = cap.assess_group(GROUP, HOSTS, other)  # without the core map any connected node counts: still sells, one node is failing
    assert degraded.sellable and degraded.status == cap.DEGRADED


def test_template_sells_while_one_of_its_groups_can_serve():
    groups = {1: cap.assess_group(GROUP, HOSTS, NODES), 2: cap.assess_group({**GROUP, "id": 2, "is_disabled": True}, HOSTS, NODES)}
    assert cap.assess_template({"group_ids": [1, 2]}, groups).status == cap.DEGRADED
    assert cap.assess_template({"group_ids": [2]}, groups).status == cap.BLOCKED
    assert cap.assess_template({"group_ids": [1], "is_disabled": True}, groups).status == cap.BLOCKED
    assert cap.assess_template(None, groups).status == cap.BLOCKED


def test_fill_thresholds():
    assert [cap.fill_state(n, 100) for n in (0, 79, 80, 94, 95, 99, 100, 130)] == [
        "ok", "ok", "warning", "warning", "critical", "critical", "full", "full",
    ]  # fmt: skip
    assert [cap.alert_level(n, 100) for n in (79, 80, 95, 100)] == [0, 80, 95, 100]
    assert cap.fill_state(0, 0) == "full"  # a zero-capacity destination never takes customers


def test_capacity_source_panel_counts_users_created_outside_melorin():
    s = Destination(name="s", capacity=10, capacity_source="panel", target_type="group", remote_usage=9, remote_usage_at=utcnow())
    assert cap.effective_load(s, 2) == 9
    view = cap.capacity_view(s, 2)
    assert view["used"] == 9 and view["outside_melorin"] == 7 and view["state"] == "warning" and view["panel_users"] == 9
    s.capacity_source = "melorin"
    assert cap.effective_load(s, 2) == 2  # default: unchanged behaviour
    s.capacity_source, s.remote_usage = "panel", None
    assert cap.effective_load(s, 2) == 2 and cap.usage_unknown(s)  # no panel figure: never guess, and say so


def test_panel_total_is_trusted_only_for_a_single_group_target():
    one = cap.combine([cap.assess_group(GROUP, HOSTS, NODES)])
    two = cap.combine([cap.assess_group(GROUP, HOSTS, NODES), cap.assess_group({**GROUP, "id": 2}, HOSTS, NODES)])
    assert one.total_users == 7 and two.total_users is None


# ------------------------------------------------------------------------------------------------------------- sell-guard
def _cand(**kw) -> Candidate:
    base = dict(
        destination_id=uuid.uuid4(), destination_name="s", panel_id=uuid.uuid4(), panel_name="p", destination_enabled=True, panel_enabled=True,
        panel_healthy=True, allow_test=True, capacity=10, active_on_destination=0,
    )  # fmt: skip
    return Candidate(**{**base, **kw})


def test_unsellable_destination_leaves_selection_with_its_reason_and_others_still_sell():
    bad = _cand(destination_name="bad", destination_sellable=False, destination_reason="گروه روی پنل غیرفعال است")
    good = _cand(destination_name="good")
    chosen, reasons = select_allocation([bad, good], is_test=False)
    assert chosen is good and any("bad" in r and "قابل فروش نیست" in r and "غیرفعال" in r for r in reasons)
    none, reasons = select_allocation([bad], is_test=False)
    assert none is None and reasons


def test_default_candidate_is_sellable_so_existing_data_behaves_as_before():
    chosen, _ = select_allocation([_cand()], is_test=False)
    assert chosen is not None


# ------------------------------------------------------------------------------------------------------------- the loader
class FakeAdapter:
    kind = "pasarguard"

    def __init__(self, groups=(GROUP,), hosts=HOSTS, nodes=NODES, templates=(), fail=None):
        self.groups, self.hosts, self.nodes, self.templates, self.fail = list(groups), hosts, nodes, list(templates), fail

    def capabilities(self):
        return Capabilities(capacity_ops=True, node_ops=True)

    async def list_groups_full(self):
        if self.fail:
            raise PanelError(ErrorKind.TRANSIENT, "panel down")
        return self.groups

    async def list_hosts(self):
        return self.hosts

    async def list_inbound_details(self):
        return []

    async def list_nodes(self):
        return self.nodes

    async def list_templates(self):
        return self.templates


@pytest.fixture
async def maker():
    async with open_schema_engine() as engine:
        yield async_sessionmaker(engine, expire_on_commit=False)


async def _panel_with_servers(s, *targets, capacity=10):
    panel = Panel(name="P", kind="pasarguard", base_url="https://p.example.com", config={}, is_enabled=True, health_status="healthy")
    s.add(panel)
    await s.flush()
    destinations = []
    for i, t in enumerate(targets):  # identity as the admin API derives it
        kind, remote_id = identity_of(panel.kind, t)
        destinations.append(
            Destination(name=f"S{i}", panel_id=panel.id, capacity=capacity, target=t, target_type=kind, remote_target_id=remote_id)
        )
    s.add_all(destinations)
    await s.commit()
    return panel, destinations


async def test_refresh_blocks_a_server_on_a_dead_group_and_reports_the_flip_once(maker):
    async with maker() as s:
        panel, (ok, dead) = await _panel_with_servers(s, {"group_ids": [1]}, {"group_ids": [2]})
        adapter = FakeAdapter(groups=[GROUP, {**GROUP, "id": 2, "is_disabled": True}])
        changes = await cap.refresh_panel(s, panel, adapter)
        await s.commit()
        await s.refresh(ok), await s.refresh(dead)
        assert ok.sellable and not dead.sellable and "غیرفعال" in dead.sellable_reason
        assert dead.destination_health["status"] == cap.BLOCKED and dead.destination_health["check"] == "ok"
        assert cap.panel_users(ok) == 7 and ok.capacity_checked_at is not None
        assert [(c.destination, c.kind, c.new) for c in changes] == [("S1", "sellable", "blocked")]
        again = await cap.refresh_panel(s, panel, adapter)
        assert again == []  # a standing condition is announced once, not every 2 minutes
        adapter.groups[1]["is_disabled"] = False
        back = await cap.refresh_panel(s, panel, adapter)
        assert [(c.destination, c.new) for c in back] == [("S1", "sellable")] and dead.sellable


async def test_failed_or_unknown_checks_fail_open_and_keep_the_last_verdict(maker):
    async with maker() as s:
        panel, (a, b) = await _panel_with_servers(s, {"group_ids": [1]}, {"group_ids": [404]})
        await cap.refresh_panel(s, panel, FakeAdapter())
        assert a.sellable and not b.sellable  # group 404 does not exist on the panel: a positive finding
        down = await cap.refresh_panel(s, panel, FakeAdapter(fail=True))
        assert down == [] and a.sellable and not b.sellable  # panel error: nothing flips
        assert a.destination_health["check"] == "failed" and a.destination_health["status"] == cap.OK


async def test_server_without_a_checkable_target_is_never_touched(maker):
    async with maker() as s:
        panel, (inherit,) = await _panel_with_servers(s, None)
        assert await cap.refresh_panel(s, panel, FakeAdapter()) == []
        assert inherit.sellable and inherit.capacity_checked_at is not None


async def test_template_target_uses_the_templates_groups(maker):
    async with maker() as s:
        panel, (srv,) = await _panel_with_servers(s, {"user_template_id": 5})
        tpl = {"id": 5, "group_ids": [2], "is_disabled": False}
        await cap.refresh_panel(s, panel, FakeAdapter(groups=[GROUP, {**GROUP, "id": 2, "is_disabled": True}], templates=[tpl]))
        assert not srv.sellable
        await cap.refresh_panel(s, panel, FakeAdapter(groups=[GROUP], templates=[{**tpl, "group_ids": [1]}]))
        assert srv.sellable


async def test_refresh_remembers_the_panels_names_of_each_destination(maker):
    async with maker() as s:
        panel, (two, tpl_srv) = await _panel_with_servers(s, {"group_ids": [1, 9]}, {"user_template_id": 5})
        adapter = FakeAdapter(groups=[{**GROUP, "name": "VIP1"}], templates=[{"id": 5, "name": "Monthly", "group_ids": [1]}])
        await cap.refresh_panel(s, panel, adapter)
        assert two.destination_health["group_names"] == {"1": "VIP1"}  # group 9 is not on the panel: no invented name
        assert tpl_srv.destination_health["template_names"] == {"5": "Monthly"}
        assert "group_names" not in tpl_srv.destination_health
        adapter.groups[0]["name"] = "Gold"  # renamed on the panel
        await cap.refresh_panel(s, panel, adapter)
        assert two.destination_health["group_names"] == {"1": "Gold"}
        adapter.fail = True  # a panel that is down keeps the last known names
        await cap.refresh_panel(s, panel, adapter)
        assert two.destination_health["group_names"] == {"1": "Gold"}


async def test_refresh_follows_the_panel_object_through_rename_and_removal(maker):
    async with maker() as s:
        panel, (srv,) = await _panel_with_servers(s, {"group_ids": [1]})
        srv.target_type, srv.remote_target_id = "group", "1"
        await s.commit()
        adapter = FakeAdapter()
        await cap.refresh_panel(s, panel, adapter)
        assert (srv.remote_state, srv.remote_name, srv.remote_usage) == ("present", "VIP1", 7) and srv.remote_usage_at
        seen_at = srv.remote_usage_at

        adapter.groups = [{**GROUP, "name": "Gold", "total_users": None}]  # renamed, and the role stopped reporting users
        await cap.refresh_panel(s, panel, adapter)
        assert (srv.remote_target_id, srv.remote_name, srv.remote_usage, srv.remote_usage_at) == ("1", "Gold", 7, seen_at)

        adapter.fail = True  # a panel that cannot be read says nothing: nothing is marked missing
        await cap.refresh_panel(s, panel, adapter)
        assert srv.remote_state == "present"

        adapter.fail, adapter.groups = False, [{**GROUP, "id": 2}]  # removed on the panel; kept here, never deleted
        changes = await cap.refresh_panel(s, panel, adapter)
        assert srv.remote_state == "missing" and not srv.sellable and [c.kind for c in changes] == ["sellable"]


async def test_group_facts_are_recorded_even_when_the_host_check_cannot_run(maker):
    class NoHosts(FakeAdapter):
        async def list_hosts(self):
            raise PanelError(ErrorKind.PERMANENT, "403")

    async with maker() as s:
        panel, (srv,) = await _panel_with_servers(s, {"group_ids": [1]})
        srv.target_type, srv.remote_target_id = "group", "1"
        await s.commit()
        await cap.refresh_panel(s, panel, NoHosts())
        assert (srv.remote_state, srv.remote_usage) == ("present", 7) and srv.sellable  # no verdict, so none changed
        assert srv.destination_health["check"] == "failed"


async def test_templates_that_cannot_be_listed_do_not_block_template_destinations(maker):
    class NoTemplates(FakeAdapter):
        async def list_templates(self):
            raise PanelError(ErrorKind.PERMANENT, "403")

    async with maker() as s:
        panel, (srv,) = await _panel_with_servers(s, {"user_template_id": 5})
        srv.target_type, srv.remote_target_id = "template", "5"
        await s.commit()
        await cap.refresh_panel(s, panel, NoTemplates())
        assert srv.sellable and srv.remote_state == "unknown"


@pytest.mark.parametrize(
    ("answer", "stored"),
    [({1: 3}, 3), ({1: 70}, None), ({}, None), (PanelError(ErrorKind.PERMANENT, "403"), None)],
    ids=["read", "filter-ignored-more-than-total", "no-answer", "refused"],
)
async def test_refresh_stores_the_users_in_service_beside_the_total(maker, answer, stored):
    class Counting(FakeAdapter):
        async def live_group_users(self, ids):
            if isinstance(answer, Exception):
                raise answer
            return answer

    async with maker() as s:
        panel, (one,) = await _panel_with_servers(s, {"group_ids": [1]})
        one.remote_active = 99  # an older reading never survives a newer total
        await cap.refresh_panel(s, panel, Counting())
        await s.commit()
        await s.refresh(one)
        assert (one.remote_usage, one.remote_active) == (7, stored)
        assert cap.live_accounts(one, 0) == stored and one.sellable  # an unknown live count never stops a sale


async def test_capacity_alerts_climb_once_per_threshold_and_reset_when_load_falls(maker):
    async with maker() as s:
        panel, (srv,) = await _panel_with_servers(s, {"group_ids": [1]}, capacity=10)
        srv.capacity_source = "panel"
        await s.commit()
        seen = []
        for users in (5, 8, 8, 10, 3, 9):
            adapter = FakeAdapter(groups=[{**GROUP, "total_users": users}])
            seen.append([c.new for c in await cap.refresh_panel(s, panel, adapter) if c.kind == "capacity"])
        assert seen == [[], ["80"], [], ["100"], [], ["80"]]  # 80% once, 100% once, fall back, 80% announced again


def test_sales_stopped_is_one_dm_message_and_the_softer_notes_are_one_group_message():
    changes = [
        cap.Change("S1", "sellable", "sellable", "blocked", "گروه روی پنل غیرفعال است"),
        cap.Change("S2", "sellable", "blocked", "sellable"),
        cap.Change("S3", "capacity", "0", "95"),
        cap.Change("S4", "capacity", "95", "100"),
    ]
    stopped = sell_blocked_text("P", changes)  # what the admin must act on: bot DM
    assert "S1" in stopped and "غیرفعال" in stopped and "S4" in stopped and "ظرفیت پر شد" in stopped
    assert "S2" not in stopped and "S3" not in stopped
    soft = capacity_text("P", changes)  # recoveries and early warnings: group only
    assert "S2" in soft and "S3" in soft and "۹۵٪" in soft and "S1" not in soft and "S4" not in soft
    assert sell_blocked_text("P", []) is None and capacity_text("P", []) is None
    assert sell_blocked_text("P", [cap.Change("S3", "capacity", "0", "80")]) is None  # 80 % alone is not a DM
