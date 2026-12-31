"""Async outbox worker. V1 uses PostgreSQL polling and row locks; Redis/ARQ is a swappable boundary."""

import datetime as dt
import logging
import uuid

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from melorin.domain.order_state import VpnSource, VpnStatus, set_vpn_status
from melorin.core import brand, events
from melorin.core.config import get_settings
from melorin.core.db import session_factory, utcnow
from melorin.channels.telegram.bot_api import TelegramApiError
from melorin.domain import messaging_policy
from melorin.domain.notification_dedup import EVENT_ID_FIELD, effective_key
from melorin.core.metrics import inc
from melorin.core.redact import scrub
from melorin import models  # noqa: F401, register all SQLAlchemy mappers before worker sessions
from melorin.kernel.models.identity import User
from melorin.kernel.models.notifications import Notification
from melorin.kernel.models.system import OutboxEvent
from melorin.modules.orders import provisioning as vpn
from melorin.modules.vpn_accounts import sync
from melorin.modules.panel_integrations.adapters.base import optional_ops
from melorin.modules.panel_integrations.adapters.registry import build_adapter, seed_adapter
from melorin.modules.panel_integrations.adapters.lifecycle import close_adapter
from melorin.kernel.models.vpn import Panel, VpnAccount

log = logging.getLogger("melorin.worker")


