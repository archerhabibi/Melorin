"""A reseller reads and answers the tickets of his own store's customers, and nothing else."""

import uuid

from _http import add_user, api_client
from melorin.kernel.models.tickets import Ticket, TicketMessage
from test_reseller_routes_http import _customer, _err, _panel, _world, public_dns  # noqa: F401
from test_reseller_team_http import _team_world


async def _ticket(maker, store, user, number, *, body="سلام", status="open"):
    async with maker() as s:
        t = Ticket(user_id=user.id, store_id=store.id, number=number, subject=f"موضوع {number}", status=status)
        s.add(t)
        await s.flush()
        m = TicketMessage(ticket_id=t.id, author_id=user.id, body=body)
        s.add(m)
        await s.commit()
        t.first = m.id
        return t


async def _two_stores(c, maker, main, *, world=_world):
    w = await world(c, maker, main)
    w.ca = await _customer(maker, w.a, email="ca@example.com")
    w.cb = await _customer(maker, w.b, email="cb@example.com")
    w.ta = await _ticket(maker, w.a, w.ca, "A00001")
    w.tb = await _ticket(maker, w.b, w.cb, "B00001")
    return w


async def _numbers(c, store, headers, **params):
    r = await c.get(_panel(store, "/tickets"), headers=headers, params=params)
    assert r.status_code == 200, r.text
    return [i["number"] for i in r.json()["items"]]


async def test_each_reseller_sees_only_his_own_customers_tickets():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        admin = await add_user(maker, email="root@example.com", admin=True)
        await _ticket(maker, w.a, admin, "R00001")  # an administrator's ticket
        await _ticket(maker, main, w.owner_a, "M00001")  # the reseller's own question to the platform
        assert await _numbers(c, w.a, w.h["a"]) == ["A00001"]
        assert await _numbers(c, w.b, w.h["b"]) == ["B00001"]
        item = (await c.get(_panel(w.a, "/tickets"), headers=w.h["a"])).json()["items"][0]
        assert item["customer"]["email"] == "ca@example.com" and item["last_message"] == "سلام"


async def test_another_reseller_cannot_reach_a_ticket_by_either_path():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        own = f"/tickets/{w.ta.id}"
        picture = f"{own}/messages/{w.ta.first}/attachment"
        for path in ("/tickets", own, picture):
            assert (await c.get(_panel(w.a, path))).status_code == 401
            for who in ("b", "stranger"):
                r = await c.get(_panel(w.a, path), headers=w.h[who])
                assert r.status_code == 403 and _err(r) == "CHANNEL_MISMATCH", (who, path)
        for path in (own, picture):  # his own store path with the other store's ticket id
            r = await c.get(_panel(w.b, path), headers=w.h["b"])
            assert r.status_code == 404, (path, r.text)


async def test_an_additional_account_reads_and_internal_notes_stay_hidden():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main, world=_team_world)
        admin = await add_user(maker, email="root@example.com", admin=True)
        async with maker() as s:
            s.add(TicketMessage(ticket_id=w.ta.id, author_id=admin.id, is_staff=True, body="پاسخ مدیر"))
            note = TicketMessage(ticket_id=w.ta.id, author_id=admin.id, is_staff=True, is_internal=True, body="محرمانه")
            s.add(note)
            await s.commit()
        r = await c.get(_panel(w.a, f"/tickets/{w.ta.id}"), headers=w.h["m"])
        assert r.status_code == 200, r.text
        got = [(m["sender"], m["sender_name"], m["body"]) for m in r.json()["messages"]]
        assert got == [("customer", "ca", "سلام"), ("platform", None, "پاسخ مدیر")]
        hidden = await c.get(_panel(w.a, f"/tickets/{w.ta.id}/messages/{note.id}/attachment"), headers=w.h["m"])
        assert hidden.status_code == 404
        assert (await c.get(_panel(w.a, f"/tickets/{uuid.uuid4()}"), headers=w.h["a"])).status_code == 404


async def test_the_list_is_paged_and_filtered():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        await _ticket(maker, w.a, w.ca, "A00002")
        await _ticket(maker, w.a, w.ca, "A00003", status="closed")
        first = (await c.get(_panel(w.a, "/tickets"), headers=w.h["a"], params={"limit": 2})).json()
        assert first["total"] == 3 and len(first["items"]) == 2
        rest = await _numbers(c, w.a, w.h["a"], limit=2, offset=2)
        assert sorted([i["number"] for i in first["items"]] + rest) == ["A00001", "A00002", "A00003"]
        assert await _numbers(c, w.a, w.h["a"], status="closed") == ["A00003"]
