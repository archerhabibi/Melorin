"""Transactional outbox. emit() writes in the caller's transaction; the worker delivers at-least-once."""

import datetime as dt
import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core.context import correlation_id
from melorin.core.db import utcnow
from melorin.core.metrics import inc
from melorin.domain import messaging_policy
from melorin.kernel.models.system import OutboxEvent

# Topics
ORDER_PAID = "order.paid"
ORDER_COMPLETED = "order.completed"
ORDER_DELIVERY = "order.delivery"
ORDER_REFUNDED = "order.refunded"
ACCOUNT_RETURNED = "account.returned"
ACCOUNT_RETURN_FINALIZE = "account.return.finalize"
ACCOUNT_RETURN_RESTORE = "account.return.restore"
PROVISIONING_FAILED = "provisioning.failed"
PAYMENT_SUCCEEDED = "payment.succeeded"
PAYMENT_REVIEW = "payment.awaiting_review"
PAYMENT_FAILED = "payment.failed"
VPN_EXPIRED = "vpn.expired"
VPN_NEAR_EXPIRY = "vpn.near_expiry"
WALLET_CHANGED = "wallet.changed"
RESELLER_DEBT = "reseller.debt"
NOTIFY = "notification.send"
EVENT_CENTER = "eventcenter.send"
EVENT_CENTER_DELIVER = "eventcenter.deliver"
ADMIN_ALERT = "admin.alert"  # the admin's bot DM (only the very important kinds; see domain.messaging_policy)
VPN_REVOKE = "vpn.revoke"
VPN_RENEWAL_ROLLBACK = "vpn.renewal_rollback"
TICKET_UPDATED = "ticket.updated"
RECEIPT_OCR = "payments.receipt_ocr"  # V01 V-21: the receipt is read by the worker, never inside the upload request

log = logging.getLogger("melorin.events")

# Audit T50: every topic's payload shape, as (required keys, optional keys). ``None`` for optional means free-form (the topic is
# declared but no emit() site builds a literal payload for it today). The AST test in tests/test_event_payload_schema.py checks
# every emit() call against this table, so a new or changed payload cannot ship without updating it. At runtime a mismatch is only
# logged and counted (melorin_outbox_payload_invalid_total): emit() never raises for it, so behaviour is unchanged.
PAYLOAD_SCHEMA: dict[str, tuple[frozenset[str], frozenset[str] | None]] = {
    ORDER_PAID: (frozenset({"order_id"}), frozenset({"retry_generation"})),
    ORDER_COMPLETED: (frozenset({"order_id", "store_id", "vpn_account_id"}), frozenset()),
    ORDER_DELIVERY: (frozenset({"order_id", "store_id"}), frozenset()),
    ORDER_REFUNDED: (frozenset({"order_id", "store_id"}), frozenset()),
    ACCOUNT_RETURNED: (
        frozenset({"account_return_id", "order_id", "store_id", "user_id", "refund_amount", "deducted_amount", "reason"}),
        frozenset(),
    ),
    ACCOUNT_RETURN_FINALIZE: (frozenset({"account_return_id", "store_id", "vpn_account_id"}), frozenset()),
    ACCOUNT_RETURN_RESTORE: (frozenset({"account_return_id"}), frozenset()),
    PROVISIONING_FAILED: (frozenset({"auto_refund", "error", "order_id", "store_id"}), frozenset()),
    PAYMENT_SUCCEEDED: (frozenset({"payment_id", "store_id"}), frozenset()),
    PAYMENT_REVIEW: (frozenset(), None),
    PAYMENT_FAILED: (frozenset({"payment_id", "store_id"}), frozenset()),
    VPN_EXPIRED: (frozenset(), None),
    VPN_NEAR_EXPIRY: (frozenset(), None),
    WALLET_CHANGED: (frozenset({"amount", "balance", "kind", "store_id", "user_id", "wallet_id"}), frozenset()),
    RESELLER_DEBT: (frozenset({"state", "store_id"}), frozenset({"balance", "limit"})),
    NOTIFY: (frozenset({"body", "kind", "title", "user_id"}), frozenset({"store_id", "dedup_key", "reply_markup"})),
    EVENT_CENTER: (frozenset({"store_id", "text", "topic"}), frozenset({"kind"})),
    EVENT_CENTER_DELIVER: (frozenset({"destination_id", "text", "topic"}), frozenset()),
    ADMIN_ALERT: (frozenset({"kind", "text"}), frozenset({"store_id"})),
    VPN_REVOKE: (frozenset({"vpn_account_id"}), frozenset()),
    VPN_RENEWAL_ROLLBACK: (frozenset({"before", "mode", "vpn_account_id"}), frozenset()),
    TICKET_UPDATED: (frozenset({"store_id", "ticket_id"}), frozenset({"message_id"})),
    RECEIPT_OCR: (frozenset({"file_id", "payment_id", "store_id"}), frozenset({"typed"})),
}