async def claim_batch(session, n=20):
    # Recover workers killed after claiming a row. A claim is leased, not permanent.
    lease_cutoff = utcnow() - dt.timedelta(minutes=10)
    await session.execute(
        update(OutboxEvent)
        .where(OutboxEvent.status == "processing", OutboxEvent.locked_at < lease_cutoff)
        .values(status="pending", locked_at=None, available_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    q = (
        select(OutboxEvent)
        .where(OutboxEvent.status == "pending", OutboxEvent.available_at <= utcnow())
        .order_by(OutboxEvent.created_at)
        .limit(n)
        .with_for_update(skip_locked=True)
    )
    rows = (await session.scalars(q)).all()
    for e in rows:
        e.status, e.locked_at = "processing", utcnow()
    await session.commit()
    return rows


async def _webhook(session, event_type: str, payload: dict, event_id: str):
    """Best-effort enqueue only. Delivery is separate, signed and retried by the webhook worker."""
    store_id = payload.get("store_id")
    if not store_id:
        return
    try:
        from melorin.modules.webhooks.service import enqueue_event

        await enqueue_event(session, store_id=uuid.UUID(str(store_id)), event_type=event_type, payload=payload, event_id=event_id)
    except Exception:
        log.exception("webhook enqueue failed event=%s", event_id)


def _oid(p: dict, key: str = "order_id") -> uuid.UUID:
    return uuid.UUID(str(p[key]))


# One small handler per outbox topic. Handlers resolve their collaborators (``vpn``, ``_webhook``, ``_notify`` ...) from
# this module's globals at call time, so tests can still patch them. Behaviour per topic is unchanged from the former
# ``elif`` chain: same calls, same order, same webhook event names and idempotency keys.
async def _on_order_paid(session, p: dict):
    await vpn.provision_order(session, _oid(p))


async def _on_provisioning_failed(session, p: dict):
    # The admin hears about it in the group's errors topic (eventcenter.rules.tap), not in a DM: 2026-11-26 routing rule.
    await _webhook(session, "order.provisioning_failed", p, f"order.provisioning_failed:{p.get('order_id')}")


async def _settle_rewards(session, order_id, *, reverse: bool) -> None:
    """Run the reward engines in the order fixed by ``domain.order_rewards`` (the single stacking policy)."""
    from melorin.domain.order_rewards import REVERSE_ORDER, SETTLE_ORDER, RewardEngine
    from melorin.modules.loyalty import service as loyalty
    from melorin.modules.referral import service as referral

    steps = {
        RewardEngine.REFERRAL: referral.on_order_refunded if reverse else referral.on_order_completed,
        RewardEngine.LOYALTY: loyalty.on_order_refunded if reverse else loyalty.on_order_completed,
    }
    for engine in REVERSE_ORDER if reverse else SETTLE_ORDER:
        await steps[engine](session, order_id)


async def _on_order_completed(session, p: dict):
    await _settle_rewards(session, _oid(p), reverse=False)
    await _webhook(session, "order.completed", p, f"order.completed:{p.get('order_id')}")


async def _on_order_delivery(session, p: dict):
    from melorin.modules.orders.delivery import deliver_order

    await deliver_order(session, _oid(p))


async def _on_order_refunded(session, p: dict):
    await _settle_rewards(session, _oid(p), reverse=True)
    await _webhook(session, "order.refunded", p, f"order.refunded:{p.get('order_id')}")


async def _on_account_returned(session, p: dict):
    """Customer returns reverse referral and loyalty rewards with the customer-return-specific no-negative-points rule."""
    from melorin.modules.loyalty import service as loyalty
    from melorin.modules.referral import service as referral

    order_id = _oid(p)
    await referral.on_order_refunded(session, order_id)
    await loyalty.on_order_returned(session, order_id)
    await _webhook(session, "account.returned", p, f"account.returned:{p.get('account_return_id')}")


async def _on_account_return_finalize(session, p: dict):
    from melorin.modules.orders.service.account_return import finalize_return

    await finalize_return(session, _oid(p, "account_return_id"))


async def _on_account_return_restore(session, p: dict):
    from melorin.modules.orders.service.account_return import restore_return

    await restore_return(session, _oid(p, "account_return_id"))


async def _on_vpn_revoke(session, p: dict):
    await revoke_account(session, _oid(p, "vpn_account_id"))


async def _on_vpn_renewal_rollback(session, p: dict):
    await rollback_renewal(session, p)


async def _on_notify(session, p: dict):
    kind = p.get("kind")
    title = p.get("title")
    if not title:  # a notice with no title is headed by the name of the store it belongs to (the product name only without one)
        try:
            store_id = uuid.UUID(str(p["store_id"])) if p.get("store_id") else None
        except ValueError:
            store_id = None
        title = await brand.store_brand(session, store_id)
    await _notify(session, p, p.get("kind", "general"), title, p.get("body", ""))
    if p.get("store_id") and kind in ("vpn_expired", "vpn_near_expiry"):
        await _webhook(
            session,
            "vpn_account.expired" if kind == "vpn_expired" else "vpn_account.near_expiry",
            p,
            f"{kind}:{p.get('dedup_key') or p.get('user_id')}",
        )


async def _on_admin_alert(session, p: dict):
    await _notify_admins(session, p)


async def _on_event_center(session, p: dict):
    await _event_center(session, p)


async def _on_event_center_deliver(session, p: dict):
    from melorin.modules.eventcenter import service as event_center

    await event_center.deliver(session, p)


async def _on_receipt_ocr(session, p: dict):
    from melorin.modules.payments import ocr_job

    await ocr_job.run(session, p)


def _webhook_only(event_name: str, key):
    """Handler for topics that only fan out to reseller webhooks; ``key(p)`` builds the idempotent event id."""

    async def handler(session, p: dict):
        await _webhook(session, event_name, p, f"{event_name}:{key(p)}")

    return handler


async def _on_reseller_debt(session, p: dict):
    from melorin.modules.reseller import debt_notice

    await _webhook(session, "reseller.debt", p, f"reseller.debt:{p.get('store_id')}:{p.get('state')}:{p.get('balance')}")
    if p.get("store_id") and p.get("state") in debt_notice.TITLES:
        await debt_notice.tell_reseller(
            session, uuid.UUID(str(p["store_id"])), str(p.get("state")), balance=p.get("balance"), limit=p.get("limit")
        )


_TOPIC_HANDLERS = {
    events.ORDER_PAID: _on_order_paid,
    events.PROVISIONING_FAILED: _on_provisioning_failed,
    events.ORDER_COMPLETED: _on_order_completed,
    events.ORDER_DELIVERY: _on_order_delivery,
    events.ORDER_REFUNDED: _on_order_refunded,
    events.ACCOUNT_RETURNED: _on_account_returned,
    events.ACCOUNT_RETURN_FINALIZE: _on_account_return_finalize,
    events.ACCOUNT_RETURN_RESTORE: _on_account_return_restore,
    events.VPN_REVOKE: _on_vpn_revoke,
    events.VPN_RENEWAL_ROLLBACK: _on_vpn_renewal_rollback,
    events.NOTIFY: _on_notify,
    events.ADMIN_ALERT: _on_admin_alert,
    events.EVENT_CENTER: _on_event_center,
    events.EVENT_CENTER_DELIVER: _on_event_center_deliver,
    events.TICKET_UPDATED: _on_event_center,
    events.RECEIPT_OCR: _on_receipt_ocr,
    events.PAYMENT_SUCCEEDED: _webhook_only("payment.succeeded", lambda p: p.get("payment_id")),
    events.PAYMENT_FAILED: _webhook_only("payment.failed", lambda p: p.get("payment_id")),
    events.WALLET_CHANGED: _webhook_only("wallet.changed", lambda p: f"{p.get('wallet_id')}:{p.get('amount')}:{p.get('balance')}"),
    events.RESELLER_DEBT: _on_reseller_debt,
}


OUTBOX_MAX_BACKOFF = 1800  # seconds
OUTBOX_MAX_RETRY_AFTER = 3600  # a Telegram flood-wait longer than this is not waited out in one step


def _retry_delay(attempts: int, exc: Exception) -> int:
    """Seconds before the next outbox attempt: exponential backoff, but never sooner than Telegram's ``retry_after``.

    A 429 answer tells exactly how long the bot must wait; retrying earlier only extends the flood-wait.
    """
    delay = min(OUTBOX_MAX_BACKOFF, 2 ** min(attempts, 8))
    retry_after = getattr(exc, "retry_after", None)
    if isinstance(retry_after, int) and retry_after > 0:
        delay = max(delay, min(OUTBOX_MAX_RETRY_AFTER, retry_after + 1))
    return delay


async def process_event(e: OutboxEvent):
    event_id = e.id
    async with session_factory()() as session:
        try:
            # claim_batch commits before returning, so never mutate its
            # detached ORM instance. Re-load the row in this session.
            reloaded = await session.get(OutboxEvent, event_id, with_for_update=True)
            if reloaded is None or reloaded.status != "processing":
                return
            e = reloaded
            handler = _TOPIC_HANDLERS.get(e.topic)
            if handler is not None:  # unknown topics are acknowledged without work, as before
                await handler(session, {**(e.payload or {}), EVENT_ID_FIELD: str(e.id)})  # the event id drives notification dedup
            if e.topic != events.EVENT_CENTER_DELIVER:  # Telegram fan-out: best-effort, inside a SAVEPOINT, never fails the event
                from melorin.modules.eventcenter import rules as event_center_rules

                await event_center_rules.tap(session, e)
            e.status, e.processed_at, e.last_error = "processed", utcnow(), None
            await session.commit()
            inc("melorin_outbox_events_total", topic=e.topic, result="processed")
        except Exception as ex:
            if isinstance(ex, SQLAlchemyError):
                # SQL errors can contain query parameters and leave PostgreSQL's transaction unusable.
                log.error("outbox database failure %s (%s)", event_id, type(ex).__name__)
                await session.rollback()
                error = f"Database error: {type(ex).__name__}"
            else:
                log.exception("outbox failed %s", event_id)
                if not session.is_active:
                    await session.rollback()
                error = scrub(str(ex))  # an HTTP error text can hold the request URL, bot token included
            failed = await session.get(OutboxEvent, event_id, with_for_update=True)
            if failed is not None and failed.status == "processing":
                failed.status, failed.attempts, failed.last_error = "pending", failed.attempts + 1, error
                failed.available_at = utcnow() + dt.timedelta(seconds=_retry_delay(failed.attempts, ex))
                from melorin.modules.eventcenter import rules as event_center_rules

                await event_center_rules.report_outbox_failure(session, failed)
                await session.commit()
                inc("melorin_outbox_events_total", topic=failed.topic, result="retry")


async def _notify(session, p: dict, kind: str, title: str, body: str = ""):
    if not p.get("user_id"):
        return
    if not messaging_policy.dm_allowed(kind):  # event-center-only kinds never become a DM
        inc("melorin_notifications_total", channel="telegram", result="policy_skipped")
        return
    user_id = uuid.UUID(str(p["user_id"]))
    dedup_key = effective_key(p, str(user_id), "telegram")
    n = await session.scalar(select(Notification).where(Notification.dedup_key == dedup_key)) if dedup_key else None
    if n and n.telegram_status == "sent":
        return
    if n is None:
        n = Notification(
            user_id=user_id,
            store_id=uuid.UUID(str(p["store_id"])) if p.get("store_id") else None,
            kind=kind,
            title=title,
            body=body,
            dedup_key=dedup_key,
        )
        session.add(n)
        await session.flush()
    from melorin.modules.notifications.dispatch import telegram_target

    target = await telegram_target(session, user_id, n.store_id, get_settings())
    if target is None:
        n.telegram_status = "skipped"
        return
    kwargs = {"reply_markup": p["reply_markup"]} if isinstance(p.get("reply_markup"), dict) else {}
    # a store owner must hear it even when his store's bot cannot reach him (blocked, never started, token rejected)
    fallback = n.store_id is not None and messaging_policy.route_for(kind).audience == messaging_policy.STORE_OWNER
    try:
        try:
            await target[0].send_message(target[1], f"{title}\n{body}", **kwargs)
        except TelegramApiError as ex:
            other = await telegram_target(session, user_id, None, get_settings()) if fallback and ex.permanent else None
            if other is None:
                raise
            # no reply_markup: its callbacks (ctv:, mg:...) exist only in the store's bot, the other one would refuse them
            await other[0].send_message(other[1], f"{title}\n{body}")
        n.telegram_status = "sent"
        inc("melorin_notifications_total", channel="telegram", result="sent")
    except TelegramApiError as ex:
        n.telegram_status = "failed"
        inc("melorin_notifications_total", channel="telegram", result="failed")
        if ex.code not in (400, 403):  # transient, or a rejected bot token that the owner can replace: try again later
            raise
        log.warning("notification %s of kind %s cannot be delivered: telegram %s", n.id, kind, ex.code)
    except Exception:
        n.telegram_status = "failed"
        inc("melorin_notifications_total", channel="telegram", result="failed")
        raise


async def _notify_admins(session, p: dict):
    """Bot DM to every active super admin for one admin notice (``admin.alert``; payload ``kind`` + ``text``).

    Only the kinds ``domain.messaging_policy`` marks as DM kinds (panel/node failures, customers' payments) are delivered; anything
    else is dropped and counted, so a caller cannot widen the DM set by accident. The first line of the text is the title.
    Each admin has their own dedup key (event id + admin), so an outbox retry never re-sends to admins who already received it,
    and one unreachable admin does not block the others.
    """
    kind = str(p.get("kind") or "")
    if not messaging_policy.admin_dm(kind):
        inc("melorin_notifications_total", channel="telegram", result="policy_skipped")
        return
    title, _, body = str(p.get("text") or "").partition("\n")
    admin_ids = (await session.scalars(select(User.id).where(User.is_super_admin.is_(True), User.is_active.is_(True)))).all()
    errors: list[Exception] = []
    for admin_id in admin_ids:
        try:
            await _notify(session, {"user_id": admin_id, EVENT_ID_FIELD: p.get(EVENT_ID_FIELD)}, kind, title[:200], body)
        except Exception as ex:  # one unreachable admin must not block the others
            errors.append(ex)
    if errors:
        raise errors[0]  # outbox retries; admins already marked "sent" are skipped via dedup


async def _event_center(session, p: dict):
    # Telegram delivery is queued by eventcenter.rules.tap() right after this handler; here we only keep the log line.
    log.info("event-center store=%s topic=%s text=%s", p.get("store_id"), p.get("topic"), p.get("text"))


async def revoke_account(session, account_id):
    a = await session.get(VpnAccount, account_id)
    if not a or not a.panel_id:
        return
    panel = await session.get(Panel, a.panel_id)
    adapter = build_adapter(panel)
    try:
        seed_adapter(adapter, a)
        await adapter.revoke_account(a.username)
    finally:
        await close_adapter(adapter)
    set_vpn_status(a, VpnStatus.REVOKED, source=VpnSource.RETURN)
    await session.commit()


async def rollback_renewal(session, payload):
    account = await session.get(VpnAccount, uuid.UUID(str(payload["vpn_account_id"])), with_for_update=True)
    if not account or not account.panel_id:
        return
    before = payload.get("before") or {}
    panel = await session.get(Panel, account.panel_id)
    if payload.get("mode") == "queue":
        # PG-09: a refunded PREPAID renewal never touched the running package, so only the queued one is taken back. When the
        # queued package already started (the slot is empty) there is nothing to undo on the panel: money back is a support case.
        if account.queued_plan:
            adapter = build_adapter(panel)
            try:
                seed_adapter(adapter, account)
                await optional_ops(adapter).clear_next_plan(account.username)
            finally:
                await close_adapter(adapter)
            account.queued_plan = None
            await session.commit()
        return
    adapter = build_adapter(panel)
    try:
        seed_adapter(adapter, account)
        pa = await adapter.extend_account(
            account.username,
            expire_at=dt.datetime.fromisoformat(before["expires_at"]) if before.get("expires_at") else None,
            traffic_bytes=int(before.get("traffic_limit_bytes") or 0),
        )
    finally:
        await close_adapter(adapter)
    sync.record_sale(account, pa.expire_at, pa.traffic_limit_bytes)  # R10: back to what was applied before the refunded renewal
    await session.commit()


async def claim_webhook_batch(session, n=20):
    from melorin.kernel.models.webhooks import WebhookDelivery

    lease_cutoff = utcnow() - dt.timedelta(minutes=10)
    await session.execute(
        update(WebhookDelivery)
        .where(WebhookDelivery.status == "delivering", WebhookDelivery.updated_at < lease_cutoff)
        .values(status="pending", next_attempt_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    q = (
        select(WebhookDelivery)
        .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= utcnow())
        .order_by(WebhookDelivery.created_at)
        .limit(n)
        .with_for_update(skip_locked=True)
    )
    rows = (await session.scalars(q)).all()
    for d in rows:
        d.status = "delivering"
    await session.commit()
    return rows


async def process_webhook(d):
    async with session_factory()() as session:
        try:
            from melorin.modules.webhooks.service import deliver_one

            await deliver_one(session, d.id)
        except Exception:
            log.exception("webhook delivery failed id=%s", d.id)
