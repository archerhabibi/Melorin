"""The reseller answers and closes tickets in his bot, and a half-written answer never catches an unrelated message."""

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "telegram-main"))

from tgreseller.bot import ResellerTelegramRunner  # noqa: E402


class Fake:
    def __init__(self):
        self.sent, self.writes, self.uploads, self.owner, self.status, self.refuse = [], [], 0, True, "open", None

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, path = str(request.url), request.url.path
        if "api.telegram.org" in url:
            if url.endswith("/getFile"):
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "p/x.jpg", "file_size": 3}})
            if "/file/bot" in url:
                return httpx.Response(200, content=b"img")
            if url.endswith(("/sendMessage", "/editMessageText")):
                self.sent.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {}})
        if "/stores/by-slug/" in path:
            return httpx.Response(200, json={"id": "s1", "name": "Shop", "bot_messages": {}})
        if path.endswith("/auth/telegram/bot"):
            return httpx.Response(200, json={"access_token": "A", "refresh_token": "R"})
        if path.endswith("/reseller/profile"):
            return httpx.Response(200 if self.owner else 403, json={})
        if path.endswith("/reseller/tickets/attachments"):
            self.uploads += 1
            return httpx.Response(201, json={"id": "att1"})
        if request.method == "POST" and "/reseller/tickets/" in path:
            if self.refuse:
                return httpx.Response(409, json={"error": {"code": "TICKET_CLOSED", "message": self.refuse}})
            self.writes.append((path.split("/reseller/tickets/")[-1], json.loads(request.content or b"null")))
            return httpx.Response(201, json={})
        if path.endswith("/reseller/tickets/t1"):
            customer = {"user_id": "u", "name": "Ali", "email": None, "telegram_id": "55"}
            return httpx.Response(200, json={"id": "t1", "number": "AB", "subject": "s", "status": self.status,
                                             "customer": customer, "messages": []})
        return httpx.Response(404, json={})


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setenv("MELORIN_CORE_URL", "http://core")
    monkeypatch.setenv("MELORIN_BOT_SERVICE_SECRET", "sek")
    monkeypatch.setenv("MELORIN_TELEGRAM_OFFSET_FILE", str(tmp_path / "o.json"))
    r, fake = ResellerTelegramRunner(token="1:x", slug="shop"), Fake()
    r.client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    return r, fake


_uid = iter(range(1, 10_000))


def send(r, **content):
    message = {"chat": {"id": 9}, "from": {"id": 7}, "message_id": next(_uid), **content}
    asyncio.run(r.handle({"update_id": next(_uid), "message": message}))


def press(r, data):
    callback = {"id": "c", "from": {"id": 7}, "data": data, "message": {"chat": {"id": 9}, "message_id": 5}}
    asyncio.run(r.handle({"update_id": next(_uid), "callback_query": callback}))


def buttons(fake):
    return [b.get("callback_data") for row in fake.sent[-1]["reply_markup"]["inline_keyboard"] for b in row]


def desk(r):
    return (r.state.get("9") or {}).get("desk")


def test_one_text_is_one_answer(bot):
    r, fake = bot
    press(r, "ctv:t1")
    assert {"ctr:t1", "ctc:t1"} <= set(buttons(fake))
    press(r, "ctr:t1")
    send(r, text="درست شد")
    send(r, text="این دیگر برای مشتری نیست")
    assert fake.writes == [("t1/messages", {"body": "درست شد"})] and desk(r) is None


def test_a_picture_with_a_caption_is_uploaded_and_answers(bot):
    r, fake = bot
    press(r, "ctr:t1")
    send(r, photo=[{"file_id": "f", "file_unique_id": "u"}], caption="ببینید")
    assert fake.uploads == 1 and fake.writes == [("t1/messages", {"body": "ببینید", "attachment_id": "att1"})]
    assert desk(r) is None


@pytest.mark.parametrize("leave", ["command", "cancel", "button", "other_ticket_screen", "menu"])
def test_leaving_the_answer_drops_it(bot, leave):
    r, fake = bot
    press(r, "ctr:t1")
    if leave == "command":
        send(r, text="/help")
    elif leave == "cancel":
        send(r, text="/cancel")
    elif leave == "button":
        press(r, "ctv:t1")
    elif leave == "other_ticket_screen":
        press(r, "ctc:t1")
    else:
        send(r, text="🎧 پشتیبانی")  # a main menu button: what follows belongs to the owner's own ticket, not to the desk
    assert desk(r) is None
    send(r, text="سلام")
    assert not [w for w in fake.writes if w[0] == "t1/messages"]


def test_closing_asks_first_and_a_closed_ticket_offers_no_answer(bot):
    r, fake = bot
    press(r, "ctc:t1")
    assert fake.writes == [] and buttons(fake)[0] == "ctcy:t1"
    press(r, "ctcy:t1")
    assert fake.writes == [("t1/close", None)]
    fake.status = "closed"
    press(r, "ctv:t1")
    assert "ctr:t1" not in buttons(fake) and "ctc:t1" not in buttons(fake)
    press(r, "ctr:t1")  # an old button
    assert desk(r) is None


def test_a_refused_answer_does_not_stay_open(bot):
    r, fake = bot
    press(r, "ctr:t1")
    fake.refuse = "این تیکت بسته شده است."
    send(r, text="دیر رسید")
    assert desk(r) is None and "این تیکت بسته شده است." in fake.sent[-1]["text"]


def test_a_stranger_can_neither_answer_nor_close(bot):
    r, fake = bot
    fake.owner = False
    for data in ("ctr:t1", "ctc:t1", "ctcy:t1"):
        press(r, data)
    send(r, text="سلام")
    assert fake.writes == [] and desk(r) is None
