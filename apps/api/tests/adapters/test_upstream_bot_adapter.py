"""Upstream-bot adapter: parser tests on the real screenshots' texts + a fake parent bot driving the full buy flow."""

import asyncio
import datetime as dt
import time
import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from melorin.core import db
from melorin.kernel.models.orders import Order
from melorin.modules.orders.provisioning import _clear_panel_operation_journal
from tests._db import make_order, make_product, make_store, make_user, open_schema_engine

from melorin.modules.panel_integrations.adapters.base import GB, AccountSpec, ErrorKind, PanelError
from melorin.modules.panel_integrations.adapters.upstream_bot import UpstreamBotAdapter, parsing, state
from melorin.modules.panel_integrations.adapters.upstream_bot.chat import Button, Msg

DELIVERY = (
    "🏷 نام اکانت: eg1_1068\n🔶 نوع اکانت: سرویس اقتصادی حجمی\n🔷 توضیحات: ماهانه 10 گیگ بدون محدودیت کاربر\n"
    "🟢 تاریخ خرید: 1405/08/02 03:18\n\n🔗 لینک اکانت:\nhttps://eg1.god-ping.monster:8443/sub/ZWcxXzEwNjgsMTc5Mjc5OTMzNgDdGXCyF56m?name=eg1_1068\n\n"
    "❗ برای کپی لینک روی کلیک کنید و فقط در برنامه Happ وارد کنید ❗"
)
CONFIRM = "سرویس انتخابی شما: همه نت ها اقتصادی\nحجم: 10 گیگ\nمدت: 1 ماهه\n\n❗ لطفا دقت کن بعد از زدن تایید خرید، مبلغ 60,000 تومان از حسابت کم خواهم کرد و قابل بازگشت نیست"


def test_parse_plan_labels():
    p = parsing.parse_plan_label("♨️ 10 گیگ یک ماهه 60,000 تومان")
    assert (p.traffic_gb, p.months, p.price) == (10, 1, 60000)
    p = parsing.parse_plan_label("♨️ ۱۰۰ گیگ سه ماهه ۳۴۵,۰۰۰ تومان")
    assert (p.traffic_gb, p.months, p.price) == (100, 3, 345000)
    assert parsing.parse_plan_label("🔙 برگشت به لیست سرویسها") is None


def test_parse_delivery_and_balance():
    r = parsing.parse_purchase_result(DELIVERY)
    assert r.name == "eg1_1068" and r.subscription_url.endswith("?name=eg1_1068") and r.subscription_url.startswith("https://eg1.god-ping")
    assert parsing.parse_purchase_result("خرید تایید شد ✅\nاسم اکانت eg1_1068") is None  # not the delivery message
    assert parsing.parse_balance("💵 موجودی حساب شما: 505,000 تومان") == 505000
    assert parsing.confirm_amount(CONFIRM) == 60000 and parsing.is_confirm_prompt(CONFIRM)


DETAIL = """🏷 نام اکانت: {name}
🔶 نوع اکانت: سرویس اقتصادی حجمی
🔷 توضیحات: 1 ماهه 10 گیگ بدون محدودیت کاربر

🟣 وضعیت: ✅ فعال
🟡 حجم مصرف شده: {used}
🔴 حجم باقیمانده: {left} گیگ
📆 تاریخ اتمام: 1405/09/02 03:51

زمان باقیمانده: 29 روز 23 ساعت و 48 دقیقه"""


RENEW_OPTIONS = "تمدید اکانت {name}\nحجم اولیه: 10 گیگ\n\n👇 لطفا حجم تمدید مورد نظرت رو انتخاب کن"
RENEW_CONFIRM = "تمدید اکانت {name} با حجم اولیه 10 گیگ\n\n❗ لطفا دقت کن بعد از زدن تایید تمدید، مبلغ {shown} تومان از حسابت کم خواهم کرد و قابل بازگشت نیست 😁"
RENEWED_DETAIL = DETAIL_RENEWED = (
    "🏷 نام اکانت: {name}\n🔶 نوع اکانت: سرویس اقتصادی حجمی\n🔷 توضیحات: ماهانه 10 گیگ بدون محدودیت کاربر\n"
    "🟢 تاریخ تمدید: {renewed}\n\n🟣 وضعیت: ✅ فعال\n🟡 حجم مصرف شده: 0\n🔴 حجم باقیمانده: 10 گیگ\n📆 تاریخ اتمام: {end}\n\n"
    "زمان باقیمانده: 30 روز 0 ساعت و 0 دقیقه"
)


