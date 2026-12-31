"""Executable Telegram flow tests with Telegram and Core both mocked (no network)."""

import asyncio
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parents[3]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Fake:
    def __init__(self):
        self.sent, self.core_calls = [], []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, body = str(request.url), (request.content or b"")
        if "api.telegram.org" in url:
            if url.endswith("/sendMessage"):
                self.sent.append(json.loads(body))
            return httpx.Response(200, json={"ok": True, "result": {}})
        path = request.url.path
        try:
            request_body = json.loads(body) if "application/json" in request.headers.get("content-type", "") else None
        except ValueError:
            request_body = None
        self.core_calls.append((request.method, path, dict(request.headers), request_body))
        if path == "/api/v1/stores/main":
            return httpx.Response(200, json={"id": "s1", "name": "Main"})
        if path == "/api/v1/stores/s1/wallet":
            return httpx.Response(200, json={"balance": 50000, "currency": "IRT"})
        if path == "/api/v1/stores/s1/vpn-accounts":
            return httpx.Response(
                200,
                json=[{"id": "acc-1", "status": "active"}, {"id": "acc-2", "status": "expired"}],
            )
        if path == "/api/v1/auth/telegram/bot":
            assert request.headers["x-bot-secret"] == "sek"
            return httpx.Response(200, json={"access_token": "A", "refresh_token": "R"})
        if path == "/api/v1/telegram/button-styles":  # public, secret-free styling download: no credentials are sent
            assert "authorization" not in request.headers and "x-bot-secret" not in request.headers
            return httpx.Response(200, json={"enabled": False, "inline": [], "reply": []})
        assert request.headers.get("authorization") == "Bearer A"
        if path == "/api/v1/stores/s1/checkout/quote":
            return httpx.Response(
                200,
                json={"unit_price": 100, "discount": 0, "total": 100, "currency": "IRR", "wallet_balance": 500, "sufficient_funds": True},
            )
        if path == "/api/v1/stores/s1/orders" and request.method == "POST":
            return httpx.Response(201, json={"number": "ORD-1", "status": "paid"})
        if path == "/api/v1/stores/s1/wallet/topups":
            return httpx.Response(
                200,
                json={"id": "p1", "amount": 5000, "currency": "IRR", "instructions": {"card_number": "6037", "holder": "X", "bank": "B"}},
            )
        if path == "/api/v1/stores/s1/tickets":
            return httpx.Response(403, json={"error": {"message": "ممنوع"}})
        return httpx.Response(404, json={})


@pytest.fixture
def runner(tmp_path, monkeypatch):
    for k, v in {
        "MELORIN_TELEGRAM_TOKEN": "tok",
        "MELORIN_CORE_URL": "http://core",
        "MELORIN_BOT_SERVICE_SECRET": "sek",
        "MELORIN_TELEGRAM_OFFSET_FILE": str(tmp_path / "o.json"),
    }.items():
        monkeypatch.setenv(k, v)
    mod = load("tg_main", "telegram-main/runner.py")
    r, fake = mod.TelegramRunner(), Fake()
    r.client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    return r, fake


def msg(text, uid=1):
    return {"update_id": uid, "message": {"chat": {"id": 9}, "from": {"id": 7, "first_name": "A"}, "text": text}}


def test_buy_callback_uses_replay_safe_idempotency_key(runner):
    r, fake = runner
    cb = {"update_id": 5, "callback_query": {"id": "cb42", "from": {"id": 7}, "data": "buy:prod1", "message": {"chat": {"id": 9}}}}
    asyncio.run(r.handle(cb))
    order = [c for c in fake.core_calls if c[1].endswith("/orders")][0]
    assert order[2]["idempotency-key"] == "tg-cb42"
    assert "ORD-1" in fake.sent[-1]["text"]


def test_topup_sets_receipt_state_and_shows_card(runner):
    r, fake = runner
    asyncio.run(r.handle(msg("/topup ۵۰۰۰")))
    assert "6037" in fake.sent[-1]["text"]
    assert r.state["9"]["receipt_payment"] == "p1"
    assert json.loads(r.state_file.read_text())["9"]["receipt_payment"] == "p1"


