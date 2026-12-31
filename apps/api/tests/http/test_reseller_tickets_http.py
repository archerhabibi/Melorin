"""A reseller reads and answers the tickets of his own store's customers, and nothing else."""

import uuid

from sqlalchemy import select

from _http import PASSWORD, add_user, api_client, totp_now
from melorin.core import events, settings_store
from melorin.kernel.models.identity import User
from melorin.kernel.models.stores import Store
from melorin.kernel.models.system import AuditEvent, OutboxEvent
from melorin.kernel.models.tickets import Ticket, TicketMessage
from test_reseller_routes_http import V1, _customer, _err, _panel, _world, public_dns  # noqa: F401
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


async def _messages(maker, ticket):
    async with maker() as s:
        q = select(TicketMessage).where(TicketMessage.ticket_id == ticket.id).order_by(TicketMessage.created_at)
        return [(m.body, m.is_staff, m.author_kind) for m in (await s.scalars(q)).all()]


async def test_reseller_and_platform_answer_in_one_conversation():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main, world=_team_world)
        url = _panel(w.a, f"/tickets/{w.ta.id}/messages")
        r = await c.post(url, headers=w.h["m"], json={"body": " پاسخ نماینده "})
        assert r.status_code == 201, r.text
        assert (r.json()["sender"], r.json()["sender_name"]) == ("reseller", "m")
        assert await _messages(maker, w.ta) == [("سلام", False, None), ("پاسخ نماینده", True, "reseller")]
        detail = (await c.get(_panel(w.a, f"/tickets/{w.ta.id}"), headers=w.h["a"])).json()
        assert detail["status"] == "answered" and [m["sender"] for m in detail["messages"]] == ["customer", "reseller"]
        async with maker() as s:
            row = await s.scalar(select(AuditEvent).where(AuditEvent.action == "ticket.replied"))
            assert row.actor_type == "reseller"
            queued = (await s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))).all()
            told = [(e.payload["user_id"], e.payload["store_id"]) for e in queued if e.payload["kind"] == "ticket_reply"]
            assert told == [(str(w.ca.id), str(w.a.id))]  # the customer, through this store, exactly once


async def test_another_reseller_cannot_answer_or_close():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        for tail, body in (("messages", {"body": "x"}), ("close", None)):
            path = f"/tickets/{w.ta.id}/{tail}"
            assert (await c.post(_panel(w.a, path), json=body)).status_code == 401
            assert (await c.post(_panel(w.a, path), headers=w.h["b"], json=body)).status_code == 403
            assert (await c.post(_panel(w.b, path), headers=w.h["b"], json=body)).status_code == 404
        assert await _messages(maker, w.ta) == [("سلام", False, None)]
        picture = await c.post(
            _panel(w.a, "/tickets/attachments"), headers=w.h["b"], files={"file": ("a.png", b"\x89PNG\r\n\x1a\n0", "image/png")}
        )
        assert picture.status_code == 403


async def test_a_picture_reply_then_closing_is_final():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        up = await c.post(
            _panel(w.a, "/tickets/attachments"), headers=w.h["a"], files={"file": ("a.png", b"\x89PNG\r\n\x1a\n0", "image/png")}
        )
        assert up.status_code == 201, up.text
        url = _panel(w.a, f"/tickets/{w.ta.id}")
        sent = await c.post(f"{url}/messages", headers=w.h["a"], json={"attachment_id": up.json()["id"]})
        assert sent.status_code == 201, sent.text
        assert (await c.get(f"{url}/messages/{sent.json()['id']}/attachment", headers=w.h["a"])).status_code == 200
        for _ in range(2):  # closing twice is harmless
            r = await c.post(f"{url}/close", headers=w.h["a"])
            assert r.status_code == 200 and r.json()["status"] == "closed", r.text
        late = await c.post(f"{url}/messages", headers=w.h["a"], json={"body": "دیر"})
        assert late.status_code == 409 and _err(late) == "TICKET_CLOSED"


async def _site_login(c, maker, *, store=None):
    """A new customer signed in on a website: the reseller store's own domain, or the Main Store when ``store`` is None."""
    host = {}
    if store is not None:
        host = {"Host": f"{store.slug}.example.com"}
        async with maker() as s:
            row = await s.get(Store, store.id)
            row.domain, row.site_enabled = host["Host"], True
            await s.commit()
    await add_user(maker, email="new@example.com")
    r = await c.post(f"{V1}/auth/password/login", headers=host, json={"email": "new@example.com", "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {**host, "Authorization": f"Bearer {r.json()['access_token']}"}


async def _told(maker):
    async with maker() as s:
        queued = (await s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))).all()
        return sorted(e.payload["user_id"] for e in queued if e.payload["kind"] == "store_ticket")


