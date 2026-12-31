"""The platform switch for «🏪 مدیریت فروشگاه»: while Core refuses the owner, the store bot shows no management and says why."""

import json

import httpx
import pytest

from test_store_settings import Fake, bot, buttons, say  # noqa: F401  (the fixture)

OFF = "مدیریت فروشگاه در ربات غیرفعال است."
BUTTON = "🏪 مدیریت فروشگاه"


class Switch(Fake):
    def __init__(self):
        super().__init__()
        self.on, self.telegram = False, []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, path = str(request.url), request.url.path
        if "api.telegram.org" in url:
            self.telegram.append((url.rsplit("/", 1)[1], json.loads(request.content or b"{}")))
        elif "/reseller/" in path and not self.on:
            return httpx.Response(403, json={"error": {"code": "RESELLER_BOT_MANAGEMENT_OFF", "message": OFF}})
        elif path.endswith("/reseller/profile"):
            return httpx.Response(200, json={"store_name": "Shop"})
        return super().handler(request)


@pytest.fixture
def switch(bot):  # noqa: F811
    r, _ = bot
    fake = Switch()
    r.client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    return r, fake


def keyboard_of(message):
    return [b["text"] for row in (message.get("reply_markup") or {}).get("keyboard", []) for b in row]


def commands(fake, method):
    return [body for name, body in fake.telegram if name == method]


def test_off_there_is_no_button_and_every_way_in_says_why(switch):
    r, fake = switch
    say(r, "/start")
    assert BUTTON not in keyboard_of(fake.sent[-1])
    for text in (BUTTON, "/manage", "/allaccounts", "/usage", "/report", "/payments", "/prices", "/inbox"):
        say(r, text)
        assert fake.sent[-1]["text"] == f"⚠️ {OFF}", text
    assert not fake.writes and not commands(fake, "setMyCommands")
    assert len(commands(fake, "deleteMyCommands")) == 1  # once per chat, not at every message


def test_switching_it_on_and_off_is_picked_up_without_a_restart(switch):
    r, fake = switch
    say(r, "/start")
    fake.on = True
    say(r, "/start")
    assert BUTTON in keyboard_of(fake.sent[-1]) and commands(fake, "setMyCommands")
    fake.on = False
    say(r, BUTTON)  # the old keyboard is still on the screen: Core refuses, the answer says why
    assert fake.sent[-1]["text"] == f"⚠️ {OFF}"