def test_core_error_is_reported_not_raised(runner):
    r, fake = runner
    asyncio.run(r.handle(msg("/ticket موضوع | متن")))
    assert "ممنوع" in fake.sent[-1]["text"]


def test_unknown_command_and_plain_text(runner):
    r, fake = runner
    asyncio.run(r.handle(msg("/nope")))
    assert "/help" in fake.sent[-1]["text"]


def test_reseller_runner_binds_store_by_slug(tmp_path, monkeypatch):
    for k, v in {
        "MELORIN_TELEGRAM_RESELLER_TOKEN": "rt",
        "MELORIN_CORE_URL": "http://core",
        "MELORIN_BOT_SERVICE_SECRET": "sek",
        "MELORIN_STORE_SLUG": "shop1",
        "MELORIN_TELEGRAM_OFFSET_FILE": str(tmp_path / "o.json"),
    }.items():
        monkeypatch.setenv(k, v)
    mod = load("tg_res", "telegram-reseller/runner.py")
    r = mod.ResellerTelegramRunner()
    seen = []

    def h(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"id": "rs1", "name": "Shop"})

    r.client = httpx.AsyncClient(transport=httpx.MockTransport(h))
    assert asyncio.run(r.store_info())["id"] == "rs1"
    assert seen == ["/api/v1/stores/by-slug/shop1"] and "/report" in r.commands and "rv" in r.callbacks


from types import SimpleNamespace


def test_topup_preserves_purchase_intent_in_server_request_and_bot_state(runner):
    r, fake = runner
    intent = {
        "kind": "purchase",
        "product_id": "product-1",
        "bundle_id": "bundle-1",
        "selected_destination_id": "destination-1",
        "account_name": "my-user",
        "coupon_code": "WELCOME",
    }
    r._merge_state(9, flow={"bundle": "bundle-1", "name": "my-user"}, purchase_intent=intent)
    ctx = SimpleNamespace(chat_id=9, user={"id": 7}, pair={"access_token": "A"}, update_id=88, idem="tg-88")
    asyncio.run(r.create_topup(ctx, 5_000))
    request = next(call for call in fake.core_calls if call[1] == "/api/v1/stores/s1/wallet/topups")
    assert request[3]["purchase_intent"] == intent
    assert r.state["9"]["purchase_intent"] == intent
    assert r.state["9"]["flow"] == {"bundle": "bundle-1", "name": "my-user"}
    assert r.state["9"]["receipt_payment"] == "p1"


def test_resume_callback_restores_saved_choices_and_requotes(runner):
    r, fake = runner
    intent = {
        "kind": "purchase",
        "product_id": "product-1",
        "bundle_id": "bundle-1",
        "selected_destination_id": "destination-1",
        "account_name": "my-user",
        "coupon_code": "WELCOME",
    }

    async def api(ctx, method, path, **kw):
        assert method == "GET" and path.endswith("/payments/payment-1/purchase-intent")
        return {"purchase_intent": intent}

    async def bundles():
        return [
            {"id": "bundle-1", "name": "Bundle", "naming_mode": "custom", "destinations": [{"id": "destination-1", "label": "Panel A"}]}
        ]

    seen = []

    async def show_quote(ctx, pid, *, coupon=None, renew=None):
        seen.append((pid, coupon, renew))

    r.api, r.bundles, r.show_quote = api, bundles, show_quote
    ctx = SimpleNamespace(chat_id=9, user={"id": 7}, pair={"access_token": "A"}, update_id=89, idem="tg-89")
    asyncio.run(r.cb_resume_purchase(ctx, "payment-1"))
    assert r.state["9"]["flow"]["destination"] == "destination-1"
    assert r.state["9"]["flow"]["name"] == "my-user"
    assert r.state["9"]["coupon"]["code"] == "WELCOME"
    assert seen == [("product-1", "WELCOME", None)]


