"""The /start greeting shows the store's own logo as the welcome picture, and is the plain text welcome whenever that is not possible."""

import sys
import time
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runner import TelegramRunner  # noqa: E402
from tgmain.client import CAPTION_MAX, LOGO_MAX_BYTES, STORE_CACHE_SECONDS, Ctx  # noqa: E402

CORE = "http://core.invalid"
STORE_ID = "0b1f6c1e-1111-2222-3333-123456789012"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
LOGO_PATH = f"/api/v1/stores/{STORE_ID}/logo/512?v=v1abc"


def store(**over):
    logo = {
        "version": "v1abc",
        "favicon_url": f"/api/v1/stores/{STORE_ID}/logo/32?v=v1abc",
        "url": f"/api/v1/stores/{STORE_ID}/logo/64?v=v1abc",
        "url_2x": f"/api/v1/stores/{STORE_ID}/logo/128?v=v1abc",
        "apple_touch_url": f"/api/v1/stores/{STORE_ID}/logo/180?v=v1abc",
        "large_url": LOGO_PATH,
    }
    return {"id": STORE_ID, "name": "Paris VPN", "logo": logo, **over}


class Net:
    """A fake network: Core's store + logo routes and Telegram's sendPhoto / sendMessage, with every request recorded."""

    def __init__(self, *, logo_response=None, photo_status=200):
        self.requests: list[httpx.Request] = []
        self.logo_response = logo_response or httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        self.photo_status = photo_status
        self.store = store()

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == f"{CORE}/api/v1/stores/main":
            return httpx.Response(200, json=self.store)
        if url == f"{CORE}{LOGO_PATH}" or "/logo/512" in url:
            return self.logo_response
        if url.endswith("/sendPhoto"):
            return httpx.Response(self.photo_status, json={"ok": self.photo_status == 200, "result": {}, "description": "x"})
        if url.endswith("/sendMessage"):
            return httpx.Response(200, json={"ok": True, "result": {}})
        return httpx.Response(404)

    def to(self, suffix):
        return [r for r in self.requests if str(r.url).endswith(suffix)]


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setenv("MELORIN_CORE_URL", CORE)
    monkeypatch.setenv("MELORIN_BOT_SERVICE_SECRET", "s" * 32)
    return TelegramRunner(token="123:abc", offset_file=tmp_path / "offset.json")


def wire(runner, net):
    runner.client = httpx.AsyncClient(transport=httpx.MockTransport(net.handler))


async def welcome(runner, text="به Paris VPN خوش آمدید 👋"):
    await runner.send_welcome(777, text)


@pytest.mark.asyncio
async def test_a_store_with_a_logo_gets_the_logo_as_the_welcome_picture_with_the_menu_attached(runner):
    net = Net()
    wire(runner, net)
    await welcome(runner)
    photo = net.to("/sendPhoto")
    assert len(photo) == 1 and not net.to("/sendMessage")  # one picture, no second text message
    body = photo[0].content
    assert PNG in body and b'name="photo"' in body
    assert "به Paris VPN خوش آمدید".encode() in body  # the welcome text is the caption
    assert b'"keyboard"' in body  # the main menu (a reply keyboard) is attached to the picture


@pytest.mark.asyncio
async def test_the_logo_request_carries_the_bot_secret_so_a_store_with_its_website_off_still_has_its_logo(runner):
    net = Net()
    wire(runner, net)
    await welcome(runner)
    (req,) = [r for r in net.requests if "/logo/512" in str(r.url)]
    assert req.headers["x-bot-secret"] == "s" * 32
    assert str(req.url) == f"{CORE}{LOGO_PATH}"


@pytest.mark.asyncio
async def test_the_caption_is_html_escaped_so_a_store_name_cannot_break_the_message(runner):
    net = Net()
    wire(runner, net)
    await welcome(runner, "به A<b>&Co خوش آمدید")
    body = net.to("/sendPhoto")[0].content
    assert b"A&lt;b&gt;&amp;Co" in body and b"A<b>" not in body


@pytest.mark.asyncio
async def test_the_picture_is_downloaded_once_per_logo_version(runner):
    net = Net()
    wire(runner, net)
    await welcome(runner)
    await welcome(runner)
    assert len([r for r in net.requests if "/logo/512" in str(r.url)]) == 1
    assert len(net.to("/sendPhoto")) == 2
    # the owner uploads a new logo: once the cached store answer expires the new version is fetched
    net.store = store(logo={**store()["logo"], "version": "v2def", "large_url": f"/api/v1/stores/{STORE_ID}/logo/512?v=v2def"})
    runner._store_at = time.monotonic() - STORE_CACHE_SECONDS - 1
    await welcome(runner)
    assert len([r for r in net.requests if "/logo/512" in str(r.url)]) == 2


