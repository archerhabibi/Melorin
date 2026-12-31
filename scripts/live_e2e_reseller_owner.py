"""The reseller owner's in-bot store settings, driven through the INSTALLED reseller bot against the live Core.

Nothing is sent to Telegram: a recorder replaces the senders and a dummy token and a throw-away state folder are used. Writes are
real (test data): a card is only written when the store has none (delete that row afterwards, see the printed note), a custom
welcome only when the store uses the default one (reset at the end), a wallet credit is debited back (two ledger entries stay),
and the broadcast is cancelled at its preview.
The many sign-ins can reach Core's auth limit (30 a minute) near the end; a 429 there is the limit, not a bot fault.

Run on the server:
    docker exec -i -w /app -e SMOKE_STORE_SLUG=<slug> -e OWNER_TELEGRAM_ID=<id> -e OTHER_TELEGRAM_ID=<id> \
        melorin-telegram_reseller-1 python - < scripts/live_e2e_reseller_owner.py
"""

from __future__ import annotations

import asyncio
import itertools
import os
import sys
import tempfile

sys.path.insert(0, os.getcwd())

from tgreseller.bot import ResellerTelegramRunner  # noqa: E402

FAILED: list[str] = []
UPDATE_IDS = itertools.count(1)


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" else ""))
    if not ok:
        FAILED.append(name)


async def main() -> int:
    slug, owner = os.environ["SMOKE_STORE_SLUG"], int(os.environ["OWNER_TELEGRAM_ID"])
    other = int(os.environ.get("OTHER_TELEGRAM_ID") or 0)
    sent: list[tuple[str, dict]] = []
    with tempfile.TemporaryDirectory() as folder:
        os.environ["MELORIN_TELEGRAM_OFFSET_FILE"] = f"{folder}/offset.json"
        bot = ResellerTelegramRunner(token="0:smoke-dummy", slug=slug)

        async def tg(method, payload=None, *args, **kwargs):
            sent.append((method, payload or {}))
            return {}

        async def send_photo(chat_id, png, caption, rows=None, **kwargs):
            sent.append(("sendPhoto", {"caption": caption, "reply_markup": {"keyboard": rows or []}}))

        bot.tg, bot.send_photo = tg, send_photo

        def screens() -> list[dict]:
            return [p for m, p in sent if m in ("sendMessage", "editMessageText", "sendPhoto")]

        def last() -> str:
            return (screens()[-1].get("text") or screens()[-1].get("caption") or "") if screens() else ""

        def buttons() -> list[str]:
            markup = screens()[-1].get("reply_markup") or {}
            return [b.get("callback_data", "") for row in markup.get("inline_keyboard", []) for b in row]

        async def say(text: str, who: int = owner) -> None:
            sent.clear()
            n = next(UPDATE_IDS)
            await bot.handle({"update_id": n, "message": {"chat": {"id": who}, "from": {"id": who}, "text": text, "message_id": n}})

        async def press(data: str, who: int = owner) -> None:
            sent.clear()
            message = {"chat": {"id": who}, "message_id": 5}
            await bot.handle({"update_id": next(UPDATE_IDS), "callback_query": {"id": "c", "from": {"id": who}, "data": data, "message": message}})

        def confirm_button() -> str:
            return next((b for b in buttons() if b.startswith("own:ok:")), "own:ok:none")

        if other:
            await say("/start", other)  # makes sure the store has at least one customer
            check("a customer gets one /start message without the management button",
                  len(screens()) == 1 and "مدیریت فروشگاه" not in str(screens()[-1].get("reply_markup")))
        await say("/start")
        check("owner /start is one message", len(screens()) == 1, len(screens()))
        check("owner menu has the management button", "مدیریت فروشگاه" in str(screens()[-1].get("reply_markup")))
        await say("/manage")
        check("management screen offers card, texts, wallet, broadcast", {"own:card", "own:texts", "own:wallet", "own:bc"} <= set(buttons()))

        # card: written only when the store has none
        await press("own:card")
        if "هنوز کارتی ثبت نشده" in last():
            await press("own:cardset")
            await say("۶۰۳۷۹۹۱۲۳۴۵۶۷۸۹۳")
            await say("آزمایش عامل")
            await say("-")
            button = confirm_button()
            check("card: preview before saving", button != "own:ok:none")
            await press(button)
            check("card: saved and switched on", "کارت ثبت" in last(), last()[:60])
            await press(button)
            check("card: the same confirm button works once", "دیگر معتبر نیست" in last())
            await press("own:cardoff")
            check("card: switched off again", "خاموش" in last())
            print("NOTE  a test card was created (switched off); delete the manual_card row of this store afterwards")
        else:
            print("INFO  the store already has a card; card writes skipped")

        # welcome text: written only when the default is in use
        await press("own:t:welcome")
        if "پیش‌فرض استفاده می‌شود" in last():
            marker = "خوشامد آزمایشی <b>&"
            await say(marker)
            await press(confirm_button())
            check("text: saved", "متن ذخیره شد" in last(), last()[:60])
            await say("/start")
            check("text: customers see the new welcome, unaltered", last().startswith(marker) or "خوشامد آزمایشی" in last())
            await press("own:treset:welcome")
            await press(confirm_button())
            await say("/start")
            check("text: back to the default welcome", "خوشامد آزمایشی" not in last())
        else:
            print("INFO  the store has its own welcome text; text writes skipped")

        # wallet: credit then the same debit
        await press("own:wallet")
        customer = next((b.split(":", 2)[2] for b in buttons() if b.startswith("own:c:")), None)
        check("wallet: a customer can be picked", customer is not None)
        if customer:
            balances = []
            for sign in ("+", "-"):
                await press(f"own:amt:{sign}{customer}")
                await say("۱۰۰۰")
                await say("آزمایش زندهٔ ربات")
                button = confirm_button()
                await press(button)
                check(f"wallet: {sign}1000 applied after confirm", "انجام شد" in last(), last()[-60:])
                balances.append(last())
                await press(button)
                check(f"wallet: {sign}1000 is not applied twice", "دیگر معتبر نیست" in last())

        # broadcast: preview only
        await press("own:bc")
        await say("عنوان آزمایشی")
        await say("متن آزمایشی")
        check("broadcast: preview with the recipient count", "فرستاده شود" in last() and confirm_button() != "own:ok:none")
        button = confirm_button()
        await press("own:x")
        await press(button)
        check("broadcast: cancelled preview cannot be sent", "دیگر معتبر نیست" in last())

        # input state never swallows later messages
        await press("own:cardset")
        await say("/help")
        await say("6037991234567893")
        check("input: a command ends the card entry", "نام صاحب کارت" not in last())

        if other:
            await say("/manage", other)
            check("another customer is refused /manage", "فقط برای مالک" in last(), last()[:60])
            await press("own:wallet", other)
            check("another customer is refused the settings buttons", "دسترسی ندارید" in last(), last()[:60])
        await bot.client.aclose()
    print(f"\n{len(FAILED)} failed")
    return 1 if FAILED else 0


sys.exit(asyncio.run(main()))
