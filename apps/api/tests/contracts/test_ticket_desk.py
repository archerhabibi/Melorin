"""Ticket desk: priority, internal notes, message editing, staff-reply notifications (migration 0015)."""

import types
import uuid
from pathlib import Path

import pytest
from _chan import admin_auth, auth_for
from _source import read_web_source
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

import melorin.models  # noqa: F401  (registers every table so FKs resolve)
from melorin.kernel.models.person import Person
from melorin.core import db, events
from melorin.core.errors import AppError
from melorin.modules.admin import tickets as admin_tickets
from melorin.kernel.models.identity import Identity, User
from melorin.kernel.models.stores import Store
from melorin.kernel.models.system import AuditEvent, OutboxEvent
from melorin.domain.ticket_state import ClosedTicketError
from melorin.modules.tickets import router as customer
from melorin.modules.tickets import service as ticket_service
from melorin.kernel.models.tickets import Ticket, TicketMessage
from melorin.modules.tickets.schemas import AddMessage, AdminAddMessage, AdminUpdateTicket, EditMessage, UpdateTicket

ROOT = Path(__file__).parents[2]
TABLES = [
    Person.__table__,
    User.__table__,
    Identity.__table__,
    Store.__table__,
    Ticket.__table__,
    TicketMessage.__table__,
    OutboxEvent.__table__,
    AuditEvent.__table__,
]


@pytest.fixture
async def world(tmp_path):
    db.configure(f"sqlite+aiosqlite:///{tmp_path}/tickets.db")
    async with db.engine().begin() as conn:
        await conn.run_sync(lambda c: db.Base.metadata.create_all(c, tables=TABLES))
    async with db.session_factory()() as s:
        cust = User(display_name="مشتری", email="c@example.com")
        staff = User(display_name="پشتیبان", email="a@example.com", is_super_admin=True)
        other = User(display_name="دیگری", email="o@example.com")
        store = Store(kind="main", name="Main", slug="main")
        s.add_all([cust, staff, other, store])
        await s.flush()
        t = Ticket(user_id=cust.id, store_id=store.id, number="AB23CD", subject="سلام", status="open", priority="normal")
        s.add(t)
        await s.flush()
        s.add(TicketMessage(ticket_id=t.id, author_id=cust.id, is_staff=False, body="کمک می‌خواهم"))
        await s.commit()
        yield types.SimpleNamespace(
            s=s,
            cust=cust,
            staff=staff,
            other=other,
            t=t,
            cust_auth=auth_for(cust, store),
            staff_auth=admin_auth(staff),
            other_auth=auth_for(other, store),
        )
    await db.engine().dispose()


async def test_admin_list_has_customer_priority_and_filters(world):
    rows = await admin_tickets.tickets(world.staff, world.s, status=None, priority=None, store_id=None, q=None)
    assert rows[0]["customer"]["email"] == "c@example.com" and rows[0]["priority"] == "normal" and rows[0]["message_count"] == 1
    assert rows[0]["last_message"] == "کمک می‌خواهم" and rows[0]["last_from_staff"] is False
    assert await admin_tickets.tickets(world.staff, world.s, status="closed", priority=None, store_id=None, q=None) == []
    assert len(await admin_tickets.tickets(world.staff, world.s, status=None, priority=None, store_id=None, q="ab23")) == 1


async def test_staff_reply_notifies_customer_and_internal_note_does_not(world):
    await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="یادداشت داخلی", internal=True), world.staff, world.s)
    assert (await world.s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))).first() is None
    await world.s.refresh(world.t)
    assert world.t.status == "open"

    out = await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="پاسخ شما"), world.staff, world.s)
    assert out["ticket_status"] == "answered" and out["is_internal"] is False
    ev = (await world.s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))).one()
    assert ev.payload["kind"] == "ticket_reply" and ev.payload["user_id"] == str(world.cust.id)