def validate_payload(topic: str, payload: dict) -> list[str]:
    """Problems with ``payload`` for ``topic`` (empty list = fine). Pure; never raises."""
    schema = PAYLOAD_SCHEMA.get(topic)
    if schema is None:
        return ["unknown_topic"]
    required, optional = schema
    keys = set(payload)
    problems = [f"missing:{k}" for k in sorted(required - keys)]
    if optional is not None:
        problems += [f"unexpected:{k}" for k in sorted(keys - required - optional)]
    return problems


async def emit(
    session: AsyncSession,
    topic: str,
    payload: dict,
    *,
    dedup_key: str | None = None,
    delay_seconds: float = 0,
) -> None:
    for problem in validate_payload(topic, payload):
        log.warning("outbox payload for %s: %s", topic, problem)
        inc("melorin_outbox_payload_invalid_total", topic=topic, problem=problem.split(":")[0])
    row = OutboxEvent(
        topic=topic,
        payload=_jsonable(payload),
        dedup_key=dedup_key,
        available_at=utcnow() + dt.timedelta(seconds=delay_seconds),
        correlation_id=correlation_id.get(),
    )
    if not dedup_key:
        session.add(row)
        return
    # The UNIQUE constraint on dedup_key is the real guard; a racing emitter must not abort the caller's transaction (it is
    # usually the same one that moved money). Insert inside a SAVEPOINT and treat a duplicate as "already emitted".
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        log.debug("outbox dedup hit for %s", dedup_key)


def _jsonable(v):
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_jsonable(x) for x in v]
    if isinstance(v, str | int | float | bool) or v is None:
        return v
    return str(v)


async def emit_admin_notice(
    session,
    kind: str,
    text: str,
    *,
    store_id=None,
    topic: str | None = None,
    dedup_key: str | None = None,
) -> None:
    """The one way to raise an ADMIN notice (2026-11-26; replaces the store-notice and alert-the-admins helpers).

    ``kind`` is looked up in ``domain.messaging_policy``: it picks the Event Center Topic (unless ``topic`` is given) and whether the
    notice ALSO reaches the admin's bot DM, which only the very important kinds do. The call site never chooses a channel.
    ``store_id`` scopes the group: a reseller store's notice goes to that store's own group, and a DM is only sent for the platform's
    own scope (no store, or the Main Store) unless the kind says otherwise; the worker's Event Center tap applies that rule.
    """
    route = messaging_policy.admin_route(kind)
    await emit(
        session,
        EVENT_CENTER,
        {"store_id": store_id, "topic": topic or route.topic, "text": text, "kind": kind},
        dedup_key=dedup_key,
    )


async def emit_admin_dm(
    session,
    kind: str,
    text: str,
    *,
    store_id=None,
    dedup_key: str | None = None,
) -> bool:
    """Queue the admin's bot DM for ``kind`` (outbox topic ``admin.alert``). Returns False, and queues nothing, for a kind that the
    policy does not make a DM kind: this is the single place that decision is taken, so no caller can widen the DM set."""
    if not messaging_policy.admin_dm(kind):
        return False
    await emit(session, ADMIN_ALERT, {"kind": kind, "text": text, "store_id": store_id}, dedup_key=dedup_key)
    return True


async def emit_user_notice(
    session,
    user_id,
    store_id,
    kind: str,
    title: str,
    body: str,
    *,
    payload_dedup_key: str | None = None,
    dedup_key: str | None = None,
    delay_seconds: float = 0,
    reply_markup: dict | None = None,
) -> None:
    """The one way to raise a customer/reseller notification (T04). Builds the ``notification.send`` payload.

    ``payload_dedup_key`` is the per-recipient key the worker stores on the Notification row (so a retry never re-sends);
    ``dedup_key`` is the outbox-level key that stops the event itself being queued twice. Callers use whichever they used before.
    """
    payload = {"user_id": user_id, "store_id": store_id, "kind": kind, "title": title, "body": body}
    if payload_dedup_key:
        payload["dedup_key"] = payload_dedup_key
    if reply_markup:
        payload["reply_markup"] = reply_markup
    await emit(session, NOTIFY, payload, dedup_key=dedup_key, delay_seconds=delay_seconds)
