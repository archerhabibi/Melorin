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
