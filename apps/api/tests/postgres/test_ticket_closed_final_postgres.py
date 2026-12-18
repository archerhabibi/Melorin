"""A closed ticket is final - the parts SQLite cannot prove: row locks and the database guard (PostgreSQL lane, ``TEST_PG_URL``).

* the locked read serialises a reply with a close that is still in flight, whichever of the two arrives first;
* the trigger of migration 0003 refuses ``UPDATE tickets SET status = <not closed>`` on a closed row even for a write that goes
  around the ORM (that one lives in ``test_migration_baseline.py``, which builds the real schema with Alembic).
"""

import asyncio
import uuid

import pytest
from _chan import admin_auth, auth_for
from _db import make_store, make_user, open_schema_engine, pg_url
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from melorin.core.errors import AppError
from melorin.kernel.models.tickets import Ticket, TicketMessage
from melorin.modules.admin import tickets as admin_tickets
from melorin.modules.tickets import router as customer
from melorin.modules.tickets import service as ticket_service
from melorin.modules.tickets.schemas import AddMessage, AdminAddMessage, AdminUpdateTicket, UpdateTicket

pytestmark = [
    pytest.mark.concurrency,
    pytest.mark.skipif(pg_url() is None, reason="M7.7 PostgreSQL lane: set TEST_PG_URL"),
]


async def _world(factory):
    async with factory() as s:
        store = await make_store(s)
        cust, staff = await make_user(s), await make_user(s, super_admin=True)
        t = Ticket(
            user_id=cust.id, store_id=store.id, number=uuid.uuid4().hex[:6].upper(), subject="سلام", status="open", priority="normal"
        )
        s.add(t)
        await s.flush()
        s.add(TicketMessage(ticket_id=t.id, author_id=cust.id, is_staff=False, body="کمک"))
        await s.commit()
        return t.id, auth_for(cust, store), admin_auth(staff), staff


async def _status_and_messages(factory, ticket_id):
    async with factory() as s:
        status = (await s.get(Ticket, ticket_id)).status
        n = await s.scalar(select(func.count()).select_from(TicketMessage).where(TicketMessage.ticket_id == ticket_id))
        return status, n


async def test_a_reply_that_waits_for_an_uncommitted_close_is_refused_after_it():
    """Reply arrives while the close holds the row: without the row lock it would read ``open``, insert and re-open."""
    async with open_schema_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        tid, cust_auth, _, _ = await _world(factory)

        async with factory() as closer:
            t = await ticket_service.get_ticket_for_update(closer, tid)  # the close is in flight: lock held, not committed
            ticket_service.set_status(t, "closed")
            await closer.flush()

            async def reply():
                async with factory() as s:
                    return await customer.add_message(tid, AddMessage(body="هنوز مشکل دارم"), cust_auth, s)

            racing = asyncio.create_task(reply())
            await asyncio.sleep(0.5)
            assert not racing.done(), "the reply did not wait for the row lock"
            await closer.commit()

        with pytest.raises(AppError) as e:
            await racing
        assert (e.value.status, e.value.code) == (409, "TICKET_CLOSED")
        assert await _status_and_messages(factory, tid) == ("closed", 1)


async def test_staff_reply_that_waits_for_an_uncommitted_close_is_refused_after_it():
    async with open_schema_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        tid, _, _, staff = await _world(factory)

        async with factory() as closer:
            t = await ticket_service.get_ticket_for_update(closer, tid)
            ticket_service.set_status(t, "closed")
            await closer.flush()

            async def staff_reply():
                async with factory() as s:
                    return await admin_tickets.ticket_reply(tid, AdminAddMessage(body="پاسخ", status="open"), staff, s)

            racing = asyncio.create_task(staff_reply())
            await asyncio.sleep(0.5)
            assert not racing.done()
            await closer.commit()

        with pytest.raises(AppError) as e:
            await racing
        assert (e.value.status, e.value.code) == (409, "TICKET_CLOSED")
        assert await _status_and_messages(factory, tid) == ("closed", 1)


async def test_a_close_that_waits_for_an_uncommitted_reply_wins_and_both_are_kept():
    """The other order: the reply was first, so it is legitimate; the close that waited for it then closes the ticket."""
    async with open_schema_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        tid, cust_auth, _, _ = await _world(factory)

        async with factory() as replier:
            t = await ticket_service.get_ticket_for_update(replier, tid)
            ticket_service.set_status(t, "answered")
            await replier.flush()

            async def close():
                async with factory() as s:
                    return await customer.update_ticket(tid, UpdateTicket(status="closed"), cust_auth, s)

            racing = asyncio.create_task(close())
            await asyncio.sleep(0.5)
            assert not racing.done()
            await replier.commit()

        assert (await racing).status == "closed"
        assert (await _status_and_messages(factory, tid))[0] == "closed"


async def test_parallel_closes_and_replies_never_leave_a_ticket_open():
    async with open_schema_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        for _ in range(8):
            tid, cust_auth, _, staff = await _world(factory)

            async def close():
                async with factory() as s:
                    await admin_tickets.update_ticket(tid, AdminUpdateTicket(status="closed"), staff, s)

            async def reply(i):
                async with factory() as s:
                    try:
                        await customer.add_message(tid, AddMessage(body=f"پیام {i}"), cust_auth, s)
                        return "sent"
                    except AppError as exc:
                        assert (exc.status, exc.code) == (409, "TICKET_CLOSED")
                        return "refused"

            outcomes = (await asyncio.gather(close(), *[reply(i) for i in range(4)]))[1:]
            status, n = await _status_and_messages(factory, tid)
            assert status == "closed"
            assert n == 1 + outcomes.count("sent")  # a message exists exactly when its request was told "sent"