class FakeParentBot:
    """State machine of the parent bot: reply-keyboard menu, buy flow, account search, refund (as in the screenshots/video)."""

    def __init__(
        self,
        price_on_confirm=60000,
        deliver=True,
        refund_offered=True,
        refund_ack=True,
        used_gb=0,
        balance=445000,
        renew_ack=True,
        renew_applies=True,
        renew_price=60000,
        renew_shown=0,
        stale_renew=False,
    ):
        self.balance, self.renew_ack, self.renew_applies, self.renew_price, self.renew_shown = (
            balance,
            renew_ack,
            renew_applies,
            renew_price,
            renew_shown,
        )
        self.stale_renew = stale_renew
        self.renewals = self.renew_confirms = 0
        self.renewed: dict[str, tuple[str, str]] = {}  # name -> (renewed_at, end) as the parent bot prints them
        self.msgs: list[Msg] = []
        self.n = 0
        self.price_on_confirm, self.deliver, self.refund_offered, self.refund_ack = price_on_confirm, deliver, refund_offered, refund_ack
        self.used_gb = used_gb
        self.accounts: dict[str, str] = {}  # name -> active | refunded
        self.purchases = self.refunds = self.starts = 0
        self.awaiting_name = False

    def _add(self, text, buttons=(), inline=True):
        self.n += 1
        self.msgs.append(
            Msg(self.n, text, [Button(t, t.encode() if inline else None, i, 0) for i, t in enumerate(buttons)], date_ts=time.time())
        )
        return self.msgs[-1]

    async def send_text(self, text):
        mid = self._add(text).id
        if text == "/start":
            self.starts += 1
            self.awaiting_name = False
            self._add("Welcome!\nلطفا یکی از گزینه های زیر رو انتخاب کن", ["🛍 خرید اکانت", "💗 خریدهای من", "قوانین خرید"], inline=False)
        elif "خرید اکانت" in text:
            self._add("وضعیت سرویسها", ["سرویس اقتصادی", "سرویس وایرگارد"])
        elif "خریدهای من" in text:
            self._add("حداکثر تا 20 خرید آخر در این لیست قابل نمایشه", list(self.accounts))
            self._add(
                "اگه میخای قبل از اینکه حجم تموم بشه ربات بهت پیام بفرسته...",
                ["اعلانهای فعال من", "🔍 جستجوی اکانت", "بازگشت به منو"],
                inline=False,
            )
        elif "جستجوی اکانت" in text:
            self.awaiting_name = True
            self._add("لطفا اسم اکانت رو دقیق و با حروف کوچیک بنویس و به ربات ارسال کن", ["❌ انصراف"])
        elif self.awaiting_name:
            self.awaiting_name = False
            if self.accounts.get(text) == "active":
                left = 10 - self.used_gb
                if text in self.renewed:
                    shown = RENEWED_DETAIL.format(name=text, renewed=self.renewed[text][0], end=self.renewed[text][1])
                else:
                    shown = DETAIL.format(name=text, used=self.used_gb, left=left)
                self._add(
                    shown,
                    ["🔁 تمدید اکانت", "⬆️ افزایش حجم", "🔗 دریافت لینک و QR", "⭕ مرجوعی اکانت"],
                )
            else:
                self._add("اکانت پیدا نشد")
        return mid

    async def click(self, msg, button):
        if button.data is None:
            await self.send_text(button.text)
        elif button.text == "سرویس اقتصادی":
            self._add("لیست سرویس اقتصادی", ["♨️ 10 گیگ یک ماهه 60,000 تومان", "♨️ 20 گیگ یک ماهه 90,000 تومان", "برگشت"])
        elif "10 گیگ" in button.text or "20 گیگ" in button.text:
            self._add(CONFIRM.replace("60,000", f"{self.price_on_confirm:,}"), ["📥 تایید خرید", "❌ انصراف"])
        elif "تایید خرید" in button.text and self.deliver:
            self.purchases += 1
            name = f"eg1_{1067 + self.purchases}"
            self.accounts[name] = "active"
            self._add(DELIVERY.replace("eg1_1068", name))
        elif "تمدید اکانت" in button.text and "تایید" not in button.text:
            name = next(n for n, st in self.accounts.items() if st == "active")
            if self.stale_renew:
                self._add("❗ زمان عملیات منقضی شده از اول باید بری", ["عملیات منقضی شده"])
                return
            self._add(f"💵 موجودی حساب شما: {self.balance:,} تومان")
            self._add(
                RENEW_OPTIONS.format(name=name),
                [
                    f"تمدید با حجم اولیه {self.renew_price} تومان",  # no thousands separator, as in the real bot
                    "تمدید و افزایش 10 گیگ 110,000 تومان",
                    "تمدید و افزایش 20 گیگ 210,000 تومان",
                    "❌ انصراف",
                ],
            )
        elif button.text.startswith("تمدید با حجم اولیه") or button.text.startswith("تمدید و افزایش"):
            name = next(n for n, st in self.accounts.items() if st == "active")
            self._add(RENEW_CONFIRM.format(name=name, shown=self.renew_shown), ["تایید تمدید اکانت", "🔙 برگشت"])
        elif "تایید تمدید" in button.text:
            name = next(n for n, st in self.accounts.items() if st == "active")
            self.renew_confirms += 1
            if self.renew_applies:
                self.renewals += 1
                self.balance -= self.renew_price
                self.renewed[name] = (f"1405/08/{10 + self.renewals:02d} 04:34", f"1405/09/{10 + self.renewals:02d} 04:34")
            if self.renew_ack and self.renew_applies:
                self._add(f"اکانت {name} رو با موفقیت تمدید کردم 😁✅", ["✅ عملیات موفق"])
                self._add(f"مبلغ {self.renew_price:,} تومان از حسابت کم کردم")
                self._add(f"موجودی حساب شما: {self.balance:,} تومان")
        elif "مرجوعی اکانت" in button.text:
            if self.refund_offered:
                self._add("شرایط مرجوعی، در اکانتهای حجمی مصرف حداکثر 3 روز و 5 درصد حجم...\nاکانتهای نامحدود فعلا غیر قابل مرجوع میباشد")
                self._add("اکانت x قابل مرجوع میباشد. آیا تایید میکنی؟", ["✅ تایید میکنم", "❌ انصراف"])
            else:
                self._add("مصرف اکانت بیش از 5 درصد است و قابل مرجوع نیست")
        elif "تایید میکنم" in button.text:
            name = next(n for n, st in self.accounts.items() if st == "active")
            self.accounts[name] = "refunded"
            self.refunds += 1
            if self.refund_ack:
                self._add(f"اکانت {name} رو با موفقیت مرجوع کردم ✅")
                self._add("مبلغ 60,000 تومان به حسابت بابت مرجوعی این کانت اضافه کردم")

    async def recent(self, limit=15):
        return list(reversed(self.msgs))[:limit]

    async def get(self, msg_id):
        return next((m for m in self.msgs if m.id == msg_id), None)

    async def close(self):
        pass


def make(bot, **cfg):
    config = {"max_price": 100000, "poll_interval": 0.01, "step_timeout": 1, "delivery_timeout": 0.2, **cfg}
    return UpstreamBotAdapter("https://t.me/AjdarNetPlusbot", {}, config, chat=bot)


def spec(name="Mel_10G1", gb=10, days=30, operation_id=None):
    return AccountSpec(name, dt.datetime.now(dt.UTC) + dt.timedelta(days=days), gb * GB, operation_id=operation_id)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    state._MEM.clear()
    state._LOCKS.clear()  # each async test has its own event loop
    monkeypatch.setattr(state, "_redis", lambda: None)


async def test_buy_flow_maps_upstream_name():
    bot = FakeParentBot()
    a = make(bot)
    pa = await a.create_account(spec())
    assert pa.ref == "eg1_1068" and pa.username == "Mel_10G1" and pa.subscription_url.startswith("https://eg1.god-ping")
    assert pa.traffic_limit_bytes == 10 * GB and bot.purchases == 1
    assert (await a.get_account("Mel_10G1")).ref == "eg1_1068"
    assert await a.get_account("nobody") is None


