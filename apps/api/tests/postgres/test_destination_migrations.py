"""The destination redesign (ADR-001) must not lose or re-point anything an existing install holds.

Runs only when ``TEST_PG_ADMIN_URL`` is set; every test creates and drops its own scratch database.
"""

from __future__ import annotations

import pytest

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
