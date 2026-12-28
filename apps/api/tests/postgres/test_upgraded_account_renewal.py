"""An account sold by v0.5.0 must still renew after the destination redesign (ADR-001), on the panel it lives on.

The sale is written at head, taken back to the v0.5.0 schema (server, panel membership) and upgraded again, so the renewal
runs on exactly what the migrations leave behind. Runs only when ``TEST_PG_ADMIN_URL`` is set.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from _migration_env import ADMIN_URL, alembic, query, scratch_database
from melorin.core.errors import AppError
from melorin.kernel.models.vpn import Destination, DestinationReservation, VpnAccount
from melorin.modules.orders import provisioning as vpn
from melorin.modules.orders import service as orders
from test_renewal_core import GIB, Panel_, _balance, _renew, _world

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not ADMIN_URL, reason="TEST_PG_ADMIN_URL not set")]


async def _in_session(url: str, work):
    engine = create_async_engine(url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            return await work(session)
    finally:
        await engine.dispose()


async def _sell(s):
    """A completed sale on a server that inherits every group of its panel (the usual v0.5.0 install)."""
    world = await _world(s)
    world.panel.kind, world.panel.config = "pasarguard", {"group_ids": [1, 2]}
    destination = await s.get(Destination, world.account.destination_id)
    destination.target = None
    await s.commit()
    return world


def test_an_account_sold_before_the_redesign_renews_after_the_upgrade(monkeypatch):
    with scratch_database() as url:
        alembic(url, "upgrade", "head")
        world = asyncio.run(_in_session(url, _sell))
        account, panel = world.account.id, world.panel.id

        alembic(url, "downgrade", "0005_upstream_bot_ops")
        ((server,),) = query(url, "select server_id from vpn_accounts where id = :a", a=account)
        assert query(url, "select panel_id from bundle_members") == [(panel,)]
        alembic(url, "upgrade", "head")

        remote = Panel_(used=4 * GIB)
        monkeypatch.setattr(vpn, "build_adapter", lambda _panel, _destination=None: remote)

        async def renew(s):
            destination = await s.get(Destination, server)
            assert destination.target_type == "legacy", "an inherited target is never guessed"
            before = await _balance(s, world)

            # The legacy destination takes no NEW account: refused before any money moves.
            with pytest.raises(AppError) as exc:
                await orders.create_order(
                    s, world.ctx, product_id=world.product.id, idempotency_key="new", bundle_id=world.bundle.id, channel="web"
                )
            assert exc.value.status == 409
            await s.rollback()
            assert await _balance(s, world) == before

            order = await _renew(s, world)
            assert order.status == "paid" and await _balance(s, world) == before - order.total
            assert await vpn.provision_order(s, order.id) == "completed"

            renewed = await s.get(VpnAccount, account, populate_existing=True)
            assert (renewed.destination_id, renewed.panel_id, renewed.status) == (server, panel, "active")
            assert await s.scalar(select(func.count()).select_from(DestinationReservation)) == 0
            assert [call[0] for call in remote.calls].count("extend") == 1

        asyncio.run(_in_session(url, renew))