async def test_customer_never_sees_internal_notes(world):
    await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="فقط ادمین", internal=True), world.staff, world.s)
    await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="برای مشتری"), world.staff, world.s)
    mine = await customer.messages(world.t.id, world.cust_auth, world.s)
    assert [m.body for m in mine] == ["کمک می‌خواهم", "برای مشتری"]
    detail = await admin_tickets.ticket_detail(world.t.id, world.staff, world.s)
    assert [m["is_internal"] for m in detail["messages"]] == [False, True, False]
    assert detail["messages"][1]["author_name"] == "پشتیبان"
    assert [m["mine"] for m in detail["messages"]] == [False, True, True]


async def test_admin_can_edit_subject_priority_status_and_it_is_audited(world):
    row = await admin_tickets.update_ticket(
        world.t.id, AdminUpdateTicket(subject="موضوع جدید", priority="urgent", status="closed", department="billing"), world.staff, world.s
    )
    assert (row["subject"], row["priority"], row["status"], row["department"]) == ("موضوع جدید", "urgent", "closed", "billing")
    log = (await world.s.scalars(select(AuditEvent).where(AuditEvent.action == "ticket.admin_updated"))).one()
    assert log.data["before"]["priority"] == "normal" and log.data["after"]["priority"] == "urgent"


async def test_message_edit_is_author_only_and_stamped(world):
    first = (await customer.messages(world.t.id, world.cust_auth, world.s))[0]
    edited = await customer.edit_message(world.t.id, first.id, EditMessage(body="متن اصلاح‌شده"), world.cust_auth, world.s)
    assert edited.body == "متن اصلاح‌شده" and edited.edited_at is not None
    with pytest.raises(AppError):  # someone else's ticket is a 404, not a leak
        await customer.edit_message(world.t.id, first.id, EditMessage(body="x"), world.other_auth, world.s)
    with pytest.raises(AppError):  # staff cannot rewrite the customer's words
        await admin_tickets.ticket_edit_message(world.t.id, first.id, EditMessage(body="x"), world.staff, world.s)
    reply = await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="غلط"), world.staff, world.s)
    fixed = await admin_tickets.ticket_edit_message(world.t.id, uuid.UUID(reply["id"]), EditMessage(body="درست"), world.staff, world.s)
    assert fixed["body"] == "درست" and fixed["edited_at"]


async def test_admin_reply_and_edit_reject_whitespace_only_text(world):
    for body in ("   ", "\n\t "):
        with pytest.raises(AppError) as e:
            await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body=body), world.staff, world.s)
        assert e.value.status == 422
    reply = await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="پاسخ"), world.staff, world.s)
    with pytest.raises(AppError) as e:
        await admin_tickets.ticket_edit_message(world.t.id, uuid.UUID(reply["id"]), EditMessage(body="   "), world.staff, world.s)
    assert e.value.status == 422
    msgs = await customer.messages(world.t.id, world.staff_auth, world.s)
    assert [m.body for m in msgs][-1] == "پاسخ" and len(msgs) == 2


async def test_customer_can_rename_and_close(world):
    out = await customer.update_ticket(world.t.id, UpdateTicket(subject="عنوان تازه", priority="high"), world.cust_auth, world.s)
    assert out.subject == "عنوان تازه" and out.priority == "high"
    out = await customer.update_ticket(world.t.id, UpdateTicket(status="closed"), world.cust_auth, world.s)
    assert out.status == "closed"
    # closing a closed ticket again changes nothing and is not an error
    assert (await customer.update_ticket(world.t.id, UpdateTicket(status="closed"), world.cust_auth, world.s)).status == "closed"
    with pytest.raises(AppError):  # somebody else's ticket answers like a missing one
        await customer.update_ticket(world.t.id, UpdateTicket(subject="x" * 5), world.other_auth, world.s)