async def test_retry_never_pays_twice():
    bot = FakeParentBot()
    a = make(bot)
    await a.create_account(spec())
    await a.create_account(spec())  # provisioning retry of the same Melorin username
    assert bot.purchases == 1


async def test_order_scoped_lookup_does_not_fall_back_to_stale_redis_state(monkeypatch):
    async with open_schema_engine() as engine:
        maker = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(db, "session_factory", lambda: maker)
        async with maker() as session:
            user = await make_user(session)
            store = await make_store(session, owner=user)
            product = await make_product(session)
            order = await make_order(session, user=user, store=store, product=product, number="OPSTA1")
            operation_id = str(order.id)
            await session.commit()

        store_state = state._Store("ajdarnetplusbot")
        state._MEM[store_state._k("Mel_OPSTA1")] = '{"status":"pending","ref":"stale-old-order"}'
        monkeypatch.setattr(state, "_redis", lambda: None)
        assert await store_state.get("Mel_OPSTA1", operation_id=operation_id) is None


async def test_completion_clears_durable_journal_loaded_by_an_independent_session():
    async with open_schema_engine() as engine:
        maker = async_sessionmaker(engine, expire_on_commit=False)
        async with maker() as seed:
            user = await make_user(seed)
            store = await make_store(seed, owner=user)
            product = await make_product(seed)
            order = await make_order(seed, user=user, store=store, product=product, number="OPCLR1")
            order_id = order.id
            await seed.commit()

        async with maker() as provisioning_session:
            order = await provisioning_session.get(Order, order_id)
            assert order is not None and order.panel_operation_state is None
            async with maker() as adapter_session:
                durable_order = await adapter_session.get(Order, order_id)
                durable_order.panel_operation_state = {
                    "provider": "upstream_bot",
                    "bot": "ajdarnetplusbot",
                    "username": "Mel_OPCLR1",
                    "state": {"status": "active", "ref": "eg1_2001"},
                }
                await adapter_session.commit()

            # This is intentionally a pre-loaded Order object, mirroring provision_order's long-lived session.
            assert order.panel_operation_state is None
            await _clear_panel_operation_journal(provisioning_session, order)
            await provisioning_session.commit()

        async with maker() as verify:
            saved = await verify.get(Order, order_id)
            assert saved is not None and saved.panel_operation_state is None


async def test_corrupt_durable_order_journal_fails_closed(monkeypatch):
    async with open_schema_engine() as engine:
        maker = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(db, "session_factory", lambda: maker)
        async with maker() as session:
            user = await make_user(session)
            store = await make_store(session, owner=user)
            product = await make_product(session)
            order = await make_order(session, user=user, store=store, product=product, number="OPBAD1")
            operation_id = str(order.id)
            order.panel_operation_state = ["not", "an", "object"]
            await session.commit()

        with pytest.raises(PanelError) as exc:
            await state._Store("ajdarnetplusbot").get("Mel_OPBAD1", operation_id=operation_id)
        assert exc.value.kind == ErrorKind.UNKNOWN and "corrupt" in exc.value.message


async def test_order_scoped_purchase_journal_survives_adapter_restart_and_redis_flush(monkeypatch):
    async with open_schema_engine() as engine:
        maker = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(db, "session_factory", lambda: maker)
        async with maker() as session:
            user = await make_user(session)
            store = await make_store(session, owner=user)
            product = await make_product(session)
            order = await make_order(session, user=user, store=store, product=product, number="OP1234")
            operation_id = str(order.id)
            await session.commit()

        class SilentPaidBot(FakeParentBot):
            async def click(self, msg, button):
                if "تایید خرید" in button.text:
                    self.purchases += 1
                    self.accounts["eg1_1068"] = "active"
                    return
                return await super().click(msg, button)

        bot = SilentPaidBot()
        first = make(bot)
        request = spec(operation_id=operation_id)
        with pytest.raises(PanelError) as first_error:
            await first.create_account(request)
        assert first_error.value.kind == ErrorKind.UNKNOWN and bot.purchases == 1, first_error.value.message

        # Simulate both a worker restart (new adapter instance) and an empty Redis/process cache.
        state._MEM.clear()
        restarted = make(bot)
        with pytest.raises(PanelError) as waiting:
            await restarted.create_account(request)
        assert waiting.value.kind == ErrorKind.UNKNOWN and bot.purchases == 1

        # The late delivery is reconciled from the committed Order journal, without a second purchase.
        bot._add(DELIVERY)
        state._MEM.clear()
        recovered = await make(bot).create_account(request)
        assert recovered.ref == "eg1_1068" and bot.purchases == 1

        # Even another fresh adapter reads the durable completed state before consulting Redis.
        state._MEM.clear()
        again = await make(bot).create_account(request)
        assert again.ref == "eg1_1068" and bot.purchases == 1

        async with maker() as session:
            saved = await session.get(Order, uuid.UUID(operation_id))
            assert saved is not None
            assert saved.panel_operation_state["provider"] == "upstream_bot"
            assert saved.panel_operation_state["state"]["status"] == "active"

        with pytest.raises(PanelError) as wrong_username:
            await make(bot).store.get("different-melorin-account", operation_id=operation_id)
        assert wrong_username.value.kind == ErrorKind.UNKNOWN and "bound" in wrong_username.value.message


async def test_order_scoped_renewal_journal_survives_redis_flush_and_reconciles_without_repayment(monkeypatch):
    async with open_schema_engine() as engine:
        maker = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(db, "session_factory", lambda: maker)
        async with maker() as session:
            user = await make_user(session)
            store = await make_store(session, owner=user)
            product = await make_product(session)
            order = await make_order(session, user=user, store=store, product=product, number="OPREN1")
            operation_id = str(order.id)
            await session.commit()

        bot = FakeParentBot(renew_ack=False)
        adapter = make(bot)
        await adapter.create_account(spec())
        # Provisioning re-seeds the existing VpnAccount mapping before a renewal attempt.
        adapter.remember("Mel_10G1", "eg1_1068", "https://example.test/sub/eg1_1068")
        target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
        with pytest.raises(PanelError) as outcome:
            await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id=operation_id)
        assert outcome.value.kind == ErrorKind.UNKNOWN and bot.renew_confirms == 1, outcome.value.message

        async with maker() as session:
            saved = await session.get(Order, uuid.UUID(operation_id))
            assert saved is not None
            assert saved.panel_operation_state["state"]["renew_pending"] is True
            assert saved.panel_operation_state["state"]["renew_operation_key"] == f"op:{operation_id}"

        # A new worker has no process/Redis mapping. It settles the same provider operation by reading the journal.
        state._MEM.clear()
        recovered = await make(bot).reconcile_renewal("Mel_10G1", operation_id)
        assert recovered is not None and recovered.expire_at is not None
        assert bot.renew_confirms == 1

        async with maker() as session:
            saved = await session.get(Order, uuid.UUID(operation_id))
            journal = saved.panel_operation_state["state"]
            assert journal["renew_completed"][f"op:{operation_id}"] == 10 * GB
            assert "renew_started" not in journal and "renew_operation_key" not in journal


