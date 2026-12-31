"""The reseller's desk for his customers' tickets inside the store bot.

Core decides what this store may see and do (``/reseller/tickets``, the same routes the reseller's website uses); the bot only shows it.
A half-written answer lives in the chat state (key ``desk``). Any command or button drops it, so a later message is never sent to a
customer by accident.
"""

from __future__ import annotations

import logging

import httpx

from tgmain import core as _module
from tgmain.errors import CoreError
from tgmain.ui import TICKET_ICON, TICKET_LABEL
from tgreseller.settings import NAV_TEXTS

log = logging.getLogger("melorin.telegram.reseller")

esc = _module.esc

PAGE_SIZE = 8
SHOWN_MESSAGES = 5
SHOWN_IMAGES = 3
BODY_SHOWN = 500
FILTERS = (("open", "🟡 باز"), ("answered", "🟢 پاسخ‌داده"), ("closed", "⚫ بسته"), ("all", "همه"))
SENDERS = {"customer": "👤 مشتری", "reseller": "🏪 فروشگاه", "platform": "🎧 مدیریت"}
TICKETS_BUTTON = "🎫 تیکت‌های مشتریان"


def customer_name(c: dict) -> str:
    return str(c.get("name") or c.get("email") or c.get("telegram_id") or "ثبت نشده")


def customer_line(c: dict) -> str:
    tg = c.get("telegram_id")
    parts = [c.get("name"), tg and f"شناسهٔ تلگرام {tg}", c.get("email")]
    return "👤 مشتری: " + (" · ".join(str(x) for x in parts if x) or "ثبت نشده")