async def test_customer_asking_to_reopen_a_closed_ticket_gets_409_ticket_closed(world):
    """Not a generic schema error: the customer sees the same clear "closed is final" answer as for a reply."""
    await customer.update_ticket(world.t.id, UpdateTicket(status="closed"), world.cust_auth, world.s)
    for status in ("open", "answered"):
        with pytest.raises(AppError) as e:
            await customer.update_ticket(world.t.id, UpdateTicket(status=status), world.cust_auth, world.s)
        assert (e.value.status, e.value.code) == (409, "TICKET_CLOSED")
    await world.s.refresh(world.t)
    assert world.t.status == "closed"


async def test_customer_may_only_ask_for_closed_on_an_open_ticket(world):
    for status in ("open", "answered"):
        with pytest.raises(AppError) as e:
            await customer.update_ticket(world.t.id, UpdateTicket(status=status), world.cust_auth, world.s)
        assert (e.value.status, e.value.code) == (422, "TICKET_STATUS_NOT_ALLOWED")
    await world.s.refresh(world.t)
    assert world.t.status != "closed"


def test_customer_schema_rejects_unknown_statuses():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        UpdateTicket(status="pending")


async def _closed(world):
    await customer.update_ticket(world.t.id, UpdateTicket(status="closed"), world.cust_auth, world.s)
    await world.s.refresh(world.t)
    assert world.t.status == "closed"


async def _refused(coro):
    with pytest.raises(AppError) as e:
        await coro
    assert (e.value.status, e.value.code) == (409, "TICKET_CLOSED")


async def test_closed_ticket_cannot_be_changed_or_answered_by_the_customer(world):
    await _closed(world)
    first = (await customer.messages(world.t.id, world.cust_auth, world.s))[0]
    await _refused(customer.update_ticket(world.t.id, UpdateTicket(subject="عنوان دیگر"), world.cust_auth, world.s))
    await _refused(customer.update_ticket(world.t.id, UpdateTicket(priority="high"), world.cust_auth, world.s))
    await _refused(customer.add_message(world.t.id, AddMessage(body="هنوز مشکل دارم"), world.cust_auth, world.s))
    await _refused(customer.edit_message(world.t.id, first.id, EditMessage(body="بعد از بستن"), world.cust_auth, world.s))
    await world.s.refresh(world.t)
    assert (world.t.status, world.t.subject) == ("closed", "سلام")
    assert len(await customer.messages(world.t.id, world.cust_auth, world.s)) == 1


async def test_closed_ticket_cannot_be_reopened_or_answered_by_staff(world):
    await _closed(world)
    for status in ("open", "answered"):
        await _refused(admin_tickets.update_ticket(world.t.id, AdminUpdateTicket(status=status), world.staff, world.s))
    await _refused(admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="پاسخ دیرهنگام"), world.staff, world.s))
    await _refused(admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="پاسخ و باز", status="open"), world.staff, world.s))
    await _refused(customer.add_message(world.t.id, AddMessage(body="پاسخ از مسیر قدیمی"), world.staff_auth, world.s))
    # an internal note may not re-open it either
    await _refused(
        admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="یادداشت", internal=True, status="open"), world.staff, world.s)
    )
    await world.s.refresh(world.t)
    assert world.t.status == "closed"
    assert (await world.s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))).first() is None  # nobody was notified


async def test_closed_ticket_still_takes_an_internal_note_and_metadata_but_stays_closed(world):
    await _closed(world)
    note = await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="جمع‌بندی داخلی", internal=True), world.staff, world.s)
    assert note["is_internal"] and note["ticket_status"] == "closed"
    row = await admin_tickets.update_ticket(world.t.id, AdminUpdateTicket(priority="low", department="billing"), world.staff, world.s)
    assert (row["status"], row["priority"], row["department"]) == ("closed", "low", "billing")
    # staying closed is not a change; it is accepted quietly
    assert (await admin_tickets.update_ticket(world.t.id, AdminUpdateTicket(status="closed"), world.staff, world.s))["status"] == "closed"
    # the customer still sees only the customer-visible part of the thread
    assert len(await customer.messages(world.t.id, world.cust_auth, world.s)) == 1


