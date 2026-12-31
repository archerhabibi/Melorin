"""The store's public settings, set for its website, are what its bot says too."""

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "telegram-main"))

from tgreseller.bot import ResellerTelegramRunner  # noqa: E402

PROMPT = "🎧 پیام خود را برای پشتیبانی بنویسید:"


class Fake:
    def __init__(self):
        self.sent, self.writes, self.refuse_url_buttons = [], [], False
        self.store = {"id": "s1", "name": "Shop", "bot_messages": None, "branding": None, "currency": "IRT"}

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, path = str(request.url), request.url.path
        body = json.loads(request.content) if request.content else None
        if "api.telegram.org" in url:
            if url.endswith("/sendMessage"):
                buttons = [b for row in (body.get("reply_markup") or {}).get("inline_keyboard", []) for b in row]
                if self.refuse_url_buttons and any("url" in b for b in buttons):
                    return httpx.Response(400, json={"ok": False, "description": "Bad Request: BUTTON_URL_INVALID"})
                self.sent.append(body)
            return httpx.Response(200, json={"ok": True, "result": {}})
        if "/stores/by-slug/" in path:
            return httpx.Response(200, json=self.store)
        if path.endswith("/auth/telegram/bot"):
            return httpx.Response(200, json={"access_token": "A", "refresh_token": "R"})
        if path.endswith("/reseller/profile"):
            return httpx.Response(403, json={})
        if request.method != "GET":
            self.writes.append((path, body))
            return httpx.Response(200, json={"id": "t1", "number": 1})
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


def buttons(message):
    return [b for row in (message.get("reply_markup") or {}).get("inline_keyboard", []) for b in row]


@pytest.mark.parametrize("link", ["https://t.me/shop_help", "tg://resolve?domain=shop_help"])
def test_support_shows_the_stores_text_contact_and_link(bot, link):
    r, fake = bot
    fake.store |= {"bot_messages": {"support": "همه‌روزه پاسخ می‌دهیم"}, "branding": {"contact": "021-1234", "support_url": link}}
    say(r, "🎧 پشتیبانی")
    message = fake.sent[-1]
    assert message["text"] == f"همه‌روزه پاسخ می‌دهیم\n\n📞 راه تماس: 021-1234\n\n{PROMPT}"
    [button] = buttons(message)
    assert button["url"] == link and "callback_data" not in button


def test_support_of_a_store_without_settings_only_asks_for_the_message(bot):
    r, fake = bot
    say(r, "🎧 پشتیبانی")
    assert fake.sent[-1]["text"] == PROMPT and "reply_markup" not in fake.sent[-1]


def test_a_link_telegram_refuses_as_a_button_is_sent_as_text(bot):
    r, fake = bot
    fake.store["branding"] = {"support_url": "https://help.invalid"}
    fake.refuse_url_buttons = True
    say(r, "🎧 پشتیبانی")
    assert fake.sent[-1]["text"] == f"🔗 https://help.invalid\n\n{PROMPT}" and not buttons(fake.sent[-1])
    assert r.state["9"]["new_ticket_subject"]  # the ticket is still being written


def test_start_without_a_welcome_text_introduces_the_store_like_its_website(bot):
    r, fake = bot
    fake.store["branding"] = {"headline": "اینترنت پایدار", "intro": "سرویس ماهانه\nبا تحویل فوری"}
    say(r, "/start")
    assert fake.sent[-1]["text"].startswith("به Shop خوش آمدید 👋\n\nاینترنت پایدار\nسرویس ماهانه\nبا تحویل فوری\n\nاز منوی زیر شروع کنید.")


@pytest.mark.parametrize(
    ("texts", "expected"),
    [({"welcome": "سلام دوست من"}, "سلام دوست من"), (None, "به Shop خوش آمدید 👋\nاز منوی زیر شروع کنید.")],
)
def test_the_stores_own_welcome_wins_and_the_default_is_unchanged(bot, texts, expected):
    r, fake = bot
    fake.store["bot_messages"] = texts
    if texts:
        fake.store["branding"] = {"headline": "اینترنت پایدار"}
    say(r, "/start")
    assert fake.sent[-1]["text"] == expected