async def test_timeout_after_confirm_is_unknown_then_recovered():
    bot = FakeParentBot(deliver=False)
    a = make(bot)
    with pytest.raises(PanelError) as e:
        await a.create_account(spec())
    assert e.value.kind == ErrorKind.UNKNOWN
    assert (await a.store.get("Mel_10G1"))["status"] == "pending"
    bot.accounts["eg1_1068"] = "active"
    bot._add(DELIVERY)  # the parent bot answers late
    got = await a.get_account("Mel_10G1")
    assert got and got.ref == "eg1_1068"


async def test_price_mismatch_cancels_and_never_confirms():
    bot = FakeParentBot(price_on_confirm=90000)
    with pytest.raises(PanelError) as e:
        await make(bot).create_account(spec())
    assert e.value.kind == ErrorKind.PERMANENT and "mismatch" in e.value.message and bot.purchases == 0


async def test_requires_price_cap_and_known_plan():
    with pytest.raises(PanelError) as e:
        await make(FakeParentBot(), max_price=0).create_account(spec())
    assert "max_price" in e.value.message
    with pytest.raises(PanelError) as e:
        await make(FakeParentBot()).create_account(spec(gb=77))
    assert e.value.kind == ErrorKind.PERMANENT and "no plan" in e.value.message
    with pytest.raises(PanelError):
        await make(FakeParentBot(), max_price=50000).create_account(spec())  # 60,000 > cap


async def test_renew_can_be_switched_off():
    bot = FakeParentBot()
    a = make(bot, renew={"enabled": False})
    assert a.capabilities().extend is False and a.capabilities().suspend is False
    await a.create_account(spec())
    with pytest.raises(PanelError) as e:
        await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
    assert e.value.kind == ErrorKind.PERMANENT and "not enabled" in e.value.message and bot.renew_confirms == 0
    assert make(bot).capabilities().extend is True  # verified flow: on by default


async def test_remember_reseeds_mapping_from_panel_ref():
    bot = FakeParentBot()
    bot.accounts["eg1_77"] = "active"
    a = make(bot)
    a.remember("Mel_X", "eg1_77")
    assert (await a.get_account("Mel_X")).ref == "eg1_77"


def test_bad_base_url():
    with pytest.raises(PanelError):
        UpstreamBotAdapter("not a url!!", {}, {})


def test_parse_account_detail_and_jalali():
    d = parsing.parse_account_detail(DETAIL.format(name="eg1_1069", used=0, left=10))
    assert d.name == "eg1_1069" and d.status == "active" and d.used_bytes == 0 and d.remaining_bytes == 10 * GB
    assert d.expire_at == dt.datetime(2026, 11, 23, 0, 21, tzinfo=dt.UTC)  # 1405/09/02 03:51 Tehran (UTC+3:30)
    assert parsing.parse_jalali("1405/08/02 03:18") == dt.datetime(2026, 10, 23, 23, 48, tzinfo=dt.UTC)
    assert parsing.parse_jalali("1403/01/01") == dt.datetime(2024, 3, 19, 20, 30, tzinfo=dt.UTC)  # Nowruz 1403 = 2024-03-20
    assert parsing.parse_purchase_result(DETAIL.format(name="eg1_1069", used=0, left=10)) is None  # detail is not a delivery


def test_parse_refund_messages():
    assert parsing.is_refund_confirm_prompt("اکانت eg1_1069 قابل مرجوع میباشد. آیا تایید میکنی؟")
    assert not parsing.is_refund_confirm_prompt("اکانتهای نامحدود فعلا غیر قابل مرجوع میباشد")  # rules text, no confirm
    assert parsing.parse_refund_success("اکانت eg1_1069 رو با موفقیت مرجوع کردم")
    assert parsing.parse_refund_amount("مبلغ 60,000 تومان به حسابت بابت مرجوعی این کانت اضافه کردم") == 60000


async def test_live_read_uses_account_screen_and_is_cached():
    bot = FakeParentBot(used_gb=2)
    a = make(bot, status_ttl=300)
    await a.create_account(spec())
    got = await a.get_account("Mel_10G1")
    assert got.traffic_used_bytes == 2 * GB and got.traffic_limit_bytes == 10 * GB
    assert got.expire_at == dt.datetime(2026, 11, 23, 0, 21, tzinfo=dt.UTC) and got.status == "active"
    starts = bot.starts
    await a.get_account("Mel_10G1")
    assert bot.starts == starts  # served from cache inside status_ttl
    assert (await make(bot, status_ttl=0).get_account("Mel_10G1")).traffic_used_bytes == 2 * GB


async def test_unknown_account_is_missing_not_error():
    bot = FakeParentBot()
    a = make(bot, status_ttl=0)
    await a.create_account(spec())
    bot.accounts["eg1_1068"] = "refunded"
    assert await a.get_account("Mel_10G1") is None


async def test_refund_goes_through_the_parent_bot_and_is_idempotent():
    bot = FakeParentBot()
    a = make(bot)
    await a.create_account(spec())
    await a.revoke_account("Mel_10G1")
    assert bot.refunds == 1 and bot.accounts["eg1_1068"] == "refunded"
    d = await a.store.get("Mel_10G1")
    assert d["status"] == "revoked" and d["upstream_refunded"] and d["refund_amount"] == 60000
    await a.revoke_account("Mel_10G1")  # outbox retry
    assert bot.refunds == 1