async def test_every_reseller_account_is_told_about_a_customer_message_and_nobody_else():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main, world=_team_world)
        h = await _site_login(c, maker, store=w.a)
        r = await c.post(f"{V1}/stores/{w.a.id}/tickets", headers=h, json={"subject": "قطعی", "body": "وصل نمی‌شود"})
        assert r.status_code == 201, r.text
        team = sorted([str(w.owner_a.id), str(w.manager.id)])
        assert await _told(maker) == team
        r = await c.post(f"{V1}/tickets/{r.json()['id']}/messages", headers=h, json={"body": "هنوز"})
        assert r.status_code == 200, r.text
        assert await _told(maker) == sorted(team * 2)


async def test_a_main_store_ticket_tells_no_reseller():
    async with api_client() as (c, maker, main):
        await _world(c, maker, main)
        h = await _site_login(c, maker)
        r = await c.post(f"{V1}/stores/{main.id}/tickets", headers=h, json={"subject": "سؤال", "body": "سلام"})
        assert r.status_code == 201, r.text
        assert await _told(maker) == []


async def _admin_session(c, maker, role):
    """An admin-panel session (password + TOTP) of a platform admin with one role."""
    user = await add_user(maker, email=f"{role}@example.com", admin=True, totp=True)
    async with maker() as s:
        (await s.get(User, user.id)).admin_roles = [role]
        await s.commit()
    r = await c.post(f"{V1}/auth/password/login", json={"email": user.email, "password": PASSWORD, "totp_code": totp_now()})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_an_admin_without_the_support_grant_cannot_read_tickets_through_the_store_panel():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        finance = await _admin_session(c, maker, "finance")  # may read resellers and the catalog, not tickets
        assert (await c.get(f"{V1}/admin/tickets", headers=finance)).status_code == 403
        own = f"/tickets/{w.ta.id}"
        for path in ("/tickets", own, f"{own}/messages/{w.ta.first}/attachment"):
            r = await c.get(_panel(w.a, path), headers=finance)
            assert r.status_code == 403 and _err(r) == "ADMIN_ROLE_FORBIDDEN", (path, r.text)


async def test_an_admin_with_the_support_grant_still_works_inside_the_store_panel():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        viewer, manager = await _admin_session(c, maker, "viewer"), await _admin_session(c, maker, "manager")
        url = _panel(w.a, f"/tickets/{w.ta.id}")
        assert await _numbers(c, w.a, viewer) == ["A00001"]
        refused = await c.post(f"{url}/messages", headers=viewer, json={"body": "x"})
        assert refused.status_code == 403 and _err(refused) == "ADMIN_ROLE_FORBIDDEN"
        sent = await c.post(f"{url}/messages", headers=manager, json={"body": "پاسخ"})
        assert sent.status_code == 201 and sent.json()["sender"] == "platform", sent.text


async def test_the_message_to_the_reseller_opens_the_ticket_only_in_the_stores_own_bot():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        h = await _site_login(c, maker, store=w.a)
        # without its own bot the button would reach a bot that lacks it; with the platform switch off the store bot refuses it
        for bot_token, managed in ((None, True), ("encrypted-token", False), ("encrypted-token", True)):
            async with maker() as s:
                (await s.get(Store, w.a.id)).bot_token_enc = bot_token
                await settings_store.set_value(s, settings_store.BOT_MANAGEMENT, managed)
                await s.commit()
            r = await c.post(f"{V1}/stores/{w.a.id}/tickets", headers=h, json={"subject": "قطعی", "body": "وصل نمی‌شود"})
            assert r.status_code == 201, r.text
            async with maker() as s:
                queued = (await s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))).all()
                told = [e.payload for e in queued if f"#{r.json()['number']}" in e.payload["title"]]
            assert len(told) == 1
            taps = [b["callback_data"] for row in told[0].get("reply_markup", {}).get("inline_keyboard", []) for b in row]
            assert taps == ([f"ctv:{r.json()['id']}"] if bot_token and managed else [])
            assert (settings_store.WEB_PANEL_HINT in told[0]["body"]) is not managed