def test_start_sends_one_welcome_with_the_existing_reply_menu(runner):
    r, _fake = runner
    sent = []

    async def send(chat_id, text, rows=None, *, reply=False, html=False):
        sent.append((chat_id, text, rows, reply, html))

    async def no_logo():
        return None

    async def forbidden_home(ctx, arg):
        raise AssertionError("/start must not send a second dashboard message")

    r.send = send
    r.logo_png = no_logo
    r.main_menu_rows = lambda chat_id: [["🛒 خرید اکانت", "💰 کیف پول و شارژ حساب"]]
    r.cmd_home = forbidden_home
    # cmd_start runs after core_login in the real update flow, so its context
    # must carry the authenticated Core access token.
    ctx = SimpleNamespace(
        chat_id=9,
        user={"first_name": "A&B"},
        pair={"access_token": "A"},
        update_id=90,
        idem="tg-90",
    )
    asyncio.run(r.cmd_start(ctx, ""))
    assert len(sent) == 1
    assert sent[0][2] == [["🛒 خرید اکانت", "💰 کیف پول و شارژ حساب"]]
    assert sent[0][3] is True
    assert "خوش آمدید" in sent[0][1]
    assert "50,000 تومان" in sent[0][1]
    assert "1 از 2" in sent[0][1]
    # send_welcome takes plain text (it escapes for the picture caption itself): markup or entities here reach the customer as-is.
    assert "سلام A&B" in sent[0][1]
    assert "<" not in sent[0][1] and "&amp;" not in sent[0][1]


def test_purchase_invoice_displays_volume_and_duration_from_core_quote(runner):
    r, _fake = runner
    shown = []
    r._merge_state(9, flow={"bundle": "bundle-1", "pname": "بسته ویژه", "plabel": "پنل الف", "name": "vpn_user"})

    async def api(ctx, method, path, **kwargs):
        if path.endswith("/checkout/quote"):
            return {
                "currency": "IRT",
                "unit_price": 750000,
                "discount": 0,
                "total": 750000,
                "wallet_balance": 800000,
                "sufficient_funds": True,
                "balance_after": 50000,
                "traffic_gb": 50,
                "duration_days": 30,
            }
        raise AssertionError(path)

    async def screen(ctx, text, rows=None):
        shown.append(text)

    r.api = api
    r.screen = screen
    ctx = SimpleNamespace(chat_id=9, user={"id": 7}, pair={}, update_id=91, idem="tg-91")
    asyncio.run(r.show_quote(ctx, "product-1"))
    assert "حجم سرویس" in shown[0] and "50 GB" in shown[0]
    assert "مدت سرویس" in shown[0] and "30 روز" in shown[0]


def test_reseller_start_is_one_message_and_default_rules_state_the_return_terms(tmp_path, monkeypatch):
    for k, v in {
        "MELORIN_TELEGRAM_RESELLER_TOKEN": "rt",
        "MELORIN_CORE_URL": "http://core",
        "MELORIN_BOT_SERVICE_SECRET": "sek",
        "MELORIN_STORE_SLUG": "shop1",
        "MELORIN_TELEGRAM_OFFSET_FILE": str(tmp_path / "o.json"),
    }.items():
        monkeypatch.setenv(k, v)
    r = load("tg_res_start", "telegram-reseller/runner.py").ResellerTelegramRunner()
    sent = []

    async def store_info():
        return {"id": "rs1", "name": "Shop"}

    async def is_owner(ctx):
        return False

    async def text_of(key):
        return None

    async def api(ctx, method, path, **kwargs):
        if path.endswith("/wallet"):
            return {"balance": 1000, "currency": "IRT"}
        if path.endswith("/return-rules"):
            return {"text": "TERMS-FROM-CORE"}
        return [{"status": "active"}]

    async def send_welcome(chat_id, text):
        sent.append(text)

    async def send(chat_id, text, *args, **kwargs):
        sent.append(text)

    async def forbidden_screen(*args, **kwargs):
        raise AssertionError("/start must not send a second dashboard message")

    r.store_info, r.is_owner, r.text_of, r.api = store_info, is_owner, text_of, api
    r.send_welcome, r.send, r.screen = send_welcome, send, forbidden_screen
    ctx = SimpleNamespace(chat_id=9, user={"first_name": "x"}, pair={})
    asyncio.run(r.cmd_start(ctx, ""))
    assert len(sent) == 1 and "1 از 1" in sent[0]
    asyncio.run(r.cmd_rules(ctx, ""))
    assert "TERMS-FROM-CORE" in sent[-1]
