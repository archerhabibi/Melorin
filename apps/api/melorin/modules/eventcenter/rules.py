"""Event Center rules: which outbox events become which Telegram message in which topic (SRS §17).

``tap`` is called by the worker after the normal handler of an outbox event succeeded. It is best-effort and runs inside a
SAVEPOINT, so a bug here can never undo or repeat the money/order work the event stands for.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import func, select

from melorin.core.fmt import format_amount
from melorin.core import events, settings_store, store_team
from melorin.domain import messaging_policy
from melorin.domain.order_state import OrderStatus
from melorin.kernel.models.identity import User
from melorin.kernel.models.orders import Order
from melorin.kernel.models.payments import Payment
from melorin.kernel.models.stores import Store
from melorin.kernel.models.system import OutboxEvent
from melorin.kernel.models.tickets import Ticket, TicketMessage
from melorin.modules.eventcenter import service, topics

log = logging.getLogger("melorin.eventcenter")

OUTBOX_FAILURE_THRESHOLD = 5  # an outbox event that failed this many times is reported once to the errors topic

Rule = Callable[[object, OutboxEvent, dict], Awaitable[tuple | None]]
# A rule returns (store_id, topic, text) or None when the event is not worth a message. An optional 4th item is the notice ``kind``
# (``domain.messaging_policy``): the policy, not the rule, decides whether the notice also reaches the admin's bot DM.


def _uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


async def _order(session, p: dict) -> Order | None:
    oid = _uuid(p.get("order_id"))
    return await session.get(Order, oid) if oid else None


async def _order_rule(session, label: str, p: dict, *, test_text: str | None = None) -> tuple[uuid.UUID | None, str, str] | None:
    """A test order is free and has no sale to report: it is announced only when it completes, in the test-accounts topic
    (``test_text``); every other test-order event stays silent. Real orders go to the orders topic."""
    order = await _order(session, p)
    if order is None:
        return None
    if order.kind == "test":
        return (order.store_id, topics.TESTS, f"{test_text}\nسفارش: {order.number}") if test_text else None
    if order.kind == "manual":
        return None  # assigned by an admin, not a sale: nothing to announce in the orders topic (the audit trail records it)
    return order.store_id, topics.ORDERS, f"{label}\nسفارش: {order.number}\nمبلغ: {format_amount(order.total, order.currency)}"


async def _paid(session, e, p):
    return await _order_rule(session, "🛒 سفارش پرداخت شد", p)


async def _completed(session, e, p):
    return await _order_rule(session, "✅ سفارش تکمیل شد", p, test_text="🧪 اکانت تست ساخته شد")


async def _refunded(session, e, p):
    return await _order_rule(session, "↩️ سفارش بازگشت وجه شد", p)


async def _payment(session, label: str, p: dict, kind: str) -> tuple[uuid.UUID | None, str, str, str] | None:
    pid = _uuid(p.get("payment_id"))
    pay = await session.get(Payment, pid) if pid else None
    if pay is None:
        return None
    text = f"{label}\nمبلغ: {format_amount(pay.amount, pay.currency)}\nروش: {pay.provider}\nشناسه: {pay.id}"
    return pay.store_id, topics.PAYMENTS, text, kind


async def _pay_ok(session, e, p):
    """A payment that succeeded on its own (a gateway, a bank SMS) is a DM kind. One a human just approved, or a provisional credit
    (which has its own DM, ``payment_grace_credited``), would only echo what the admin did or was already told: group only."""
    pid = _uuid(p.get("payment_id"))
    pay = await session.get(Payment, pid) if pid else None
    quiet = pay is not None and (pay.reviewed_by is not None or ((pay.meta or {}).get("provisional") or {}).get("state") == "open")
    return await _payment(session, "💳 پرداخت موفق", p, "payment_approved" if quiet else "payment_succeeded")


async def _pay_failed(session, e, p):
    return await _payment(session, "⚠️ پرداخت ناموفق", p, "payment_failed")


async def _debt(session, e, p):
    store_id, state = _uuid(p.get("store_id")), str(p.get("state") or "")
    if store_id is None:
        return None
    if state == "reached":
        return store_id, topics.DEBT, "⛔ سقف بدهی نماینده پر شد؛ فروش این فروشگاه متوقف است."
    if state == "near":
        line = f"\nتراز: {format_amount(p.get('balance'))}  سقف: {format_amount(p.get('limit'))}" if p.get("limit") is not None else ""
        return store_id, topics.DEBT, f"🟠 بدهی نماینده نزدیک سقف است.{line}"
    return None


def provisioning_outcome(order: Order) -> str:
    """The line that says what became of the customer's money. The event is emitted with a short delay so an auto-refund has
    finished by the time this is read; it is part of the group notice because a provisioning failure no longer pings the admin's DM."""
    if order.status == OrderStatus.REFUNDED:
        return "\n✅ مبلغ به‌صورت خودکار به کیف پول مشتری برگشت داده شد."
    if order.status in (OrderStatus.PROVISIONING_FAILED, OrderStatus.REFUND_PENDING):
        return "\n❌ بازگشت خودکار وجه انجام نشد؛ لطفاً سفارش را دستی بررسی کنید."
    return ""


