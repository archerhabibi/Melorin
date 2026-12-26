"""Shared in-memory database helpers for money-path tests (M7.1).

SQLite is the default so the unit lane stays hermetic. Row locks (``FOR UPDATE``) are no-ops there, so
*concurrency* properties are covered by the PostgreSQL lane (M7.7); everything else (idempotency
keys, balances, state transitions, ledger balance) is exercised against real tables.

M7.7: when ``TEST_PG_URL`` is set (e.g. ``postgresql+asyncpg://melorin:test@localhost:5432/melorin``) the very
same tests run against PostgreSQL. Each test gets its own throw-away schema, so tests stay isolated and
dialect-specific bugs (time zones, locking, constraints) surface in CI.
"""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateIndex, CreateTable
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import melorin.models  # noqa: F401  (registers every table)
from melorin.core import codes
from melorin.core.db import Base
from melorin.kernel.models.bundles import Bundle, BundleDestination
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.stores import Store
from melorin.kernel.models.vpn import Destination, Panel


def pg_url() -> str | None:
    """PostgreSQL URL of the M7.7 lane, or ``None`` for the default SQLite lane."""
    url = os.environ.get("TEST_PG_URL", "").strip()
    return url or None


_SQLITE_DDL: list[str] | None = None


def _sqlite_ddl() -> list[str]:
    """Compile the SQLite DDL for every table and index once per process (T-W01).

    Replaying pre-compiled statements is several times cheaper than ``create_all`` for each of ~1,900 tests, and
    it never swallows an error: a broken table fails the test that needs it immediately (T-W02).
    """
    global _SQLITE_DDL
    if _SQLITE_DDL is None:
        dialect = sqlite.dialect()
        statements: list[str] = []
        for table in Base.metadata.sorted_tables:
            statements.append(str(CreateTable(table).compile(dialect=dialect)))
            statements.extend(str(CreateIndex(index).compile(dialect=dialect)) for index in table.indexes)
        _SQLITE_DDL = statements
    return _SQLITE_DDL


async def _create_tables(engine) -> None:
    statements = _sqlite_ddl()
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: [sync_conn.exec_driver_sql(sql) for sql in statements])


@asynccontextmanager
async def open_schema_engine():
    """Yield an engine bound to a fresh database (SQLite memory, or a private PostgreSQL schema)."""
    url = pg_url()
    if url is None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        await _create_tables(engine)
        try:
            yield engine
        finally:
            await engine.dispose()
        return
    schema = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_async_engine(url)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}}, pool_size=5)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # The short-code sequences come from Alembic 0014, not from ORM metadata, so ``create_all`` never
            # creates them; without these the real ``codes.next_code`` fails on PostgreSQL (relation does not exist).
            for sequence in (codes.ORDER_SEQ, codes.TICKET_SEQ):
                await conn.execute(text(f"CREATE SEQUENCE IF NOT EXISTS {sequence} START 1"))
        yield engine
    finally:
        await engine.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


@asynccontextmanager
async def open_session():
    async with open_schema_engine() as engine, async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session


async def make_store(s, *, kind="main", currency="IRT", owner=None, slug=None) -> Store:
    store = Store(
        kind=kind,
        name=f"{kind} store",
        slug=slug or f"{kind}-{uuid.uuid4().hex[:8]}",
        currency=currency,
        owner_user_id=owner.id if owner else None,
    )
    s.add(store)
    await s.flush()
    return store


async def make_user(s, *, super_admin=False) -> User:
    user = User(display_name="u", is_super_admin=super_admin, admin_roles=["owner"] if super_admin else [])
    s.add(user)
    await s.flush()
    return user


async def make_product(s, *, price=1000) -> Product:
    product = Product(code=uuid.uuid4().hex[:6], name="plan", duration_days=30, traffic_gb=10, main_price=price, reseller_price=price)
    s.add(product)
    await s.flush()
    return product


async def add_destination(s, bundle_id, *, capacity=100, sort=0, **kw):
    """A healthy mock panel with one destination that ``bundle_id`` sells: the least a bundle needs to be on sale."""
    panel = Panel(name=f"panel-{uuid.uuid4().hex[:6]}", kind="mock", base_url="http://x", is_enabled=True, health_status="healthy")
    s.add(panel)
    await s.flush()
    destination = Destination(name=f"dst-{uuid.uuid4().hex[:6]}", panel_id=panel.id, capacity=capacity, **kw)
    s.add(destination)
    await s.flush()
    s.add(BundleDestination(bundle_id=bundle_id, destination_id=destination.id, sort=sort))
    await s.flush()
    return destination


async def make_bundle_on_sale(s, **kw) -> Bundle:
    """A bundle with one usable destination: what every order that pays for a new account must name."""
    bundle = Bundle(name=f"bundle-{uuid.uuid4().hex[:6]}", selection_mode="automatic", is_enabled=True)
    s.add(bundle)
    await s.flush()
    await add_destination(s, bundle.id, **kw)
    return bundle


async def make_order(s, *, user, store, product, total=1000, status="paid", reseller_cost=None, number=None, on_sale=False) -> Order:
    """``on_sale``: give the order a bundle it can be paid for (payment reserves a place on a destination)."""
    bundle_id = (await make_bundle_on_sale(s)).id if on_sale else None
    if not number:
        number = await codes.next_code(s, codes.ORDER_SEQ)
    order = Order(
        number=number,
        user_id=user.id,
        store_id=store.id,
        product_id=product.id,
        status=status,
        payment_method="wallet",
        currency=store.currency,
        unit_price=total,
        total=total,
        reseller_cost=reseller_cost,
        bundle_id=bundle_id,
        pricing_snapshot={},
        product_snapshot={},
    )
    s.add(order)
    await s.flush()
    return order
