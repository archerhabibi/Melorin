"""The reseller reads his customers' tickets in his bot: what he sees and which Core route each button calls."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "telegram-main"))

from tgreseller.tickets import PAGE_SIZE, OwnerTicketsMixin, ticket_text  # noqa: E402

CTX = SimpleNamespace(chat_id=1)
BASE = "/api/v1/stores/s1/reseller/tickets"
CUSTOMER = {"user_id": "u1", "name": "<مینا>", "email": None, "telegram_id": "42"}
TICKET = {"id": "t1", "number": "AB12", "subject": "<b>قطعی</b>", "status": "open", "customer": CUSTOMER}


def message(i, sender="customer", **extra):
    return {"id": f"m{i}", "sender": sender, "sender_name": None, "body": f"پیام {i}", "attachment_id": None, **extra}


class Bot(OwnerTicketsMixin):
    def __init__(self, *, owner=True, answers=None):
        self.owner, self.answers, self.calls, self.screens, self.photos = owner, list(answers or []), [], [], []

    async def _owner_only(self, ctx):
        return self.owner

    async def store_info(self):
        return {"id": "s1"}

    async def api(self, ctx, method, path, json=None):
        self.calls.append((method, path, json))
        return self.answers.pop(0)

    async def api_file(self, ctx, path):
        self.calls.append(("FILE", path, None))
        return b"img", "image/png"

    async def screen(self, ctx, text, rows=None):
        self.screens.append((text, rows))

    async def send_photo(self, chat_id, data, caption, rows=None, **kw):
        self.photos.append(caption)


def buttons(bot):
    return [data for row in bot.screens[-1][1] for _label, data in row]


def test_the_list_opens_on_open_tickets_and_pages_on_the_server():
    bot = Bot(answers=[{"items": [TICKET] * PAGE_SIZE, "total": PAGE_SIZE + 3}, {"items": [TICKET] * 3, "total": PAGE_SIZE + 3}])
    asyncio.run(bot.cmd_inbox(CTX, ""))
    assert bot.calls[-1][1] == f"{BASE}?limit={PAGE_SIZE}&offset=0&status=open"
    assert f"ctl:open:{PAGE_SIZE}" in buttons(bot) and "ctv:t1" in buttons(bot)
    asyncio.run(bot.cb_desk_list(CTX, f"all:{PAGE_SIZE}"))
    assert bot.calls[-1][1] == f"{BASE}?limit={PAGE_SIZE}&offset={PAGE_SIZE}"
    assert "ctl:all:0" in buttons(bot) and f"ctl:all:{2 * PAGE_SIZE}" not in buttons(bot)


def test_an_emptied_page_falls_back_to_the_first_and_an_empty_list_says_so():
    bot = Bot(answers=[{"items": [], "total": 0}, {"items": [], "total": 0}])
    asyncio.run(bot.cb_desk_list(CTX, "open:16"))
    assert bot.calls[-1][1].endswith("offset=0&status=open") and "تیکتی در این بخش نیست" in bot.screens[-1][0]


def test_the_thread_names_each_sender_escapes_text_and_sends_the_customers_pictures():
    messages = [message(i) for i in range(7)] + [
        message(7, "platform"),
        message(8, "reseller", sender_name="رضا", attachment_id="a1"),
        message(9, body="<x>", attachment_id="a2"),
    ]
    bot = Bot(answers=[{**TICKET, "messages": messages}])
    asyncio.run(bot.cb_desk_view(CTX, "t1"))
    text = bot.screens[-1][0]
    assert "&lt;b&gt;قطعی" in text and "&lt;مینا&gt;" in text and "&lt;x&gt;" in text
    assert "🎧 مدیریت" in text and "🏪 فروشگاه · رضا" in text and "5 پیام قبلی" in text and "پیام 4\n" not in text
    assert [c for c in bot.calls if c[0] == "FILE"] == [("FILE", f"{BASE}/t1/messages/m9/attachment", None)]
    assert len(bot.photos) == 1


def test_a_long_thread_stays_under_the_telegram_limit():
    for char in ("ا", "<", "&"):  # escaping must not push a customer's text over the limit or split an entity
        text = ticket_text({**TICKET, "messages": [message(i, body=char * 5000) for i in range(9)]})
        assert len(text) < 4000 and "…" in text


def test_a_stranger_reaches_no_core_route():
    bot = Bot(owner=False)
    asyncio.run(bot.cmd_inbox(CTX, ""))
    asyncio.run(bot.cb_desk_view(CTX, "t1"))
    assert bot.calls == []


def test_a_ticket_flagged_important_is_marked_in_the_list_and_the_thread():
    flagged, plain = {**TICKET, "priority": "high"}, {**TICKET, "id": "t2", "priority": "normal"}
    bot = Bot(answers=[{"items": [flagged, plain], "total": 2}])
    asyncio.run(bot.cmd_inbox(CTX, ""))
    first, second = (row[0][0] for row in bot.screens[-1][1][:2])
    assert "❗" in first and "❗" not in second
    assert "اولویت: 🟠 مهم" in ticket_text({**flagged, "messages": []})
    assert "اولویت" not in ticket_text({**plain, "messages": []})
