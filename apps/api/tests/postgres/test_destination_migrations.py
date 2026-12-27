"""The destination redesign (ADR-001) must not lose or re-point anything an existing install holds.

Runs only when ``TEST_PG_ADMIN_URL`` is set; every test creates and drops its own scratch database.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy.exc import IntegrityError

from _migration_env import ADMIN_URL, alembic, insert, query, scratch_database

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not ADMIN_URL, reason="TEST_PG_ADMIN_URL not set")]

_NAMES = (
    "select conname from pg_constraint where conrelid::regclass::text in ('servers', 'destinations', 'orders', 'vpn_accounts') "
    "union select indexname from pg_indexes where tablename in ('servers', 'destinations', 'vpn_accounts')"
)


def _names(url: str) -> set[str]:
    return {r[0] for r in query(url, _NAMES)}


def test_0006_renames_servers_to_destinations_and_keeps_every_link_both_ways():
    with scratch_database() as url:
        alembic(url, "upgrade", "0005_upstream_bot_ops")
        panel = insert(url, "panels", kind="pasarguard")
        server = insert(url, "servers", panel_id=panel, name="VIP1", capacity=50, target={"group_ids": [1]})
        order = insert(url, "orders", allocated_server_id=server)
        account = insert(url, "vpn_accounts", server_id=server, panel_id=panel)
        before = _names(url)

        alembic(url, "upgrade", "0006_destinations")
        assert query(url, "select id, name, capacity from destinations") == [(server, "VIP1", 50)]
        assert query(url, "select id, destination_id from orders") == [(order, server)]
        assert query(url, "select id, destination_id from vpn_accounts") == [(account, server)]
        assert not {n for n in _names(url) if "server" in n}, "a server-named key or index survived the rename"

        alembic(url, "downgrade", "0005_upstream_bot_ops")
        assert _names(url) == before
        assert query(url, "select id, allocated_server_id from orders") == [(order, server)]
        assert query(url, "select id, server_id from vpn_accounts") == [(account, server)]
        alembic(url, "upgrade", "0006_destinations")
        assert query(url, "select id from destinations") == [(server,)]


def test_0007_names_only_unambiguous_targets_and_never_gives_one_object_two_owners():
    with scratch_database() as url:
        alembic(url, "upgrade", "0006_destinations")
        pg = insert(url, "panels", kind="pasarguard")
        sanaei = insert(url, "panels", kind="sanaei")
        mock = insert(url, "panels", kind="mock")
        planted = {
            "first": (pg, {"group_ids": [1]}, "2026-01-01"),
            "duplicate": (pg, {"group_ids": [1]}, "2026-01-02"),
            "template": (pg, {"user_template_id": 1, "limits_from": "template"}, "2026-01-01"),
            "several": (pg, {"group_ids": [2, 3]}, "2026-01-01"),
            "inherited": (pg, None, "2026-01-01"),
            "inbound": (sanaei, {"inbound_ids": [4]}, "2026-01-01"),
            "nothing_to_pick": (mock, None, "2026-01-01"),
        }
        ids = {
            name: insert(
                url,
                "destinations",
                panel_id=panel,
                name=name,
                created_at=dt.datetime.fromisoformat(f"{at}T00:00:00+00:00"),
                **({"target": target} if target else {}),
            )
            for name, (panel, target, at) in planted.items()
        }
        order = insert(url, "orders", destination_id=ids["duplicate"])
        account = insert(url, "vpn_accounts", destination_id=ids["inherited"], panel_id=pg)

        alembic(url, "upgrade", "0007_destination_identity")
        rows = {r[0]: (r[1], r[2]) for r in query(url, "select name, target_type, remote_target_id from destinations")}
        assert rows == {
            "first": ("group", "1"),
            "duplicate": ("legacy", None),
            "template": ("template", "1"),
            "several": ("legacy", None),
            "inherited": ("legacy", None),
            "inbound": ("inbound", "4"),
            "nothing_to_pick": ("none", None),
        }
        assert query(url, "select id, destination_id from orders") == [(order, ids["duplicate"])]
        assert query(url, "select id, destination_id from vpn_accounts") == [(account, ids["inherited"])]
        with pytest.raises(IntegrityError):
            insert(url, "destinations", panel_id=pg, name="again", target_type="group", remote_target_id="1")

        alembic(url, "downgrade", "0006_destinations")
        assert len(query(url, "select id from destinations")) == len(planted)
        alembic(url, "upgrade", "0007_destination_identity")


def test_0008_turns_panel_members_into_destination_members_without_raising_any_limit():
    with scratch_database() as url:
        alembic(url, "upgrade", "0007_destination_identity")
        two, one = insert(url, "panels", kind="pasarguard"), insert(url, "panels", kind="pasarguard")
        at = lambda day: dt.datetime(2026, 1, day, tzinfo=dt.UTC)  # noqa: E731 - the oldest destination inherits the counter
        a1 = insert(url, "destinations", panel_id=two, name="a1", created_at=at(1))
        a2 = insert(url, "destinations", panel_id=two, name="a2", created_at=at(2))
        b1 = insert(url, "destinations", panel_id=one, name="b1", created_at=at(3))
        bundle = insert(url, "bundles", name="G")
        insert(url, "bundle_members", bundle_id=bundle, panel_id=two, is_enabled=True, sales_limit=10, sold_count=3, sort=0, label="x")
        insert(url, "bundle_members", bundle_id=bundle, panel_id=one, is_enabled=True, sold_count=2, sort=1)
        pinned = insert(url, "orders", number="pinned", selected_panel_id=two, destination_id=a2, idempotency_key="k1")
        only = insert(url, "orders", number="only", selected_panel_id=one, idempotency_key="k2")
        open_choice = insert(url, "orders", number="open", selected_panel_id=two, idempotency_key="k3")

        alembic(url, "upgrade", "0008_bundle_destinations")
        links = query(url, "select destination_id, is_enabled, sales_limit, sold_count, label, sort from bundle_destinations order by sort")
        assert links == [(a1, True, 10, 3, "x", 0), (a2, False, None, 0, "x", 1), (b1, True, None, 2, None, 2)]
        chosen = dict(query(url, "select id, selected_destination_id from orders"))
        assert chosen == {pinned: a2, only: b1, open_choice: None}

        alembic(url, "downgrade", "0007_destination_identity")
        members = query(url, "select panel_id, is_enabled, sales_limit, sold_count from bundle_members order by sort")
        assert members == [(two, True, 10, 3), (one, True, None, 2)]
        assert dict(query(url, "select id, selected_panel_id from orders")) == {pinned: two, only: one, open_choice: None}
        alembic(url, "upgrade", "0008_bundle_destinations")


def test_0009_holds_a_place_only_for_orders_still_waiting_for_their_account():
    with scratch_database() as url:
        alembic(url, "upgrade", "0008_bundle_destinations")
        panel = insert(url, "panels", kind="pasarguard")
        destination = insert(url, "destinations", panel_id=panel, name="d")
        bundle = insert(url, "bundles", name="G")
        link = {"destination_id": destination, "bundle_id": bundle, "kind": "purchase"}
        planted = {
            status: insert(url, "orders", number=f"o{n}", status=status, idempotency_key=status, **link)
            for n, status in enumerate(("paid", "manual_review", "completed", "refunded", "pending"))
        }
        insert(url, "orders", number="ren", status="paid", idempotency_key="r", **{**link, "kind": "renewal"})
        insert(url, "orders", number="unp", status="paid", kind="purchase", bundle_id=bundle, idempotency_key="u")

        alembic(url, "upgrade", "0009_destination_reservations")
        held = query(url, "select order_id, destination_id, status from destination_reservations")
        assert sorted(held) == sorted((planted[s], destination, "held") for s in ("paid", "manual_review"))

        alembic(url, "downgrade", "0008_bundle_destinations")
        assert len(query(url, "select id from orders")) == len(planted) + 2
        alembic(url, "upgrade", "0009_destination_reservations")


def test_0010_adds_an_unknown_live_count_and_downgrade_leaves_no_unknown_method():
    with scratch_database() as url:
        alembic(url, "upgrade", "0009_destination_reservations")
        panel = insert(url, "panels", kind="pasarguard")
        destination = insert(url, "destinations", panel_id=panel, name="d", remote_usage=7)

        alembic(url, "upgrade", "0010_destination_live_users")
        assert query(url, "select id, remote_usage, remote_active from destinations") == [(destination, 7, None)]

        bundle = insert(url, "bundles", name="G", balancing="least_active")
        alembic(url, "downgrade", "0009_destination_reservations")
        assert query(url, "select id, balancing from bundles") == [(bundle, "round_robin")]
        alembic(url, "upgrade", "0010_destination_live_users")