@pytest.mark.asyncio
async def test_a_store_without_a_logo_gets_the_plain_text_welcome_and_no_logo_request(runner):
    net = Net()
    net.store = store(logo=None)
    wire(runner, net)
    await welcome(runner)
    assert not net.to("/sendPhoto") and len(net.to("/sendMessage")) == 1
    assert not [r for r in net.requests if "/logo/" in str(r.url)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_logo",
    [
        {"version": "v1", "large_url": "https://evil.example/api/v1/stores/x/logo/512?v=v1"},  # another host
        {"version": "v1", "large_url": "//evil.example/api/v1/stores/x/logo/512?v=v1"},
        {"version": "v1", "large_url": "/uploads/logo.png"},  # not Core's logo path
        {"version": "v1", "large_url": f"/api/v1/stores/{STORE_ID}/logo/64?v=v1"},  # not the 512 rendition
        {"version": "v1", "large_url": "/api/v1/stores/x/logo/512?v=v1&u=http://evil.example"},
        {"version": "v1"},
        {"large_url": LOGO_PATH},
        "not-a-dict",
    ],
)
async def test_only_cores_own_logo_path_is_ever_fetched(runner, bad_logo):
    net = Net()
    net.store = store(logo=bad_logo)
    wire(runner, net)
    await welcome(runner)
    assert not [r for r in net.requests if "/logo/" in str(r.url) or "evil" in str(r.url)]
    assert not net.to("/sendPhoto") and len(net.to("/sendMessage")) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(500),
        httpx.Response(200, content=PNG, headers={"content-type": "text/html"}),  # not an image
        httpx.Response(200, content=b"<html>not a png</html>", headers={"content-type": "image/png"}),  # wrong bytes
        httpx.Response(200, content=b"", headers={"content-type": "image/png"}),
        httpx.Response(200, content=PNG + b"\x00" * LOGO_MAX_BYTES, headers={"content-type": "image/png"}),  # absurdly large
    ],
)
async def test_an_unusable_logo_download_falls_back_to_the_text_welcome(runner, response):
    net = Net(logo_response=response)
    wire(runner, net)
    await welcome(runner)
    assert not net.to("/sendPhoto") and len(net.to("/sendMessage")) == 1


@pytest.mark.asyncio
async def test_a_refusal_from_telegram_falls_back_to_the_text_welcome(runner):
    net = Net(photo_status=400)
    wire(runner, net)
    await welcome(runner)
    assert len(net.to("/sendPhoto")) >= 1 and len(net.to("/sendMessage")) == 1


@pytest.mark.asyncio
async def test_a_text_too_long_for_a_caption_is_sent_as_text(runner):
    net = Net()
    wire(runner, net)
    await welcome(runner, "خ" * (CAPTION_MAX + 1))
    assert not net.to("/sendPhoto") and len(net.to("/sendMessage")) == 1


@pytest.mark.asyncio
async def test_main_store_info_refreshes_and_keeps_the_last_answer_when_core_is_briefly_down(runner):
    net = Net()
    wire(runner, net)
    assert (await runner.store_info())["name"] == "Paris VPN"
    net.store = store(name="Berlin VPN")
    assert (await runner.store_info())["name"] == "Paris VPN"  # still cached
    runner._store_at = time.monotonic() - STORE_CACHE_SECONDS - 1
    assert (await runner.store_info())["name"] == "Berlin VPN"  # a rename applies without a restart

    def down(request):
        raise httpx.ConnectError("core is down", request=request)

    runner.client = httpx.AsyncClient(transport=httpx.MockTransport(down))
    runner._store_at = time.monotonic() - STORE_CACHE_SECONDS - 1
    assert (await runner.store_info())["name"] == "Berlin VPN"  # stale but valid beats a broken bot


@pytest.mark.asyncio
async def test_start_greets_through_the_welcome_picture(runner):
    shown = []

    async def store_info():
        return {"id": STORE_ID, "name": "Paris VPN"}

    async def send_welcome(chat_id, text):
        shown.append((chat_id, text))

    async def cmd_home(ctx, arg):
        return None

    runner.store_info, runner.send_welcome, runner.cmd_home = store_info, send_welcome, cmd_home
    await runner.cmd_start(Ctx(777, {"id": 777}, {"access_token": "t"}, 1), "")
    assert shown == [(777, "به Paris VPN خوش آمدید 👋\nاز منوی زیر شروع کنید.")]