def clip(text: str, limit: int) -> str:
    """Escaped text of at most ``limit`` characters. The raw text is cut, so an entity is never split."""
    cut = text[:limit]
    while len(esc(cut)) > limit:
        cut = cut[: len(cut) - max(1, (len(esc(cut)) - limit) // 6)]
    return esc(cut) + ("…" if len(cut) < len(text) else "")


def sender_label(m: dict) -> str:
    label = SENDERS.get(m.get("sender"), "💬")
    return f"{label} · {m['sender_name']}" if m.get("sender_name") else label


def ticket_text(t: dict) -> str:
    messages = t.get("messages") or []
    lines = []
    for m in messages[-SHOWN_MESSAGES:]:
        text = clip(m.get("body") or "", BODY_SHOWN)
        if m.get("attachment_id"):
            text = f"{text}\n🖼 تصویر پیوست".strip()
        lines.append(f"<b>{esc(sender_label(m))}</b>\n{text}")
    head = (
        f"🎫 <b>#{esc(t.get('number') or '-')}</b> · {esc(t['subject'])}\n"
        f"{esc(customer_line(t['customer']))}\nوضعیت: {TICKET_LABEL.get(t['status'], esc(t['status']))}"
    )
    older = len(messages) - SHOWN_MESSAGES
    hidden = f"<i>… {older} پیام قبلی در پنل وب</i>\n\n" if older > 0 else ""
    return f"{head}\n━━━━━━━━━━\n{hidden}" + "\n\n".join(lines or ["پیامی نیست."])


class OwnerTicketsMixin:
    async def _tickets_path(self, tail: str = "") -> str:
        store = await self.store_info()
        return f"/api/v1/stores/{store['id']}/reseller/tickets{tail}"

    # ---------- input state ----------
    async def handle(self, update: dict) -> None:
        callback = update.get("callback_query")
        message = (callback.get("message") if callback else update.get("message")) or {}
        chat = (message.get("chat") or {}).get("id")
        if chat is not None and (callback or str(message.get("text") or "").strip().startswith("/")):
            self._merge_state(chat, desk=None)
        await super().handle(update)

    def _desk_reply(self, ctx) -> str | None:
        return (self.state.get(str(ctx.chat_id)) or {}).get("desk")

    async def on_text(self, ctx, text):
        tid = self._desk_reply(ctx)
        if tid and text in NAV_TEXTS:
            self._merge_state(ctx.chat_id, desk=None)
            tid = None
        if not tid:
            return await super().on_text(ctx, text)
        if not await self._owner_only(ctx):
            return self._set_state(ctx.chat_id, None)
        await self._send_desk_reply(ctx, tid, text.strip())

    async def on_file(self, ctx, message: dict) -> None:
        tid = self._desk_reply(ctx)
        if not tid:
            return await super().on_file(ctx, message)
        if not await self._owner_only(ctx):
            return self._set_state(ctx.chat_id, None)
        got = await self.telegram_image(ctx, message)  # says why when the file cannot be used; the reply stays open
        if got is None:
            return
        data, ctype = got
        att = await self.api(ctx, "POST", await self._tickets_path("/attachments"), files={"file": ("ticket-image", data, ctype)})
        await self._send_desk_reply(ctx, tid, (message.get("caption") or "").strip()[:10_000], att["id"])

    async def _send_desk_reply(self, ctx, tid: str, body: str, attachment_id: str | None = None) -> None:
        payload = {"body": body, **({"attachment_id": attachment_id} if attachment_id else {})}
        try:
            await self.api(ctx, "POST", await self._tickets_path(f"/{tid}/messages"), json=payload)
        except CoreError:  # refused (closed meanwhile, ...): the next message must not be taken for an answer
            self._set_state(ctx.chat_id, None)
            raise
        self._set_state(ctx.chat_id, None)  # before the confirmation: a retried update must not post it twice
        await self.send(ctx.chat_id, "✅ پاسخ شما ثبت شد و به مشتری اطلاع داده می‌شود.",
                        [[("📂 مشاهدهٔ تیکت", f"ctv:{tid}"), ("◀️ تیکت‌ها", "ctl:open:0")]])

    # ---------- answering and closing ----------
    async def cb_desk_reply(self, ctx, tid):
        if not await self._owner_only(ctx):
            return
        t = await self.api(ctx, "GET", await self._tickets_path(f"/{tid}"))
        if t["status"] == "closed":
            return await self.send(ctx.chat_id, "🔒 این تیکت بسته شده و دیگر پاسخ نمی‌پذیرد.")
        self._set_state(ctx.chat_id, {"desk": tid})
        await self.send(
            ctx.chat_id,
            f"✍️ پاسخ تیکت #{t.get('number') or '-'} به {customer_name(t['customer'])}:\n"
            "متن را بفرستید. برای تصویر، عکس را بفرستید و متن را زیر آن بنویسید.",
            [[("❌ انصراف", f"ctv:{tid}")]],
        )

    async def cb_desk_close(self, ctx, tid):
        if not await self._owner_only(ctx):
            return
        await self.send(
            ctx.chat_id,
            "🔒 تیکت بسته شود؟\nتیکت بسته‌شده دیگر باز نمی‌شود و نه شما و نه مشتری نمی‌توانید در آن پیام بدهید.",
            [[("🔒 بله، بسته شود", f"ctcy:{tid}")], [("↩️ انصراف", f"ctv:{tid}")]],
        )

    async def cb_desk_close_confirm(self, ctx, tid):
        if not await self._owner_only(ctx):
            return
        await self.api(ctx, "POST", await self._tickets_path(f"/{tid}/close"))
        await self.send(ctx.chat_id, "🔒 تیکت بسته شد.", [[("◀️ تیکت‌ها", "ctl:open:0")]])

    async def cmd_inbox(self, ctx, arg):
        await self._ticket_list(ctx, "open", 0)

    async def cb_desk_list(self, ctx, rest):
        status, _, offset = rest.partition(":")
        await self._ticket_list(ctx, status, int(offset) if offset.isdigit() else 0)

    async def _ticket_list(self, ctx, status: str, offset: int) -> None:
        if not await self._owner_only(ctx):
            return
        if status not in dict(FILTERS):
            status = "open"
        query = f"?limit={PAGE_SIZE}&offset={offset}" + ("" if status == "all" else f"&status={status}")
        page = await self.api(ctx, "GET", await self._tickets_path(query))
        items, total = page["items"], page["total"]
        if not items and offset:  # the page emptied since its button was drawn (tickets moved to another status)
            return await self._ticket_list(ctx, status, 0)
        rows = [
            [(f"{TICKET_ICON.get(t['status'], '⚪')} #{t.get('number') or '-'} · {customer_name(t['customer'])[:18]} · {t['subject'][:24]}",
              f"ctv:{t['id']}")]
            for t in items
        ]
        nav = []
        if offset > 0:
            nav.append(("◀️ قبلی", f"ctl:{status}:{max(0, offset - PAGE_SIZE)}"))
        if offset + PAGE_SIZE < total:
            nav.append(("بعدی ▶️", f"ctl:{status}:{offset + PAGE_SIZE}"))
        if nav:
            rows.append(nav)
        rows.append([(("• " if key == status else "") + label, f"ctl:{key}:0") for key, label in FILTERS])
        rows.append([("⬅️ مدیریت فروشگاه", "own:home")])
        head = f"<b>{TICKETS_BUTTON}</b> · {dict(FILTERS)[status]}\n"
        head += f"{offset + 1} تا {offset + len(items)} از {total}" if items else "تیکتی در این بخش نیست."
        await self.screen(ctx, head, rows)

    async def cb_desk_view(self, ctx, tid):
        if not await self._owner_only(ctx):
            return
        t = await self.api(ctx, "GET", await self._tickets_path(f"/{tid}"))
        await self.screen(ctx, ticket_text(t), self._ticket_buttons(t))
        await self._ticket_pictures(ctx, tid, (t.get("messages") or [])[-SHOWN_MESSAGES:])

    def _ticket_buttons(self, t: dict) -> list:
        actions = [] if t["status"] == "closed" else [[("✍️ پاسخ", f"ctr:{t['id']}"), ("🔒 بستن تیکت", f"ctc:{t['id']}")]]
        return actions + [[("🔄 به‌روزرسانی", f"ctv:{t['id']}"), ("◀️ تیکت‌ها", "ctl:open:0")]]

    async def _ticket_pictures(self, ctx, tid, shown: list) -> None:
        """Pictures cannot be shown inside the text. The store's own ones are not echoed back."""
        for m in [m for m in shown if m.get("sender") != "reseller" and m.get("attachment_id")][-SHOWN_IMAGES:]:
            caption = clip(sender_label(m) + (f"\n{m['body']}" if m.get("body") else ""), BODY_SHOWN)
            try:
                data, ctype = await self.api_file(ctx, await self._tickets_path(f"/{tid}/messages/{m['id']}/attachment"))
                try:
                    await self.send_photo(ctx.chat_id, data, caption, filename="ticket-image", mime=ctype)
                except httpx.HTTPStatusError:  # too tall or too large for a photo: Telegram still takes it as a file
                    await self.send_document(ctx.chat_id, data, caption, filename="ticket-image", mime=ctype)
            except (CoreError, httpx.HTTPError):
                log.warning("could not show the ticket picture %s", m["id"])  # a missing picture must not hide the thread
                await self.send(ctx.chat_id, "⚠️ یکی از تصویرهای تیکت بارگیری نشد؛ آن را در پنل وب ببینید.")