async def test_staff_can_answer_and_close_in_one_step_and_it_is_then_final(world):
    out = await admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="حل شد", status="closed"), world.staff, world.s)
    assert out["ticket_status"] == "closed"
    await _refused(admin_tickets.update_ticket(world.t.id, AdminUpdateTicket(status="open"), world.staff, world.s))


async def test_customer_reply_reopens_and_staff_reply_via_legacy_endpoint_notifies(world):
    await admin_tickets.update_ticket(world.t.id, AdminUpdateTicket(status="answered"), world.staff, world.s)
    await customer.add_message(world.t.id, AddMessage(body="ممنون، یک سؤال دیگر"), world.cust_auth, world.s)
    await world.s.refresh(world.t)
    assert world.t.status == "open"
    await customer.add_message(world.t.id, AddMessage(body="جواب"), world.staff_auth, world.s)
    assert (await world.s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))).first() is not None


async def test_orm_guard_refuses_any_flush_that_takes_a_closed_ticket_out_of_closed(world):
    """The backstop under the service layer: even a code path that skips ``set_status`` cannot re-open a closed ticket."""
    await _closed(world)
    world.t.status = "open"  # what a forgotten code path would do
    with pytest.raises(ClosedTicketError):
        await world.s.flush()
    await world.s.rollback()
    await world.s.refresh(world.t)
    assert world.t.status == "closed"
    # closed -> closed (touching the row) and open <-> answered are still fine
    world.t.status = "closed"
    world.t.priority = "high"
    await world.s.flush()
    await world.s.rollback()


async def test_ticket_status_is_limited_to_the_three_known_values(world):
    world.t.status = "reopened"
    with pytest.raises(IntegrityError):
        await world.s.flush()
    await world.s.rollback()


async def test_locked_loader_returns_the_current_row_not_a_stale_copy(world):
    """A reply that raced a close must see ``closed``: the locked read refreshes a copy loaded earlier in the same request."""
    assert world.t.status == "open"  # the session holds an "open" copy
    async with db.engine().begin() as conn:  # another request closes the ticket meanwhile
        await conn.execute(update(Ticket).where(Ticket.id == world.t.id).values(status="closed"))
    fresh = await ticket_service.get_ticket_for_update(world.s, world.t.id)
    assert fresh is world.t and fresh.status == "closed"
    # and the customer endpoints, which use that loader, now refuse
    await _refused(customer.add_message(world.t.id, AddMessage(body="دیر رسید"), world.cust_auth, world.s))
    await _refused(admin_tickets.ticket_reply(world.t.id, AdminAddMessage(body="دیر رسید"), world.staff, world.s))
    await world.s.refresh(world.t)
    assert world.t.status == "closed"


def test_every_status_changing_endpoint_takes_the_row_lock():
    """No route may read the ticket without the lock when it can change the status or add a message."""
    router_src = (ROOT / "melorin/modules/tickets/router.py").read_text()
    admin_src = (ROOT / "melorin/modules/admin/tickets.py").read_text()
    for fn in ("update_ticket", "add_message", "edit_message"):
        body = router_src.split(f"async def {fn}(", 1)[1].split("\n@router.", 1)[0]
        assert "lock=True" in body, f"customer {fn} reads the ticket without the row lock"
    for fn in ("update_ticket", "ticket_reply", "ticket_edit_message"):
        body = admin_src.split(f"async def {fn}(", 1)[1].split("\n@router.", 1)[0]
        assert "get_ticket_for_update" in body, f"admin {fn} reads the ticket without the row lock"


# ---------------------------------------------------------------- Telegram bot (Core + Telegram mocked)
import asyncio  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402

import httpx  # noqa: E402