async def test_refund_without_ack_is_unknown_then_settled_on_retry():
    bot = FakeParentBot(refund_ack=False)
    a = make(bot)
    await a.create_account(spec())
    with pytest.raises(PanelError) as e:
        await a.revoke_account("Mel_10G1")
    assert e.value.kind == ErrorKind.UNKNOWN and bot.refunds == 1
    await a.revoke_account("Mel_10G1")  # account is gone upstream and we had pressed confirm: it went through
    assert bot.refunds == 1 and (await a.store.get("Mel_10G1"))["status"] == "revoked"


async def test_refund_refused_by_parent_bot_is_permanent_with_reason():
    bot = FakeParentBot(refund_offered=False)
    a = make(bot)
    await a.create_account(spec())
    with pytest.raises(PanelError) as e:
        await a.revoke_account("Mel_10G1")
    assert e.value.kind == ErrorKind.PERMANENT and "5 درصد" in e.value.message and bot.refunds == 0


async def test_refund_of_unknown_or_unbought_account_is_a_noop():
    a = make(FakeParentBot())
    await a.revoke_account("never-bought")


# ----------------------------------------------------------------------------- renewal (تمدید), real screens of 24 Oct 2026
def test_parse_renew_screens_from_screenshots():
    o = parsing.parse_renew_option("تمدید با حجم اولیه 60000 تومان")
    assert (o.kind, o.price) == ("initial", 60000)
    o = parsing.parse_renew_option("تمدید و افزایش 10 گیگ 110,000 تومان")
    assert (o.kind, o.extra_gb, o.price) == ("increase", 10, 110000)
    assert parsing.parse_renew_option("❌ انصراف") is None and parsing.parse_renew_option("🔙 برگشت") is None
    scr = parsing.parse_renew_screen(RENEW_OPTIONS.format(name="eg2_1052"))
    assert (scr.name, scr.initial_gb) == ("eg2_1052", 10)
    conf = RENEW_CONFIRM.format(name="eg2_1052", shown=0)
    assert parsing.is_renew_confirm_prompt(conf, "eg2_1052") and not parsing.is_renew_confirm_prompt(conf, "eg2_9999")
    assert not parsing.is_renew_confirm_prompt(RENEW_OPTIONS.format(name="eg2_1052"), "eg2_1052")
    assert parsing.renew_confirm_amount(conf) == 0  # the real bot prints 0 here
    assert parsing.parse_renew_success("اکانت eg2_1052 رو با موفقیت تمدید کردم 😁✅", "eg2_1052")
    assert not parsing.parse_renew_success("اکانت eg2_1052 رو با موفقیت مرجوع کردم ✅", "eg2_1052")
    assert parsing.parse_charged_amount("مبلغ 60,000 تومان از حسابت کم کردم") == 60000
    assert parsing.parse_charged_amount(conf) is None  # future tense = not charged yet
    assert parsing.is_operation_expired("❗ زمان عملیات منقضی شده از اول باید بری")


def test_account_detail_reads_renewal_date():
    d = parsing.parse_account_detail(RENEWED_DETAIL.format(name="eg2_1052", renewed="1405/08/02 04:34", end="1405/09/02 04:34"))
    assert d.renewed_at == parsing.parse_jalali("1405/08/02 04:34") and d.expire_at == parsing.parse_jalali("1405/09/02 04:34")
    assert parsing.parse_account_detail(DETAIL.format(name="eg1_1", used=0, left=10)).renewed_at is None


async def test_renew_flow_pays_once_and_reads_the_new_expiry():
    bot = FakeParentBot()
    a = make(bot)
    await a.create_account(spec())
    pa = await a.extend_account(
        "Mel_10G1", expire_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=30), traffic_bytes=10 * GB, operation_id="order-1"
    )
    assert bot.renewals == 1 and bot.balance == 385000
    assert pa.expire_at == parsing.parse_jalali("1405/09/11 04:34") and pa.traffic_limit_bytes == 10 * GB and pa.traffic_used_bytes == 0
    d = await a.store.get("Mel_10G1")
    assert d["renew_charged"] == 60000 and "renew_started" not in d and "renew_pending" not in d


async def test_renew_accepts_the_zero_amount_the_real_bot_prints():
    bot = FakeParentBot(renew_shown=0)
    a = make(bot)
    await a.create_account(spec())
    await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
    assert bot.renewals == 1


async def test_renew_refuses_a_different_amount_on_the_confirm_screen():
    bot = FakeParentBot(renew_shown=95000)
    a = make(bot)
    await a.create_account(spec())
    with pytest.raises(PanelError) as e:
        await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
    assert e.value.kind == ErrorKind.PERMANENT and "cancelled" in e.value.message and bot.renew_confirms == 0


async def test_renew_price_cap_and_low_wallet_stop_before_confirm():
    bot = FakeParentBot()
    a = make(bot, max_price=100000)
    await a.create_account(spec())
    bot.renew_price = 120000
    with pytest.raises(PanelError) as e:
        await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
    assert e.value.kind == ErrorKind.PERMANENT and "max_price" in e.value.message and bot.renew_confirms == 0
    bot.renew_price, bot.balance = 60000, 50000
    with pytest.raises(PanelError) as e:
        await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
    assert e.value.kind == ErrorKind.PERMANENT and "top it up" in e.value.message and bot.renew_confirms == 0


async def test_renew_other_volume_is_manual_and_pays_nothing():
    bot = FakeParentBot()
    a = make(bot)
    await a.create_account(spec())
    with pytest.raises(PanelError) as e:
        await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=20 * GB, operation_id="order-1")
    assert e.value.kind == ErrorKind.PERMANENT and "manual" in e.value.message and bot.renew_confirms == 0


async def test_renew_stale_buttons_is_transient():
    bot = FakeParentBot(stale_renew=True)
    a = make(bot)
    await a.create_account(spec())
    with pytest.raises(PanelError) as e:
        await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
    assert e.value.kind == ErrorKind.TRANSIENT and bot.renew_confirms == 0


async def test_renew_without_ack_is_unknown_and_a_retry_never_pays_twice():
    bot = FakeParentBot(renew_ack=False)
    a = make(bot)
    await a.create_account(spec())
    with pytest.raises(PanelError) as e:
        await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
    assert e.value.kind == ErrorKind.UNKNOWN and bot.renewals == 1
    pa = await a.extend_account(
        "Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1"
    )  # outbox retry: the account screen shows it landed
    assert bot.renewals == 1 and bot.renew_confirms == 1 and pa.expire_at == parsing.parse_jalali("1405/09/11 04:34")


