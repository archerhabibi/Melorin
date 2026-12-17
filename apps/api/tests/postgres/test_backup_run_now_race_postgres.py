"""Two "back up now" requests at the same instant must queue one backup (F-003)."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from _db import open_schema_engine, pg_url
from _http import add_user
from melorin.core.errors import AppError
from melorin.kernel.models.system import BackupRun
from melorin.modules.admin import backups
from melorin.modules.admin.backup_schemas import BackupNoteIn

pytestmark = [
    pytest.mark.integration,
    pytest.mark.concurrency,
    pytest.mark.skipif(pg_url() is None, reason="PostgreSQL lane: set TEST_PG_URL"),
]


async def test_two_simultaneous_backup_requests_queue_one_run():
    async with open_schema_engine() as engine:
        maker = async_sessionmaker(engine, expire_on_commit=False)
        admin = await add_user(maker, email="root@example.com", admin=True)
        checks: list[object] = []
        both_checked = asyncio.Event()

        async def request() -> str:
            async with maker() as session:
                real_scalar = session.scalar

                # Hold each request right after its "is one already waiting?" query until the other one has asked too.
                # A request that is serialised before that query never gets there, so the wait is bounded.
                async def scalar_then_wait(*args, **kwargs):
                    found = await real_scalar(*args, **kwargs)
                    checks.append(found)
                    if len(checks) == 2:
                        both_checked.set()
                    try:
                        await asyncio.wait_for(both_checked.wait(), timeout=2)
                    except asyncio.TimeoutError:
                        pass
                    return found

                session.scalar = scalar_then_wait
                try:
                    return (await backups.run_now(BackupNoteIn(), admin, session)).status
                except AppError as exc:
                    return exc.code

        results = await asyncio.wait_for(asyncio.gather(request(), request()), timeout=30)

        assert sorted(results) == ["BACKUP_ALREADY_PENDING", "queued"]
        async with maker() as session:
            assert len((await session.scalars(select(BackupRun))).all()) == 1