async def test_the_shared_ticket_routes_ask_an_admin_session_for_the_support_grant():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        finance, viewer = await _admin_session(c, maker, "finance"), await _admin_session(c, maker, "viewer")
        url, picture = f"{V1}/tickets/{w.ta.id}", f"{V1}/tickets/{w.ta.id}/messages/{w.ta.first}/attachment"
        for path in (url, f"{url}/messages", picture):  # no support grant at all
            r = await c.get(path, headers=finance)
            assert r.status_code == 403 and _err(r) == "ADMIN_ROLE_FORBIDDEN", (path, r.text)
        assert (await c.get(f"{url}/messages", headers=viewer)).status_code == 200  # read-only grant
        for who in (finance, viewer):
            for method, path, body in (
                ("POST", f"{url}/messages", {"body": "x"}),
                ("PATCH", url, {"status": "closed"}),
                ("PATCH", f"{url}/messages/{w.ta.first}", {"body": "x"}),
            ):
                r = await c.request(method, path, headers=who, json=body)
                assert r.status_code == 403 and _err(r) == "ADMIN_ROLE_FORBIDDEN", (method, path, r.text)
        assert await _messages(maker, w.ta) == [("سلام", False, None)]
        support = await _admin_session(c, maker, "support")
        sent = await c.post(f"{url}/messages", headers=support, json={"body": "پاسخ"})
        assert sent.status_code == 200 and sent.json()["sender"] == "platform", sent.text


async def test_a_customer_of_the_store_reaches_no_desk_and_no_other_customers_ticket():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        h = await _site_login(c, maker, store=w.a)  # another customer of the same store
        own = f"/tickets/{w.ta.id}"
        for method, path, body in (
            ("GET", "/tickets", None),
            ("GET", own, None),
            ("POST", f"{own}/messages", {"body": "x"}),
            ("POST", f"{own}/close", None),
        ):
            r = await c.request(method, _panel(w.a, path), headers=h, json=body)
            assert r.status_code == 403, (method, path, r.text)
        assert (await c.get(f"{V1}{own}", headers=h)).status_code == 404
        assert await _messages(maker, w.ta) == [("سلام", False, None)]


async def test_a_removed_additional_account_loses_the_desk_and_is_no_longer_told():
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main, world=_team_world)
        url = _panel(w.a, f"/tickets/{w.ta.id}")
        assert (await c.get(url, headers=w.h["m"])).status_code == 200
        removed = await c.delete(_panel(w.a, f"/team/{w.manager.id}"), headers=w.h["a"])
        assert removed.status_code == 200, removed.text
        for method, path, body in (("get", url, None), ("post", f"{url}/messages", {"body": "x"}), ("post", f"{url}/close", None)):
            r = await c.request(method, path, headers=w.h["m"], json=body)
            assert r.status_code == 403, (method, path, r.text)
        assert await _messages(maker, w.ta) == [("سلام", False, None)]
        h = await _site_login(c, maker, store=w.a)
        r = await c.post(f"{V1}/stores/{w.a.id}/tickets", headers=h, json={"subject": "قطعی", "body": "وصل نمی‌شود"})
        assert r.status_code == 201, r.text
        assert await _told(maker) == [str(w.owner_a.id)]


async def test_a_reseller_can_neither_attach_nor_fetch_a_picture_that_is_not_part_of_his_thread():
    png = {"file": ("a.png", b"\x89PNG\r\n\x1a\n0", "image/png")}
    async with api_client() as (c, maker, main):
        w = await _two_stores(c, maker, main)
        theirs = await c.post(_panel(w.b, "/tickets/attachments"), headers=w.h["b"], files=png)
        sent = await c.post(_panel(w.b, f"/tickets/{w.tb.id}/messages"), headers=w.h["b"], json={"attachment_id": theirs.json()["id"]})
        assert sent.status_code == 201, sent.text
        stolen = await c.post(_panel(w.a, f"/tickets/{w.ta.id}/messages"), headers=w.h["a"], json={"attachment_id": theirs.json()["id"]})
        assert stolen.status_code == 404, stolen.text  # not the sender's upload
        other = await c.get(_panel(w.a, f"/tickets/{w.ta.id}/messages/{sent.json()['id']}/attachment"), headers=w.h["a"])
        assert other.status_code == 404, other.text  # his own ticket id with another store's message id
        assert await _messages(maker, w.ta) == [("سلام", False, None)]
