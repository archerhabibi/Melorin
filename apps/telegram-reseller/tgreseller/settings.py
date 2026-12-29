"""Store settings the owner changes inside the reseller bot, so a store without a website can be run completely from Telegram.

Every write goes input -> preview -> confirm -> the same owner endpoint the website uses; Core validates and authorises it.
Navigation buttons carry what they need in ``callback_data``; only typed input lives in the chat state (key ``own``), and any other
command, button or main-menu text drops it, so a later message is never read as a card number or a new welcome text.
"""

import secrets

from tgmain import core as _module
from tgmain.errors import CoreError

esc, money = _module.esc, _module.money

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
TEXTS = {"welcome": "👋 متن خوشامد", "support": "🎧 متن پشتیبانی", "rules": "📜 قوانین فروشگاه"}
SETTINGS_ROWS = [[("💳 کارت دریافت وجه", "own:card"), ("✏️ متن‌های ربات", "own:texts")],
                 [("💰 کیف پول مشتری", "own:wallet"), ("📣 پیام همگانی", "own:bc")]]
BACK = [("⬅️ مدیریت فروشگاه", "own:home")]
CANCEL = [[("❌ انصراف", "own:x")]]
NO_CUSTOMERS = "فروشگاه شما هنوز مشتری ندارد. لینک ربات را برای مشتریان بفرستید."
NAV_TEXTS = {b for row in _module.MAIN_MENU for b in row} | set(_module.LEGACY_ACCOUNT_BUTTONS)


def customer_label(c: dict) -> str:
    return str(c.get("display_name") or c.get("email") or c.get("telegram_id") or str(c["user_id"])[:8])