async def test_renew_confirmed_but_not_applied_blocks_a_second_payment_inside_the_window():
    bot = FakeParentBot(renew_applies=False)
    a = make(bot)
    await a.create_account(spec())
    for _ in range(2):
        with pytest.raises(PanelError) as e:
            await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
        assert e.value.kind == ErrorKind.UNKNOWN
    assert bot.renew_confirms == 1  # second attempt did not confirm again
    d = await a.store.get("Mel_10G1")
    d["renew_started"] = time.time() - 3600  # elapsed time does not prove that a delayed confirmation failed
    async with a._lock() as lease:
        await a.store.set("Mel_10G1", d, lease=lease)
    bot.renew_applies = True
    with pytest.raises(PanelError) as e:
        await a.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
    assert e.value.kind == ErrorKind.UNKNOWN and bot.renewals == 0 and bot.renew_confirms == 1


async def test_renewed_usage_is_zero_so_core_needs_no_second_extend_call():
    bot = FakeParentBot()
    a = make(bot)
    await a.create_account(spec())
    pa = await a.extend_account(
        "Mel_10G1", expire_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=30), traffic_bytes=10 * GB, operation_id="order-1"
    )
    assert pa.traffic_used_bytes == 0  # usage is back to zero, so Core's "raise the limit by what was used" fallback never fires


async def test_concurrent_retries_for_same_username_pay_once():
    class YieldingBot(FakeParentBot):
        async def click(self, msg, button):
            if "تایید خرید" in button.text:
                await asyncio.sleep(0.05)  # let the other retry observe the pending purchase
            return await super().click(msg, button)

    bot = YieldingBot()
    adapter = make(bot)
    request = spec()
    first, second = await asyncio.gather(adapter.create_account(request), adapter.create_account(request))
    assert bot.purchases == 1
    assert first.ref == second.ref


async def test_unanswered_purchase_is_not_repeated_and_recovery_preserves_plan():
    class SilentPaidBot(FakeParentBot):
        async def click(self, msg, button):
            if "تایید خرید" in button.text:
                self.purchases += 1  # provider charged, but its reply was lost
                raise PanelError(ErrorKind.UNKNOWN, "no purchase reply")
            return await super().click(msg, button)

    bot = SilentPaidBot()
    adapter = make(bot)
    request = spec()
    for _ in range(2):
        with pytest.raises(PanelError) as exc:
            await adapter.create_account(request)
        assert exc.value.kind == ErrorKind.UNKNOWN
    assert bot.purchases == 1
    bot._add(DELIVERY)
    recovered = await adapter.create_account(request)
    assert recovered.ref == "eg1_1068"
    assert recovered.traffic_limit_bytes == request.traffic_bytes
    assert recovered.expire_at == request.expire_at
    assert bot.purchases == 1


async def test_get_account_rechecks_after_waiting_for_an_inflight_purchase(monkeypatch):
    confirming, release, pending_seen = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class GatedBot(FakeParentBot):
        async def click(self, msg, button):
            if "تایید خرید" in button.text:
                confirming.set()
                await release.wait()
            return await super().click(msg, button)

    bot = GatedBot()
    adapter = make(bot)
    original_get = adapter.store.get

    async def observe_pending(username, **kwargs):
        value = await original_get(username, **kwargs)
        if value and value.get("status") == "pending":
            pending_seen.set()
        return value

    monkeypatch.setattr(adapter.store, "get", observe_pending)
    purchase = asyncio.create_task(adapter.create_account(spec()))
    await asyncio.wait_for(confirming.wait(), timeout=2)
    lookup = asyncio.create_task(adapter.get_account("Mel_10G1"))
    try:
        await asyncio.wait_for(pending_seen.wait(), timeout=2)
    finally:
        release.set()
    bought, observed = await asyncio.gather(purchase, lookup)
    assert observed is not None and observed.ref == bought.ref
    assert bot.purchases == 1


async def test_confirmation_timeout_is_reported_as_unknown():
    class TimeoutAfterCharge(FakeParentBot):
        async def click(self, msg, button):
            if "تایید خرید" in button.text:
                self.purchases += 1
                raise PanelError(ErrorKind.TRANSIENT, "connection lost")
            return await super().click(msg, button)

    bot = TimeoutAfterCharge()
    adapter = make(bot)
    with pytest.raises(PanelError) as exc:
        await adapter.create_account(spec())
    assert exc.value.kind == ErrorKind.UNKNOWN
    assert bot.purchases == 1


async def test_failed_pending_write_never_confirms_purchase(monkeypatch):
    class FailingStateRedis:
        async def get(self, key):
            return None

        async def set(self, key, value, **kwargs):
            if key.endswith(":lock"):
                return True
            raise ConnectionError("cannot persist pending purchase")

        async def eval(self, script, count, *args):
            if count == 2:
                raise ConnectionError("cannot persist pending purchase")
            return 1

    monkeypatch.setattr(state, "_redis", lambda: FailingStateRedis())
    bot = FakeParentBot()
    with pytest.raises(PanelError) as exc:
        await make(bot).create_account(spec())
    assert exc.value.kind == ErrorKind.UNKNOWN
    assert bot.purchases == 0


@pytest.mark.parametrize("operation", ["buy", "renew", "refund"])
async def test_lost_lease_does_not_confirm_a_paid_action(monkeypatch, operation):
    import json

    class LeaseStealingRedis:
        def __init__(self):
            self.values = {}
            self.steal_on = None

        async def get(self, key):
            return self.values.get(key)

        async def set(self, key, value, **kwargs):
            if key.endswith(":lock"):
                if kwargs.get("nx") and key in self.values:
                    return False
                self.values[key] = value
                return True
            self.values[key] = value
            data = json.loads(value)
            steal = (
                self.steal_on == "buy"
                and data.get("status") == "pending"
                or self.steal_on == "renew"
                and data.get("renew_pending")
                or self.steal_on == "refund"
                and data.get("refund_started")
            )
            if steal:
                self.values[key.split(":acc:")[0] + ":lock"] = "replacement-owner"
                self.steal_on = None
            return True

        async def eval(self, script, count, *args):
            if count == 2:
                key, account_key, token, *values = args
                if self.values.get(key) != token:
                    return 0
                if values:
                    await self.set(account_key, values[0])
                else:
                    self.values.pop(account_key, None)
                return 1
            key, token, *args = args
            if self.values.get(key) != token:
                return 0
            if not args:
                self.values.pop(key, None)
            return 1

    redis = LeaseStealingRedis()
    monkeypatch.setattr(state, "_redis", lambda: redis)
    bot = FakeParentBot()
    adapter = make(bot)
    if operation != "buy":
        await adapter.create_account(spec())
    redis.steal_on = operation
    with pytest.raises(PanelError) as exc:
        if operation == "buy":
            await adapter.create_account(spec())
        elif operation == "renew":
            await adapter.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
        else:
            await adapter.revoke_account("Mel_10G1")
    assert exc.value.kind == ErrorKind.UNKNOWN
    assert bot.purchases == (0 if operation == "buy" else 1)
    assert bot.renew_confirms == 0 and bot.refunds == 0