APPS = Path(__file__).parents[3]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, APPS / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _Core:
    def __init__(self):
        self.status = "answered"
        self.sent, self.calls = [], []
        self.msgs = [
            {"id": "m1", "is_staff": False, "body": "اینترنت وصل نمی‌شود", "edited_at": None},
            {"id": "m2", "is_staff": True, "body": "لطفاً آپدیت کنید", "edited_at": None},
        ]

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, body = str(request.url), (request.content or b"")
        if "api.telegram.org" in url:
            if url.endswith(("/sendMessage", "/editMessageText")):
                self.sent.append(json.loads(body))
            return httpx.Response(200, json={"ok": True, "result": {}})
        p, m = request.url.path, request.method
        self.calls.append((m, p, json.loads(body) if body else None))
        if p == "/api/v1/stores/main":
            return httpx.Response(200, json={"id": "s1", "name": "Main"})
        if p == "/api/v1/auth/telegram/bot":
            return httpx.Response(200, json={"access_token": "A", "refresh_token": "R"})
        tk = {"id": "t1", "number": "AB23CD", "subject": "قطعی", "status": self.status, "priority": "high"}
        if p == "/api/v1/stores/s1/tickets" and m == "GET":
            return httpx.Response(200, json=[tk])
        if p == "/api/v1/stores/s1/tickets" and m == "POST":
            return httpx.Response(201, json={**tk, "subject": json.loads(body)["subject"], "status": "open"})
        if p == "/api/v1/tickets/t1" and m == "GET":
            return httpx.Response(200, json=tk)
        if p == "/api/v1/tickets/t1/messages" and m == "GET":
            return httpx.Response(200, json=self.msgs)
        if p.startswith("/api/v1/tickets/t1") and m == "PATCH":
            return httpx.Response(200, json={**tk, **(json.loads(body) if "messages" not in p else {})})
        if p == "/api/v1/tickets/t1/messages" and m == "POST":
            return httpx.Response(200, json={})
        return httpx.Response(404, json={})


@pytest.fixture
def bot(tmp_path, monkeypatch):
    for k, v in {
        "MELORIN_TELEGRAM_TOKEN": "tok",
        "MELORIN_CORE_URL": "http://core",
        "MELORIN_BOT_SERVICE_SECRET": "sek",
        "MELORIN_TELEGRAM_OFFSET_FILE": str(tmp_path / "o.json"),
    }.items():
        monkeypatch.setenv(k, v)
    mod = _load("tg_main_n01", "telegram-main/runner.py")
    r, core = mod.TelegramRunner(), _Core()
    r.client = httpx.AsyncClient(transport=httpx.MockTransport(core.handler))
    return r, core


def _msg(text, uid=1):
    return {"update_id": uid, "message": {"chat": {"id": 9}, "from": {"id": 7, "first_name": "A"}, "text": text}}


def _cb(data, uid=2):
    return {
        "update_id": uid,
        "callback_query": {"id": f"cb{uid}", "from": {"id": 7}, "data": data, "message": {"chat": {"id": 9}, "message_id": 5}},
    }


def test_bot_ticket_list_shows_number_status_and_new_button(bot):
    r, core = bot
    asyncio.run(r.handle(_msg("/tickets")))
    out = core.sent[-1]
    flat = [b for row in out["reply_markup"]["inline_keyboard"] for b in row]
    assert any("#AB23CD" in b["text"] and "🟢" in b["text"] and b["callback_data"] == "ticket:t1" for b in flat)
    assert any(b["callback_data"] == "tnew:1" for b in flat)


def test_bot_ticket_view_offers_reply_edit_rename_close(bot):
    r, core = bot
    asyncio.run(r.handle(_cb("ticket:t1")))
    out = core.sent[-1]
    assert "#AB23CD" in out["text"] and "لطفاً آپدیت کنید" in out["text"] and "مهم" in out["text"]
    data = {b["callback_data"] for row in out["reply_markup"]["inline_keyboard"] for b in row}
    assert {"reply:t1", "tedit:t1", "tsubj:t1", "tclose:t1"} <= data


