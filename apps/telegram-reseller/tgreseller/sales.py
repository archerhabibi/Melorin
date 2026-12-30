"""The reseller's own decisions in his bot: account returns that wait for him, and refunding one of his sales.

Core computes every amount and enforces every rule; the bot shows what would move and sends the decision.
"""

from __future__ import annotations

from tgmain import core as _module

money, esc = _module.money, _module.esc

RETURN_REASONS = {"not_connecting": "وصل نمی‌شود", "slow_speed": "سرعت پایین", "wrong_purchase": "خرید اشتباه", "other": "دلیل دیگر"}
RETURN_STATES = {
    "pending_admin": "منتظر تصمیم شما",
    "disabling": "در حال غیرفعال‌سازی",
    "refunding": "وجه برگشت؛ حذف اکانت مانده",
    "restoring": "در حال فعال‌سازی دوباره",
    "restore_failed": "فعال‌سازی دوباره ناموفق",
}
REJECT_NOTE = "رد از طریق ربات"
REFUND_NOTE = "استرداد توسط نماینده از طریق ربات"
LIST_LIMIT = 8


def return_text(row: dict) -> str:
    gb = 1024**3
    used, limit = (row.get("used_bytes") or 0) / gb, (row.get("limit_bytes") or 0) / gb
    lines = [
        f"↩️ <b>{esc(row.get('username'))}</b> · {esc(row.get('customer_name') or '—')}",
        f"سفارش {esc(row.get('order_number'))} · دلیل: {RETURN_REASONS.get(row.get('reason'), esc(row.get('reason')))}",
        f"مصرف: {used:.2f} از {limit:.0f} گیگ · مرجوعی در بازه: {row.get('returns_in_window', 0)}",
        f"برگشت به مشتری: <b>{esc(money(row.get('refund_amount')))}</b> · کسر: {esc(money(row.get('deducted_amount')))} {esc(row.get('currency'))}",
        RETURN_STATES.get(row.get("status"), esc(row.get("status"))),
    ]
    return "\n".join(lines)


def return_buttons(row: dict) -> list:
    rid = row["id"]
    if row.get("status") == "pending_admin":
        return [[("✅ تأیید و برگشت وجه", f"rt:{rid}:1"), ("❌ رد", f"rt:{rid}:0")]]
    if row.get("status") in ("restore_failed", "refunding"):
        return [[("🔄 تلاش دوباره", f"rt:{rid}:r")]]
    return []


def quote_text(quote: dict) -> str:
    cur = esc(quote.get("currency"))
    return "\n".join(
        [
            f"استرداد سفارش <b>{esc(quote.get('number'))}</b>",
            f"برگشت به مشتری: <b>{esc(money(quote.get('customer_refund')))}</b> {cur}",
            f"برگشت هزینهٔ عمده به شما: <b>{esc(money(quote.get('cost_returned')))}</b> از {esc(money(quote.get('reseller_cost')))} {cur}",
            esc(quote.get("message")),
            "⚠️ قابل بازگشت نیست؛ اکانت این سفارش باطل می‌شود (در تمدید، به حالت قبل برمی‌گردد).",
        ]
    )


class OwnerSalesMixin:
    async def _sales_base(self) -> str:
        s = await self.store_info()
        return f"/api/v1/stores/{s['id']}/reseller"

    async def cmd_owner_returns(self, ctx, arg):
        if not await self._owner_only(ctx):
            return
        rows = await self.api(ctx, "GET", f"{await self._sales_base()}/account-returns")
        if not rows:
            return await self.send(ctx.chat_id, "درخواست مرجوعی منتظر تصمیمی نیست.")
        for row in rows[:LIST_LIMIT]:
            await self.send(ctx.chat_id, return_text(row), return_buttons(row) or None, html=True)
        if len(rows) > LIST_LIMIT:
            await self.send(ctx.chat_id, f"{len(rows) - LIST_LIMIT} درخواست دیگر هست؛ همه را در پنل وب ببینید.")

    async def cb_return_decide(self, ctx, rest):
        if not await self._owner_only(ctx):
            return
        rid, _, action = rest.partition(":")
        path = f"{await self._sales_base()}/account-returns/{rid}/"
        if action == "1":
            out = await self.api(ctx, "POST", path + "approve")
            done = "وجه به کیف پول مشتری برگشت ✅" if out.get("status") in ("refunding", "refunded") else "درخواست تأیید نشد."
        elif action == "0":
            out = await self.api(ctx, "POST", path + "reject", json={"reason": REJECT_NOTE})
            done = "درخواست رد شد و اکانت دوباره فعال می‌شود." if out.get("status") == "rejected" else "درخواست رد شد؛ فعال‌سازی اکانت هنوز انجام نشده است."
        elif action == "r":
            await self.api(ctx, "POST", path + "retry")
            done = "دوباره در صف انجام قرار گرفت."
        else:
            return await self.send(ctx.chat_id, "گزینه نامعتبر است.")
        await self.send(ctx.chat_id, done)

    async def cmd_owner_orders(self, ctx, arg):
        if not await self._owner_only(ctx):
            return
        rows = await self.api(ctx, "GET", f"{await self._sales_base()}/orders?limit=30")
        rows = [o for o in rows if o.get("refundable")][:LIST_LIMIT]
        if not rows:
            return await self.send(ctx.chat_id, "سفارش قابل استردادی در فروش‌های اخیر نیست. جستجو در پنل وب انجام می‌شود.")
        buttons = [[(f"{o['number']} · {o.get('username') or o.get('customer_name') or '—'} · {money(o['total'])}", f"rf:{o['id']}")] for o in rows]
        await self.send(ctx.chat_id, "🧾 کدام سفارش استرداد شود؟ پیش از انجام، مبلغ‌ها را می‌بینید.", buttons)

    async def cb_refund_ask(self, ctx, order_id):
        if not await self._owner_only(ctx):
            return
        quote = await self.api(ctx, "GET", f"{await self._sales_base()}/orders/{order_id}/refund-quote")
        await self.send(ctx.chat_id, quote_text(quote), [[("✅ بله، استرداد کن", f"rfy:{order_id}"), ("انصراف", "mg:sales")]], html=True)

    async def cb_refund_do(self, ctx, order_id):
        if not await self._owner_only(ctx):
            return
        out = await self.api(ctx, "POST", f"{await self._sales_base()}/orders/{order_id}/refund", json={"reason": REFUND_NOTE})
        await self.send(ctx.chat_id, f"استرداد ثبت شد ✅ مبلغ {money(out.get('customer_refund'))} به کیف پول مشتری برگشت.")
