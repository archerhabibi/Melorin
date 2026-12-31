"""The owner runs a store without a website from the bot: card, texts, customer wallet and broadcast, each confirmed first."""

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "telegram-main"))

from tgreseller.bot import ResellerTelegramRunner  # noqa: E402

CUSTOMER = "11111111-1111-1111-1111-111111111111"
CARD = "6037991234567893"


class Fake:
    def __init__(self):
        self.shown, self.writes, self.owner, self.cards = [], [], True, []
        self.customers = [{"user_id": CUSTOMER, "display_name": "Ali", "email": None, "telegram_id": "55"}]
        self.store = {"id": "s1", "name": "Shop", "bot_messages": {"support": "old"}, "currency": "IRT"}

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, path = str(request.url), request.url.path
        body = json.loads(request.content) if request.content else None
        if "api.telegram.org" in url:
            if url.endswith(("/sendMessage", "/editMessageText")):
                self.shown.append(body)
            return httpx.Response(200, json={"ok": True, "result": {}})
        if "/stores/by-slug/" in path:
            return httpx.Response(200, json=self.store)
        if path.endswith("/auth/telegram/bot"):
            return httpx.Response(200, json={"access_token": "A", "refresh_token": "R"})
        if path.endswith("/reseller/profile"):
            return httpx.Response(200 if self.owner else 403, json={})
        if request.method != "GET":
            self.writes.append((request.method, path.split("/reseller/")[-1], body))
            return httpx.Response(200, json={"ok": True, "balance": 50000, "recipients": 1})
        if path.endswith("/payment-config"):
            return httpx.Response(200, json=self.cards)
        if path.endswith("/customers"):
            return httpx.Response(200, json=self.customers)
        if path.endswith("/broadcasts"):
            return httpx.Response(200, json={"audiences": [{"id": "customers", "label": "مشتریان فروشگاه من", "count": len(self.customers)}]})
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


def say(r, text):
    message = {"chat": {"id": 9}, "from": {"id": 7}, "text": text, "message_id": next(_uid)}
    asyncio.run(r.handle({"update_id": next(_uid), "message": message}))


def press(r, data):
    callback = {"id": "c", "from": {"id": 7}, "data": data, "message": {"chat": {"id": 9}, "message_id": 5}}
    asyncio.run(r.handle({"update_id": next(_uid), "callback_query": callback}))


def buttons(fake):
    return [b.get("callback_data") for row in fake.shown[-1]["reply_markup"]["inline_keyboard"] for b in row]


def own(r):
    return (r.state.get("9") or {}).get("own")


def confirm(r, fake):
    press(r, buttons(fake)[0])


def test_the_card_is_written_only_after_confirmation(bot):
    r, fake = bot
    press(r, "own:cardset")
    say(r, "1234")  # not a card number: asked again
    assert own(r)["step"] == "card_number"
    say(r, CARD)
    say(r, "علی رضایی")
    say(r, "-")
    assert fake.writes == [] and buttons(fake)[0].startswith("own:ok:")
    old = buttons(fake)[0]
    confirm(r, fake)
    public = {"card_number": CARD, "holder": "علی رضایی", "bank": ""}
    assert fake.writes == [("PUT", "payment-config/manual_card", {"is_enabled": True, "public_config": public})]
    press(r, old)  # a double tap writes nothing more
    assert len(fake.writes) == 1


def test_a_text_change_keeps_the_other_texts(bot):
    r, fake = bot
    press(r, "own:t:welcome")
    say(r, "سلام")
    confirm(r, fake)
    assert fake.writes == [("PATCH", "branding", {"bot_messages": {"welcome": "سلام"}})]


def test_customer_wallet_adjustment_carries_sign_reason_and_one_key(bot):
    r, fake = bot
    press(r, f"own:amt:-{CUSTOMER}")
    say(r, "۲۰,۰۰۰")
    say(r, "اصلاح واریز")
    confirm(r, fake)
    method, path, body = fake.writes[0]
    assert (method, path) == ("POST", f"customers/{CUSTOMER}/wallet")
    assert body["amount"] == -20000 and body["reason"] == "اصلاح واریز" and len(body["idempotency_key"]) >= 8


def test_broadcast_is_confirmed_first(bot):
    r, fake = bot
    press(r, "own:bc")
    say(r, "خبر")
    say(r, "متن خبر")
    assert fake.writes == []
    confirm(r, fake)
    assert fake.writes == [("POST", "broadcasts", {"title": "خبر", "body": "متن خبر"})]


@pytest.mark.parametrize("leave", ["/help", "🎧 پشتیبانی", "button"])
def test_leaving_drops_the_pending_input(bot, leave):
    r, fake = bot
    press(r, "own:t:welcome")
    press(r, "menu:home") if leave == "button" else say(r, leave)
    assert own(r) is None


def test_a_customer_cannot_use_the_owner_buttons(bot):
    r, fake = bot
    fake.owner = False
    press(r, "own:cardset")
    assert own(r) is None and fake.writes == [] and "دسترسی" in fake.shown[-1]["text"]


def test_store_without_customers_says_so_and_sends_nothing(bot):
    r, fake = bot
    fake.customers = []
    press(r, "own:wallet")
    assert "هنوز مشتری ندارد" in fake.shown[-1]["text"]
    press(r, "own:bc")
    say(r, "Title")
    say(r, "Body")
    assert "هنوز مشتری ندارد" in fake.shown[-1]["text"] and not fake.writes


def test_a_receipt_caption_names_the_payer_and_never_guesses():
    from tgreseller.bot import payer_line

    who = {"name": "Ali", "telegram_username": "ali", "telegram_id": "55", "email": None}
    assert payer_line({"payer": who}) == "👤 پرداخت‌کننده: Ali · @ali · شناسهٔ تلگرام 55"
    assert payer_line({"payer": None}) == payer_line({}) == "👤 پرداخت‌کننده: ثبت نشده"