class OwnerSettingsMixin:
    # ---------- input state ----------
    async def handle(self, update: dict) -> None:
        self._leave_owner_input(update)
        await super().handle(update)

    def _leave_owner_input(self, update: dict) -> None:
        callback = update.get("callback_query")
        message = (callback.get("message") if callback else update.get("message")) or {}
        chat = (message.get("chat") or {}).get("id")
        if chat is None or not (self.state.get(str(chat)) or {}).get("own"):
            return
        if callback:
            if str(callback.get("data") or "").startswith("own:"):
                return
        elif not str(message.get("text") or "").strip().startswith("/"):
            return
        self._merge_state(chat, own=None)

    async def on_text(self, ctx, text):
        own = (self.state.get(str(ctx.chat_id)) or {}).get("own")
        if own and (text in NAV_TEXTS or own.get("step") == "confirm"):
            self._merge_state(ctx.chat_id, own=None)
            own = None
        if not own:
            return await super().on_text(ctx, text)
        if not await self._owner_only(ctx):
            return self._set_state(ctx.chat_id, None)
        await self._own_input(ctx, own, text.strip())

    async def _ask(self, ctx, own: dict, prompt: str, rows=None) -> None:
        self._set_state(ctx.chat_id, {"own": own})
        await self.screen(ctx, prompt, rows or CANCEL)

    async def _confirm(self, ctx, pending: dict, preview: str) -> None:
        nonce = secrets.token_hex(4)  # an older preview's button can never run a newer pending change
        await self._ask(ctx, {**pending, "step": "confirm", "nonce": nonce}, preview,
                        [[("✅ تأیید", f"own:ok:{nonce}"), ("❌ انصراف", "own:x")]])

    async def _owner_path(self, tail: str) -> str:
        store = await self.store_info()
        return f"/api/v1/stores/{store['id']}/reseller/{tail}"

    # ---------- buttons ----------
    async def cb_own(self, ctx, rest):
        if not await self._owner_only(ctx):
            return
        action, _, arg = rest.partition(":")
        if action == "ok":
            return await self._own_apply(ctx, arg)
        self._set_state(ctx.chat_id, None)
        if action == "home":
            return await self.cmd_manage(ctx, "")
        if action == "x":
            return await self.screen(ctx, "انصراف داده شد.", [BACK])
        if action == "card":
            return await self._show_card(ctx)
        if action == "cardset":
            return await self._ask(ctx, {"step": "card_number"}, "شمارهٔ ۱۶ رقمی کارتی که مشتریان باید پول را به آن واریز کنند بفرستید:")
        if action in ("cardon", "cardoff"):
            row = await self._manual_card(ctx)
            if not row:
                return await self._show_card(ctx)
            await self.api(ctx, "PUT", await self._owner_path("payment-config/manual_card"),
                           json={"is_enabled": action == "cardon", "public_config": row["public_config"]})
            return await self._show_card(ctx)
        if action == "texts":
            rows = [[(label, f"own:t:{key}")] for key, label in TEXTS.items()]
            return await self.screen(ctx, "کدام متن را تغییر می‌دهید؟", rows + [BACK])
        if action == "t" and arg in TEXTS:
            current = await self._bot_text(arg)
            shown = f"متن فعلی:\n<blockquote>{esc(current)}</blockquote>" if current else "الان متن پیش‌فرض استفاده می‌شود."
            rows = ([[("↩️ بازگشت به متن پیش‌فرض", f"own:treset:{arg}")]] if current else []) + CANCEL
            return await self._ask(ctx, {"step": "text", "key": arg}, f"<b>{TEXTS[arg]}</b>\n{shown}\n\nمتن تازه را بفرستید:", rows)
        if action == "treset" and arg in TEXTS:
            return await self._confirm(ctx, {"do": "text", "key": arg, "value": ""}, f"{TEXTS[arg]} به متن پیش‌فرض برگردد؟")
        if action == "wallet":
            return await self._pick_customer(ctx, "")
        if action == "c":
            c = await self._customer(ctx, arg)
            if not c:
                return await self.screen(ctx, "مشتری پیدا نشد.", [BACK])
            rows = [[("➕ شارژ", f"own:amt:+{arg}"), ("➖ کسر", f"own:amt:-{arg}")], BACK]
            return await self.screen(ctx, f"👤 <b>{esc(customer_label(c))}</b>\nکیف پول این مشتری در فروشگاه شما:", rows)
        if action == "amt" and arg[:1] in ("+", "-"):
            c = await self._customer(ctx, arg[1:])
            if not c:
                return await self.screen(ctx, "مشتری پیدا نشد.", [BACK])
            verb = "اضافه" if arg[0] == "+" else "کم"
            own = {"step": "amount", "sign": 1 if arg[0] == "+" else -1, "customer": arg[1:], "name": customer_label(c)}
            return await self._ask(ctx, own, f"چه مبلغی (تومان، فقط عدد) از کیف پول «{esc(customer_label(c))}» {verb} شود؟")
        if action == "bc":
            return await self._ask(ctx, {"step": "bc_title"}, "📣 عنوان پیام همگانی را بفرستید:")
        await self.send(ctx.chat_id, "گزینه نامعتبر است.")

    # ---------- reads ----------
    async def _manual_card(self, ctx) -> dict | None:
        rows = await self.api(ctx, "GET", await self._owner_path("payment-config"))
        return next((r for r in rows if r["provider"] == "manual_card"), None)

    async def _show_card(self, ctx) -> None:
        row = await self._manual_card(ctx)
        if not row:
            text, rows = "هنوز کارتی ثبت نشده است؛ بدون آن مشتری نمی‌تواند کیف پولش را کارت‌به‌کارت شارژ کند.", []
        else:
            p, on = row.get("public_config") or {}, row["is_enabled"]
            text = (f"💳 <b>کارت دریافت وجه</b> · {'✅ روشن' if on else '⛔ خاموش'}\n<code>{esc(p.get('card_number'))}</code>\n"
                    f"به نام {esc(p.get('holder'))}" + (f" · {esc(p['bank'])}" if p.get("bank") else ""))
            rows = [[("⛔ خاموش‌کردن", "own:cardoff") if on else ("✅ روشن‌کردن", "own:cardon")]]
        await self.screen(ctx, text, [[("✏️ ثبت / تغییر کارت", "own:cardset")]] + rows + [BACK])

    async def _bot_text(self, key: str) -> str | None:
        self._store_at = 0.0  # read the stored text, not the minute-old copy
        return await self.text_of(key)

    async def _customers(self, ctx) -> list[dict]:
        return await self.api(ctx, "GET", await self._owner_path("customers"))

    async def _customer(self, ctx, user_id: str) -> dict | None:
        return next((c for c in await self._customers(ctx) if str(c["user_id"]) == user_id), None)

    async def _pick_customer(self, ctx, query: str) -> None:
        q = query.translate(DIGITS).casefold().lstrip("@")
        everyone = await self._customers(ctx)
        if not everyone:
            self._set_state(ctx.chat_id, None)
            return await self.screen(ctx, NO_CUSTOMERS, [BACK])
        found = [c for c in everyone
                 if not q or any(q in str(c.get(k) or "").casefold() for k in ("display_name", "email", "telegram_id"))]
        rows = [[(customer_label(c), f"own:c:{c['user_id']}")] for c in found[:12]]
        head = "مشتری را انتخاب کنید، یا نام / ایمیل / شناسهٔ تلگرام او را بفرستید:" if found else "مشتری‌ای پیدا نشد. عبارت دیگری بفرستید:"
        await self._ask(ctx, {"step": "find"}, head, rows + [BACK])

    # ---------- typed input ----------
    async def _own_input(self, ctx, own: dict, text: str) -> None:
        step = own.get("step")
        if step == "card_number":
            number = text.translate(DIGITS).replace(" ", "").replace("-", "")
            if not (len(number) == 16 and number.isdigit()):
                return await self.send(ctx.chat_id, "شمارهٔ کارت باید ۱۶ رقم باشد. دوباره بفرستید:", CANCEL)
            return await self._ask(ctx, {"step": "holder", "card_number": number}, "نام صاحب کارت را بفرستید:")
        if step == "holder":
            return await self._ask(ctx, {**own, "step": "bank", "holder": text}, "نام بانک را بفرستید (یا <code>-</code> برای رد شدن):")
        if step == "bank":
            bank = "" if text == "-" else text
            preview = f"این کارت به مشتریان نشان داده شود؟\n<code>{own['card_number']}</code>\nبه نام {esc(own['holder'])}" + (f" · {esc(bank)}" if bank else "")
            return await self._confirm(ctx, {"do": "card", "card_number": own["card_number"], "holder": own["holder"], "bank": bank}, preview)
        if step == "text":
            preview = f"<b>{TEXTS[own['key']]}</b> این شود؟\n<blockquote>{esc(text)}</blockquote>"
            return await self._confirm(ctx, {"do": "text", "key": own["key"], "value": text}, preview)
        if step == "find":
            return await self._pick_customer(ctx, text)
        if step == "amount":
            digits = text.translate(DIGITS).replace(",", "").replace("٬", "").strip()
            if not (digits.isascii() and digits.isdigit() and int(digits) > 0):
                return await self.send(ctx.chat_id, "مبلغ را فقط به عدد (تومان) بفرستید:", CANCEL)
            return await self._ask(ctx, {**own, "step": "reason", "amount": own["sign"] * int(digits)}, "دلیل را بنویسید (مثلاً «واریز نقدی»):")
        if step == "reason":
            if len(text) < 3:
                return await self.send(ctx.chat_id, "دلیل باید حداقل ۳ نویسه باشد:", CANCEL)
            verb = "اضافه" if own["amount"] > 0 else "کم"
            preview = f"<b>{money(abs(own['amount']))} تومان</b> از کیف پول «{esc(own['name'])}» {verb} شود؟\nدلیل: {esc(text)}"
            pending = {"do": "wallet", "customer": own["customer"], "amount": own["amount"], "reason": text[:500],
                       "idempotency_key": f"bot-{secrets.token_hex(12)}"}
            return await self._confirm(ctx, pending, preview)
        if step == "bc_title":
            if not 1 <= len(text) <= 120:
                return await self.send(ctx.chat_id, "عنوان حداکثر ۱۲۰ نویسه است. دوباره بفرستید:", CANCEL)
            return await self._ask(ctx, {"step": "bc_body", "title": text}, "متن پیام را بفرستید:")
        if step == "bc_body":
            if not 1 <= len(text) <= 3500:
                return await self.send(ctx.chat_id, "متن حداکثر ۳۵۰۰ نویسه است. دوباره بفرستید:", CANCEL)
            info = await self.api(ctx, "GET", await self._owner_path("broadcasts"))
            count = next((a["count"] for a in info.get("audiences") or [] if a.get("id") == "customers"), 0)
            if not count:
                self._set_state(ctx.chat_id, None)
                return await self.screen(ctx, NO_CUSTOMERS, [BACK])
            preview = f"این پیام برای <b>{count}</b> مشتری فروشگاه شما فرستاده شود؟\n\n<b>{esc(own['title'])}</b>\n{esc(text)}"
            return await self._confirm(ctx, {"do": "bc", "title": own["title"], "body": text}, preview)
        self._set_state(ctx.chat_id, None)

    # ---------- confirmed writes ----------
    async def _own_apply(self, ctx, nonce: str) -> None:
        own = (self.state.get(str(ctx.chat_id)) or {}).get("own") or {}
        if own.get("step") != "confirm" or own.get("nonce") != nonce:
            return await self.send(ctx.chat_id, "این درخواست دیگر معتبر نیست؛ از «مدیریت فروشگاه» دوباره شروع کنید.")
        do = own["do"]
        if do == "bc":
            self._set_state(ctx.chat_id, None)  # before sending: a repeated update must never send the message twice
        try:
            if do == "card":
                old = await self._manual_card(ctx)
                public = {**((old or {}).get("public_config") or {}), "card_number": own["card_number"], "holder": own["holder"], "bank": own["bank"]}
                await self.api(ctx, "PUT", await self._owner_path("payment-config/manual_card"), json={"is_enabled": True, "public_config": public})
                done = "✅ کارت ثبت و روشن شد."
            elif do == "text":
                self._store_at = 0.0
                messages = dict((await self.store_info()).get("bot_messages") or {})
                messages.pop(own["key"], None)
                if own["value"]:
                    messages[own["key"]] = own["value"]
                await self.api(ctx, "PATCH", await self._owner_path("branding"), json={"bot_messages": messages})
                self._store_at = 0.0
                done = "✅ متن ذخیره شد."
            elif do == "wallet":
                out = await self.api(ctx, "POST", await self._owner_path(f"customers/{own['customer']}/wallet"),
                                     json={k: own[k] for k in ("amount", "reason", "idempotency_key")})
                done = f"✅ انجام شد. موجودی تازهٔ مشتری: <b>{money(out['balance'])}</b> تومان"
            else:
                out = await self.api(ctx, "POST", await self._owner_path("broadcasts"), json={"title": own["title"], "body": own["body"]})
                done = f"✅ پیام برای {out.get('recipients', 0)} مشتری در صف ارسال قرار گرفت."
        except CoreError as exc:
            self._set_state(ctx.chat_id, None)
            retry = {"card": "own:cardset", "text": f"own:t:{own.get('key')}"}.get(do)
            rows = ([[("🔁 دوباره", retry)]] if retry else []) + [BACK]
            return await self.screen(ctx, f"⚠️ {esc(exc.message)}", rows)
        self._set_state(ctx.chat_id, None)
        await self.screen(ctx, done, [BACK])
