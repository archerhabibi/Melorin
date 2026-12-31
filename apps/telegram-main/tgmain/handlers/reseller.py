"""Two-step reseller application (store name and reason, then the bot token). A domain is added later by the admin."""

import logging

from tgmain.ui import (
    RESELLER_TOKEN_ERRORS,
    esc,
)
from tgmain.errors import CoreError

log = logging.getLogger("melorin.telegram.main")


class ResellerMixin:
    """Two-step reseller application (store name and reason, then the bot token). A domain is added later by the admin."""

    # ----- reseller request (two steps: request -> admin approval -> bot token) -----
    async def cmd_reseller(self, ctx, arg):
        if self.channel != "main":  # reseller bots have no sub-resellers: keep the support-ticket request
            self._set_state(ctx.chat_id, {"new_ticket_subject": "🤖 درخواست ربات نماینده و همکاری"})
            return await self.send(ctx.chat_id, "📌 توضیحات خود را برای ثبت درخواست نمایندگی ارسال نمایید.")
        store = await self.store_info()
        apps = [a for a in await self.api(ctx, "GET", "/api/v1/reseller/applications") if str(a.get("target_store_id")) == str(store["id"])]
        last = apps[0] if apps else None  # newest first
        self._set_state(ctx.chat_id, None)
        if last and last["status"] == "awaiting_details":
            self._set_state(ctx.chat_id, {"rs": "token", "rs_app": last["id"]})
            return await self.send(
                ctx.chat_id,
                f"✅ درخواست نمایندگی «{esc(last['store_name'])}» تأیید شده است.\n\n"
                "فقط توکن رباتِ فروشگاه را بفرستید (از @BotFather با /newbot بسازید؛ شکل آن <code>123456789:AA…</code> است). دامنه لازم نیست.\n"
                "این ربات نباید هم‌زمان در برنامه یا سرور دیگری روشن باشد. توکن رمزنگاری ذخیره می‌شود و پیام شما از چت پاک می‌شود.\n\n"
                "برای انصراف: /cancel",
                html=True,
            )
        if last and last["status"] == "pending":
            return await self.send(
                ctx.chat_id,
                f"⏳ درخواست نمایندگی «{esc(last['store_name'])}» در حال بررسی مدیریت است.\nپس از تأیید همین‌جا به شما اطلاع داده می‌شود.",
                [[("❌ لغو درخواست", f"rsc:{last['id']}")]],
                html=True,
            )
        if last and last["status"] == "approved":
            return await self.send(ctx.chat_id, "✅ فروشگاه نمایندگی شما فعال است. ربات فروشگاه خود را باز کنید، /start بزنید و «🏪 مدیریت فروشگاه» را انتخاب کنید.")
        note = f"❌ درخواست قبلی شما رد شد: {esc(last.get('review_reason') or '—')}\n\n" if last and last["status"] == "rejected" else ""
        self._set_state(ctx.chat_id, {"rs": "name"})
        await self.send(
            ctx.chat_id,
            f"{note}🤖 <b>درخواست نمایندگی</b>\nابتدا درخواست شما برای مدیریت ثبت می‌شود؛ پس از تأیید، فقط توکن ربات فروشگاه را از شما می‌گیریم.\n\n"
            "<b>مرحلهٔ ۱ از ۲:</b> نام فروشگاه نمایندگی خود را بفرستید:\nبرای انصراف: /cancel",
            html=True,
        )

    async def cb_reseller_cancel(self, ctx, app_id):
        await self.api(ctx, "POST", f"/api/v1/reseller/applications/{app_id}/cancel")
        self._set_state(ctx.chat_id, None)
        await self.screen(ctx, "درخواست نمایندگی لغو شد. هر زمان خواستید با /reseller دوباره ثبت کنید.")

    async def reseller_step(self, ctx, st: dict, text: str) -> None:
        step, text = st["rs"], text.strip()
        if step == "name":
            if not 2 <= len(text) <= 200:
                return await self.send(ctx.chat_id, "نام فروشگاه باید بین ۲ تا ۲۰۰ نویسه باشد. دوباره بفرستید:")
            self._set_state(ctx.chat_id, {"rs": "msg", "rs_name": text})
            await self.send(
                ctx.chat_id,
                "توضیحات درخواست الزامی است: چرا می‌خواهید نماینده شوید؟ (سابقهٔ فروش، تعداد مشتری، برنامهٔ شما و …)\nحداقل ۲۰ نویسه بنویسید:",
            )
        elif step == "msg":
            if len(text) < 20:  # the reason is mandatory: ask again, state unchanged
                return await self.send(ctx.chat_id, "توضیحات باید حداقل ۲۰ نویسه باشد؛ دلیل و برنامهٔ خود را کامل‌تر بنویسید:")
            store = await self.store_info()
            try:
                await self.api(
                    ctx,
                    "POST",
                    "/api/v1/reseller/applications",
                    json={
                        "store_name": st["rs_name"],
                        "message": text[:2000],
                        "target_store_id": store["id"],
                    },
                )
            except CoreError:
                self._set_state(ctx.chat_id, None)
                raise
            self._set_state(ctx.chat_id, None)
            await self.send(
                ctx.chat_id,
                "✅ درخواست نمایندگی شما ثبت شد و در صف بررسی مدیریت است.\nپس از تأیید همین‌جا به شما اطلاع می‌دهیم و توکن ربات را می‌گیریم.\n\n"
                "<b>کارهایی که از حالا باید انجام دهید:</b>\n"
                "۱. در @BotFather با /newbot یک ربات برای فروشگاه بسازید و توکن را نگه دارید.\n"
                "۲. منتظر تأیید بمانید؛ بعد با /reseller توکن را بفرستید تا فروشگاه ساخته شود.\n"
                "۳. سپس در ربات خودتان «🏪 مدیریت فروشگاه» کارت دریافت وجه و قیمت‌ها را تنظیم کنید.\n\n"
                "دامنه لازم نیست؛ اگر بعداً سایت اختصاصی خواستید، مدیریت دامنهٔ شما را ثبت می‌کند.",
                html=True,
            )
        elif step == "token":
            try:
                out = await self.api(
                    ctx,
                    "POST",
                    f"/api/v1/reseller/applications/{st['rs_app']}/details",
                    json={"bot_token": text},
                )
            except CoreError as exc:
                await self.forget_message(ctx)
                if exc.code in RESELLER_TOKEN_ERRORS:
                    return await self.send(ctx.chat_id, f"⚠️ {exc.message}\nتوکن را دوباره بفرستید:")
                self._set_state(ctx.chat_id, None)
                raise
            await self.forget_message(ctx)
            self._set_state(ctx.chat_id, None)
            await self.send(
                ctx.chat_id,
                f"🎉 فروشگاه «{esc(out['store_name'])}» ساخته شد.\nربات: @{esc(out['bot_username'] or '—')}\n\n"
                "ربات خودتان را باز کنید، /start بزنید و از «🏪 مدیریت فروشگاه» کارت دریافت وجه و قیمت‌ها را تنظیم کنید.",
                html=True,
            )