def test_bot_guided_new_ticket_asks_subject_then_body_and_reports_number(bot):
    r, core = bot
    asyncio.run(r.handle(_cb("tnew:1", 3)))
    asyncio.run(r.handle(_msg("اتصال قطع است", 4)))
    assert r.state["9"] == {"new_ticket_subject": "اتصال قطع است"}
    asyncio.run(r.handle(_msg("از دیشب وصل نمی‌شود", 5)))
    posted = [c for c in core.calls if c[0] == "POST" and c[1].endswith("/tickets")][0][2]
    assert posted == {"subject": "اتصال قطع است", "body": "از دیشب وصل نمی‌شود"}
    assert "#AB23CD" in core.sent[-1]["text"] and not r.state.get("9")


def test_bot_edit_my_last_message_patches_only_my_message(bot):
    r, core = bot
    asyncio.run(r.handle(_cb("tedit:t1", 6)))
    assert r.state["9"] == {"edit_ticket": "t1", "edit_msg": "m1"}  # m2 is staff and must never be targeted
    asyncio.run(r.handle(_msg("اینترنت همچنان وصل نمی‌شود", 7)))
    assert ("PATCH", "/api/v1/tickets/t1/messages/m1", {"body": "اینترنت همچنان وصل نمی‌شود"}) in core.calls


def test_bot_rename_and_close(bot):
    r, core = bot
    asyncio.run(r.handle(_cb("tsubj:t1", 8)))
    asyncio.run(r.handle(_msg("موضوع تازه", 9)))
    asyncio.run(r.handle(_cb("tclose:t1", 10)))  # only asks: closing is final
    assert [c[2] for c in core.calls if c[0] == "PATCH"] == [{"subject": "موضوع تازه"}]
    assert "tclosey:t1" in {b["callback_data"] for row in core.sent[-1]["reply_markup"]["inline_keyboard"] for b in row}
    asyncio.run(r.handle(_cb("tclosey:t1", 11)))
    assert [c[2] for c in core.calls if c[0] == "PATCH"] == [{"subject": "موضوع تازه"}, {"status": "closed"}]


def test_bot_closed_ticket_offers_a_new_ticket_not_a_reopen(bot):
    r, core = bot
    core.status = "closed"
    asyncio.run(r.handle(_cb("ticket:t1", 12)))
    out = core.sent[-1]
    data = {b["callback_data"] for row in out["reply_markup"]["inline_keyboard"] for b in row}
    assert "tnew:1" in data and not {"treopen:t1", "reply:t1", "tedit:t1", "tsubj:t1", "tclose:t1"} & data
    assert "دوباره باز نمی" in out["text"]
    # a stale button from an old message must do nothing at all
    asyncio.run(r.handle(_cb("treopen:t1", 13)))
    assert not [c for c in core.calls if c[0] == "PATCH"]


# ---------------------------------------------------------------- web front-ends
def test_web_ticket_screens_use_the_new_edit_endpoints():
    admin_ui = "".join(
        read_web_source(APPS / "admin-web" / "src" / name)
        for name in ("TicketsView.tsx", "TicketConversation.tsx", "TicketBubble.tsx", "TicketComposer.tsx", "ticketsShared.tsx")
    )
    for needle in ("/api/v1/admin/tickets", "/messages/${m.id}", 'method: "PATCH"', "internal", "ویرایش‌شده"):
        assert needle in admin_ui
    assert "TicketsView" in read_web_source(APPS / "admin-web" / "src" / "AdminExtra.tsx")
    # Dashboard.tsx was split into dashboard/* (T31); the ticket screens live in the parts
    store_src = APPS / "store-web" / "src"
    store_ui = read_web_source(store_src / "Dashboard.tsx") + "".join(
        read_web_source(p) for p in sorted((store_src / "dashboard").glob("*.tsx"))
    )
    for needle in ("/api/v1/tickets/${t.id}/messages/${m.id}", "ویرایش موضوع", "بستن تیکت"):
        assert needle in store_ui