@pytest.mark.parametrize("operation", ["buy", "renew", "refund"])
async def test_lost_lease_before_pending_write_preserves_new_owner_state(monkeypatch, operation):
    import json

    class Redis:
        def __init__(self):
            self.values = {}

        async def get(self, key):
            return self.values.get(key)

        async def set(self, key, value, **kwargs):
            if kwargs.get("nx") and key in self.values:
                return False
            self.values[key] = value
            return True

        async def eval(self, script, count, *args):
            if count == 2:
                key, account_key, token, *values = args
                if self.values.get(key) != token:
                    return 0
                if values:
                    self.values[account_key] = values[0]
                else:
                    self.values.pop(account_key, None)
                return 1
            key, token, *args = args
            if self.values.get(key) != token:
                return 0
            if not args:
                self.values.pop(key, None)
            return 1

    redis = Redis()
    monkeypatch.setattr(state, "_redis", lambda: redis)

    class StealingBot(FakeParentBot):
        steal_on = None

        async def click(self, msg, button):
            await super().click(msg, button)
            trigger = (
                self.steal_on == "buy"
                and "10 گیگ" in button.text
                or self.steal_on == "renew"
                and button.text.startswith("تمدید با حجم اولیه")
                or self.steal_on == "refund"
                and "مرجوعی اکانت" in button.text
            )
            if trigger:
                lock_key = next(key for key in redis.values if key.endswith(":lock"))
                account_key = lock_key.removesuffix(":lock") + ":acc:Mel_10G1"
                redis.values[lock_key] = "replacement-owner"
                redis.values[account_key] = json.dumps({"status": "active", "ref": "new-owner"})
                self.steal_on = None

    bot = StealingBot()
    adapter = make(bot)
    if operation != "buy":
        await adapter.create_account(spec())
    bot.steal_on = operation
    with pytest.raises(PanelError) as exc:
        if operation == "buy":
            await adapter.create_account(spec())
        elif operation == "renew":
            await adapter.extend_account("Mel_10G1", expire_at=None, traffic_bytes=10 * GB, operation_id="order-1")
        else:
            await adapter.revoke_account("Mel_10G1")
    assert exc.value.kind == ErrorKind.UNKNOWN
    account_key = next(key for key in redis.values if key.endswith(":acc:Mel_10G1"))
    assert json.loads(redis.values[account_key]) == {"status": "active", "ref": "new-owner"}
    assert bot.purchases == (0 if operation == "buy" else 1)
    assert bot.renew_confirms == 0 and bot.refunds == 0


async def test_replaced_owner_between_lease_check_and_write_keeps_its_state(monkeypatch):
    import json

    class RedisRace:
        def __init__(self):
            self.values = {}
            self.replace_on_write = True

        def replace_owner(self, lock_key, account_key):
            if self.replace_on_write:
                self.values[lock_key] = "replacement-owner"
                self.values[account_key] = json.dumps({"status": "active", "ref": "new-owner"})
                self.replace_on_write = False

        async def get(self, key):
            return self.values.get(key)

        async def set(self, key, value, **kwargs):
            if kwargs.get("nx") and key in self.values:
                return False
            if ":acc:" in key:
                self.replace_owner(key.split(":acc:")[0] + ":lock", key)
            self.values[key] = value
            return True

        async def eval(self, script, key_count, *args):
            if key_count == 2:
                lock_key, account_key, token, *values = args
                self.replace_owner(lock_key, account_key)
                if self.values.get(lock_key) != token:
                    return 0
                if values:
                    self.values[account_key] = values[0]
                else:
                    self.values.pop(account_key, None)
                return 1
            key, token, *values = args
            if self.values.get(key) != token:
                return 0
            if not values:
                self.values.pop(key, None)
            return 1

    redis = RedisRace()
    monkeypatch.setattr(state, "_redis", lambda: redis)
    bot = FakeParentBot()
    with pytest.raises(PanelError) as exc:
        await make(bot).create_account(spec())
    assert exc.value.kind == ErrorKind.UNKNOWN
    account_key = next(key for key in redis.values if key.endswith(":acc:Mel_10G1"))
    assert json.loads(redis.values[account_key]) == {"status": "active", "ref": "new-owner"}
    assert bot.purchases == 0


async def test_repeated_renewal_with_same_operation_does_not_pay_twice():
    bot = FakeParentBot()
    adapter = make(bot)
    await adapter.create_account(spec())
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    assert bot.renew_confirms == 1


async def test_concurrent_renewal_with_same_operation_does_not_pay_twice(monkeypatch):
    bot = FakeParentBot()
    adapter = make(bot)
    await adapter.create_account(spec())
    original_get = adapter.store.get
    ready = asyncio.Event()
    readers = 0

    async def simultaneous_get(username, **kwargs):
        nonlocal readers
        value = await original_get(username, **kwargs)
        if readers < 2:
            readers += 1
            if readers == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), timeout=2)
        return value

    monkeypatch.setattr(adapter.store, "get", simultaneous_get)
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    await asyncio.gather(
        adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1"),
        adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1"),
    )
    assert bot.renew_confirms == 1


async def test_renewal_operation_id_survives_target_drift_and_later_operations():
    bot = FakeParentBot()
    adapter = make(bot)
    await adapter.create_account(spec())
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    await adapter.extend_account("Mel_10G1", expire_at=target + dt.timedelta(minutes=10), traffic_bytes=10 * GB, operation_id="order-1")
    await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-2")
    await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    assert bot.renew_confirms == 2