async def _provisioning_failed(session, e, p):
    order = await _order(session, p)
    if order is None:
        return None
    error = str(p.get("error") or "نامشخص")[:300]
    text = f"❗ ساخت اکانت ناموفق بود\nسفارش: {order.number}\nخطا: {error}{provisioning_outcome(order)}"
    return order.store_id, topics.ERRORS, text, "provisioning_failed"


async def _ticket(session, e, p):
    """Announce only a customer's own message (new ticket / new reply).

    The event names the message (``message_id``). Status or priority changes, staff replies and internal notes carry no
    customer message, so they stay silent - otherwise every status change would repeat the last customer reply.
    """
    mid = _uuid(p.get("message_id"))
    message = await session.get(TicketMessage, mid) if mid else None
    if message is None or message.is_staff or message.is_internal:
        return None
    ticket = await session.get(Ticket, message.ticket_id)
    if ticket is None:
        return None
    # A platform administrator's ticket in a reseller store is the platform's: the reseller's group must not hear of it.
    by_platform = await session.scalar(store_team.platform_user_ids().where(User.id == ticket.user_id))
    count = await session.scalar(select(func.count()).select_from(TicketMessage).where(TicketMessage.ticket_id == ticket.id)) or 0
    head = "🎫 تیکت جدید" if count <= 1 else "💬 پاسخ جدید مشتری در تیکت"
    return None if by_platform else ticket.store_id, topics.TICKETS, f"{head}\nتیکت: {ticket.number}\nموضوع: {ticket.subject[:120]}"


async def _manual(session, e, p):
    """Events written straight for the Event Center (``eventcenter.send``): payload carries store_id / topic / text and, for an
    admin notice, its ``kind`` (``events.emit_admin_notice``)."""
    topic, text = str(p.get("topic") or ""), str(p.get("text") or "")
    if topic not in topics.TOPICS or not text:
        return None
    return _uuid(p.get("store_id")), topic, text, (str(p["kind"]) if p.get("kind") else None)


RULES: dict[str, Rule] = {
    events.ORDER_PAID: _paid,
    events.ORDER_COMPLETED: _completed,
    events.ORDER_REFUNDED: _refunded,
    events.PAYMENT_SUCCEEDED: _pay_ok,
    events.PAYMENT_FAILED: _pay_failed,
    events.RESELLER_DEBT: _debt,
    events.PROVISIONING_FAILED: _provisioning_failed,
    events.TICKET_UPDATED: _ticket,
    events.EVENT_CENTER: _manual,
}


async def _dm_text(session, kind: str, store_id: uuid.UUID | None, text: str) -> str | None:
    """The text of the admin's bot DM, or None when this event is not the admin's to be pinged about.

    The platform's own scope (no store, or the Main Store) is always the admin's. A reseller store's event belongs to that reseller
    (his own group) unless the kind says otherwise (``Route.all_stores``: a provisioning failure is on the platform's panels); then the
    DM names the store, like the admin's copy in the group does."""
    store = await session.get(Store, store_id) if store_id else None
    if store is None or store.kind != "reseller":
        return text
    return f"[{store.name}] {text}" if messaging_policy.admin_route(kind).all_stores else None


# Notices that wait for a decision: the owner's message carries the button that opens the waiting payments in the store bot.
_OWNER_MUST_DECIDE = ("payment_receipt_review", "payment_grace_credited", "payment_sms_ambiguous")


async def _tell_store_owner(session, e: OutboxEvent, kind: str, store_id: uuid.UUID | None, text: str) -> None:
    """A customer's payment in a reseller store is that reseller's business alone. The DM the admin gets for the Main Store goes
    to the store's owner, through the store's own bot."""
    if messaging_policy.admin_route(kind).topic != topics.PAYMENTS:
        return
    store = await session.get(Store, store_id) if store_id else None
    if store is None or store.kind != "reseller" or not store.owner_user_id:
        return
    title, _, body = text.partition("\n")
    button = None
    if kind in _OWNER_MUST_DECIDE:
        if not await settings_store.bot_management_on(session):  # the store bot would refuse the button
            body = f"{body}\n\n{settings_store.WEB_PANEL_HINT}"
        elif store.bot_token_enc:  # without its own bot the callback would reach a bot that lacks it
            button = {"inline_keyboard": [[{"text": "💳 دیدن رسید و تصمیم", "callback_data": "mg:payments"}]]}
    for user_id in await store_team.reseller_user_ids(session, store):  # every reseller account of the store may decide
        suffix = "" if user_id == store.owner_user_id else f":{user_id}"
        await events.emit_user_notice(
            session,
            user_id,
            store.id,
            "payment",
            title[:200],
            body,
            payload_dedup_key=f"owner-payment:{e.id}{suffix}",
            dedup_key=f"own:{e.id}{suffix}",
            reply_markup=button,
        )


