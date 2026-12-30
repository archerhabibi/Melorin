"""Reseller website lifecycle against the INSTALLED database, leaving no rows behind.

The admin's own edit route removes and re-adds the domain of an existing reseller store inside ONE outer transaction that is
always rolled back (its ``commit()`` only releases a savepoint), so no domain, task or notice survives.

Run on the server:  docker exec -i melorin-api-1 python - < scripts/live_smoke_reseller_domain.py
"""

from __future__ import annotations

import asyncio
import sys
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import melorin.models  # noqa: F401  (registers every table)
from melorin.core import db
from melorin.core.errors import AppError
from melorin.kernel.models.identity import User
from melorin.kernel.models.stores import Store
from melorin.modules.admin.resellers import ResellerEdit, edit_reseller
from melorin.modules.catalog.router import tls_ask

FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" else ""))
    if not ok:
        FAILED.append(name)


async def code_of(coro) -> str:
    try:
        await coro
    except AppError as exc:
        return exc.code
    return "NO_ERROR"


async def state() -> list[tuple]:
    async with db.session_factory()() as s:
        rows = await s.execute(select(Store.slug, Store.domain, Store.site_enabled).order_by(Store.slug))
        return [tuple(r) for r in rows]


async def main() -> int:
    db.configure()
    before = await state()
    async with db.engine().connect() as connection:
        outer = await connection.begin()
        try:
            async with AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as s:
                store = await s.scalar(select(Store).where(Store.kind == "reseller").limit(1))
                admin = await s.scalar(select(User).where(User.is_super_admin.is_(True)).limit(1))
                if store is None or admin is None:
                    print("SKIP  needs one reseller store and one super admin")
                    return 0
                store_id, old = store.id, store.domain

                async def edit(**body):
                    return await edit_reseller(store_id, ResellerEdit(**body), admin, s)

                await edit(domain="")
                await s.refresh(store)
                check("removing the domain switches the website off", store.domain is None and not store.site_enabled and not store.has_website)
                if old:
                    check("no certificate for the removed domain", await code_of(tls_ask(old, s)) == "NOT_FOUND")
                check("the website cannot be switched on without a domain", await code_of(edit(site_enabled=True)) == "DOMAIN_REQUIRED")
                fresh = f"smoke-{uuid.uuid4().hex[:10]}.{old.split('.', 1)[1] if old else 'melorin-smoke.com'}"
                await edit(domain=fresh)
                await s.refresh(store)
                check("the first domain switches the website on", store.domain == fresh and store.site_enabled and store.has_website)
                check("a certificate is allowed for the new domain", await code_of(tls_ask(fresh, s)) == "NO_ERROR")
                await edit(site_enabled=False)
                check("switched off: no certificate", await code_of(tls_ask(fresh, s)) == "NOT_FOUND")
        finally:
            await outer.rollback()
    check("rollback: domains and switches unchanged", before == await state())
    await db.engine().dispose()
    print(f"\n{len(FAILED)} failed")
    return 1 if FAILED else 0


sys.exit(asyncio.run(main()))