async def test_renewal_operation_id_cannot_be_reused_for_a_different_volume():
    bot = FakeParentBot()
    adapter = make(bot)
    await adapter.create_account(spec())
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    with pytest.raises(PanelError) as exc:
        await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=20 * GB, operation_id="order-1")
    assert exc.value.kind == ErrorKind.PERMANENT
    assert bot.renew_confirms == 1


async def test_different_renewal_does_not_acknowledge_an_older_pending_operation():
    bot = FakeParentBot(renew_ack=False)
    adapter = make(bot)
    await adapter.create_account(spec())
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    with pytest.raises(PanelError) as exc:
        await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    assert exc.value.kind == ErrorKind.UNKNOWN and bot.renew_confirms == 1
    bot.renew_ack = True
    await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-2")
    assert bot.renew_confirms == 2


@pytest.mark.parametrize("operation", ["read", "refund"])
async def test_waiting_flow_rechecks_account_state_under_the_chat_lock(monkeypatch, operation):
    bot = FakeParentBot()
    adapter = make(bot)
    await adapter.create_account(spec())
    original_get = adapter.store.get
    loaded = asyncio.Event()

    async def observed_get(username, **kwargs):
        result = await original_get(username, **kwargs)
        loaded.set()
        return result

    monkeypatch.setattr(adapter.store, "get", observed_get)
    async with adapter._lock() as lease:
        pending = asyncio.create_task(adapter.get_account("Mel_10G1") if operation == "read" else adapter.revoke_account("Mel_10G1"))
        await asyncio.wait_for(loaded.wait(), timeout=2)
        current = await original_get("Mel_10G1")
        if operation == "read":
            current["renew_completed"] = {"op:order-1": 10 * GB}
        else:
            current.update(status="revoked", upstream_refunded=True)
        await adapter.store.set("Mel_10G1", current, lease=lease)
    await pending
    current = await original_get("Mel_10G1")
    if operation == "read":
        assert current["renew_completed"] == {"op:order-1": 10 * GB}
    else:
        assert current["status"] == "revoked" and bot.refunds == 0


@pytest.mark.parametrize("expire_at", [None, dt.datetime(2026, 12, 25, tzinfo=dt.UTC)])
async def test_paid_renewal_requires_a_stable_operation_id(expire_at):
    bot = FakeParentBot()
    adapter = make(bot)
    await adapter.create_account(spec())
    with pytest.raises(PanelError) as exc:
        await adapter.extend_account("Mel_10G1", expire_at=expire_at, traffic_bytes=10 * GB)
    assert exc.value.kind == ErrorKind.PERMANENT
    assert bot.renew_confirms == 0


async def test_unobserved_renewal_is_never_reconfirmed_after_the_wait_window():
    bot = FakeParentBot(renew_applies=False)
    adapter = make(bot)
    await adapter.create_account(spec())
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    with pytest.raises(PanelError) as exc:
        await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    assert exc.value.kind == ErrorKind.UNKNOWN and bot.renew_confirms == 1
    pending = await adapter.store.get("Mel_10G1")
    pending["renew_started"] = time.time() - 3600
    async with adapter._lock() as lease:
        await adapter.store.set("Mel_10G1", pending, lease=lease)
    bot.renew_applies = True
    with pytest.raises(PanelError) as exc:
        await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    assert exc.value.kind == ErrorKind.UNKNOWN and bot.renew_confirms == 1
    assert (await adapter.store.get("Mel_10G1"))["renew_operation_key"] == "op:order-1"
    bot.renewed["eg1_1068"] = ("1405/08/11 04:34", "1405/09/11 04:34")
    pa = await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    assert pa.expire_at == parsing.parse_jalali("1405/09/11 04:34") and bot.renew_confirms == 1


async def test_reconciliation_requires_evidence_for_the_same_renewal_operation():
    bot = FakeParentBot(renew_ack=False)
    adapter = make(bot)
    await adapter.create_account(spec())
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    with pytest.raises(PanelError) as exc:
        await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    assert exc.value.kind == ErrorKind.UNKNOWN
    assert await adapter.reconcile_renewal("Mel_10G1", "order-2") is None
    recovered = await adapter.reconcile_renewal("Mel_10G1", "order-1")
    assert recovered is not None and recovered.expire_at == parsing.parse_jalali("1405/09/11 04:34")
    assert await adapter.reconcile_renewal("Mel_10G1", "order-1") is not None
    assert bot.renew_confirms == 1


async def test_unresolved_renewal_blocks_a_refund_until_reconciled():
    bot = FakeParentBot(renew_ack=False, renew_applies=False)
    adapter = make(bot)
    await adapter.create_account(spec())
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    with pytest.raises(PanelError) as exc:
        await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    assert exc.value.kind == ErrorKind.UNKNOWN
    with pytest.raises(PanelError) as exc:
        await adapter.revoke_account("Mel_10G1")
    assert exc.value.kind == ErrorKind.UNKNOWN and bot.refunds == 0
    bot.renewed["eg1_1068"] = ("1405/08/11 04:34", "1405/09/11 04:34")
    assert await adapter.reconcile_renewal("Mel_10G1", "order-1") is not None
    await adapter.revoke_account("Mel_10G1")
    assert bot.refunds == 1


async def test_incomplete_pending_renewal_identity_cannot_be_settled_or_repaid():
    bot = FakeParentBot(renew_ack=False)
    adapter = make(bot)
    await adapter.create_account(spec())
    target = dt.datetime(2026, 12, 25, tzinfo=dt.UTC)
    with pytest.raises(PanelError):
        await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-1")
    pending = await adapter.store.get("Mel_10G1")
    pending.pop("renew_operation_traffic")
    async with adapter._lock() as lease:
        await adapter.store.set("Mel_10G1", pending, lease=lease)
    with pytest.raises(PanelError) as exc:
        await adapter.reconcile_renewal("Mel_10G1", "order-1")
    assert exc.value.kind == ErrorKind.UNKNOWN
    with pytest.raises(PanelError) as exc:
        await adapter.extend_account("Mel_10G1", expire_at=target, traffic_bytes=10 * GB, operation_id="order-2")
    assert exc.value.kind == ErrorKind.UNKNOWN and bot.renew_confirms == 1