async def tap(session, e: OutboxEvent) -> int:
    """Queue the Telegram deliveries for one processed outbox event. Never raises; returns how many group deliveries were queued.

    The group delivery is always queued. The admin's bot DM is queued ONLY when the notice's kind is a DM kind in
    ``domain.messaging_policy`` (the very important ones) and the notice is about the platform's own scope (or the kind covers every store).
    """
    rule = RULES.get(e.topic)
    if rule is None:
        return 0
    try:
        async with session.begin_nested():
            hit = await rule(session, e, e.payload or {})
            if hit is None:
                return 0
            store_id, topic, text, *rest = hit
            kind = rest[0] if rest else None
            queued = await service.publish(session, store_id=store_id, topic=topic, text=text, source_key=str(e.id))
            if kind and messaging_policy.admin_dm(kind):
                dm = await _dm_text(session, kind, store_id, text)
                if dm is not None:
                    await events.emit_admin_dm(session, kind, dm, store_id=store_id, dedup_key=f"adm:{e.id}")
                await _tell_store_owner(session, e, kind, store_id, text)
            return queued
    except Exception:
        log.exception("event-center rule failed topic=%s event=%s", e.topic, e.id)
        return 0


async def report_outbox_failure(session, e: OutboxEvent) -> None:
    """An outbox event that keeps failing is reported once (dedup by event id) to the admin's errors topic and bot DM.

    The delivery events themselves are never reported: a failing ``eventcenter.deliver`` or ``admin.alert`` (Telegram down) would
    otherwise queue a new ``admin.alert`` that fails the same way and is reported again, one more event every retry cycle."""
    if e.attempts != OUTBOX_FAILURE_THRESHOLD or e.topic in (events.EVENT_CENTER_DELIVER, events.ADMIN_ALERT):
        return
    try:
        async with session.begin_nested():
            text = f"🛑 رویداد {e.topic} بارها ناموفق بود ({e.attempts} بار)\nخطا: {str(e.last_error or '')[:250]}"
            await service.publish(session, store_id=None, topic=topics.ERRORS, text=text, source_key=f"fail:{e.id}")
            await events.emit_admin_dm(session, "outbox_failure", text, dedup_key=f"adm:fail:{e.id}")
    except Exception:
        log.exception("event-center failure report failed event=%s", e.id)


def _size(n: int | None) -> str:
    if not n:
        return "نامشخص"
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def backup_text(status: str, size: int | None, details: str | None, target: str = "melorin") -> str:
    """The admin-facing text of one backup run. The server path is never included; error detail is clipped."""
    label = "پشتیبان‌گیری از پنل پاسارگارد" if target == "panel" else "پشتیبان‌گیری"
    if status == "succeeded":
        where = "کپی روی S3 هم انجام شد" if "copied to S3" in (details or "") else "فقط روی سرور (ارسال به S3 غیرفعال است)"
        return f"💾 {label} موفق بود\nحجم: {_size(size)}\n{where}"
    if status == "partial":
        head = (
            "🟠 پشتیبان محلی پنل پاسارگارد ساخته شد ولی ارسال به S3 ناموفق بود"
            if target == "panel"
            else "🟠 پشتیبان محلی ساخته شد ولی ارسال به S3 ناموفق بود"
        )
        return f"{head}\nحجم: {_size(size)}\nخطا: {str(details or '')[-250:]}"
    return f"🔴 {label} ناموفق بود\nخطا: {str(details or 'نامشخص')[:250]}"


async def notify_backup(session, run) -> None:
    """Tell the admin how a backup run ended (once per run): a failed backup also reaches the bot DM (``backup_failed``), a successful
    one or one whose only problem is the S3 copy (``backup_partial``) stays in the backup topic. Best-effort: a failed notice never
    fails the backup."""
    kind = {"succeeded": "backup_succeeded", "partial": "backup_partial"}.get(run.status, "backup_failed")
    try:
        async with session.begin_nested():
            await events.emit_admin_notice(
                session,
                kind,
                backup_text(run.status, run.size, run.details, getattr(run, "target", "melorin")),
                dedup_key=f"ec:backup:{run.id}",
            )
    except Exception:
        log.exception("event-center backup notice failed run=%s", getattr(run, "id", None))
