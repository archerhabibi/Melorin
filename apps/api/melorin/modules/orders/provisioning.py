"""Provisioning orchestration: DB state machine + outbox. External panel calls run in workers."""

import datetime as dt
import logging
import re
import secrets
import uuid

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import audit, events, flags, settings_store
from melorin.core.db import utcnow
from melorin.domain.order_state import OrderStatus, VpnSource, VpnStatus, set_vpn_status
from melorin.kernel.models.catalog import Product
from melorin.kernel.models.orders import Order
from melorin.kernel.models.stores import Store
from melorin.modules.panel_integrations.adapters.base import AccountSpec, ErrorKind, PanelError
from melorin.modules.panel_integrations.adapters.lifecycle import close_adapter
from melorin.modules.panelops import panel_admins
from melorin.modules.panel_integrations.adapters.registry import build_adapter, seed_adapter
from melorin.modules.catalog.allocation import placement_snapshot, resolve_allocation
from melorin.modules.vpn_accounts import notices, plans, renewal, sync
from melorin.kernel.models.vpn import Panel, ProvisioningAttempt, Destination, VpnAccount
from melorin.kernel.models.bundles import Bundle, BundleDestination
from melorin.domain.account_name import clean_custom_name

log = logging.getLogger("melorin.provisioning")


async def _clear_panel_operation_journal(session: AsyncSession, order: Order) -> None:
    """Clear the external-operation journal without losing a concurrent independent-session write.

    Upstream-bot writes this JSON via a short-lived session while this provisioning session deliberately holds a
    previously loaded Order instance. Refresh this one attribute before clearing it so SQLAlchemy observes the
    committed journal value and actually emits the NULL update in the account-completion transaction.
    """
    await session.refresh(order, attribute_names=["panel_operation_state"])
    order.panel_operation_state = None


async def _record_bundle_sale(session, order, destination_id):
    if not order.bundle_id or order.kind in ("renewal", "test"):
        return  # renewals reuse an account; test accounts never consume a group's sales quota
    bundle = await session.get(Bundle, order.bundle_id, with_for_update=True)
    if bundle:
        bundle.sold_count += 1
    member = await session.scalar(
        select(BundleDestination)
        .where(BundleDestination.bundle_id == order.bundle_id, BundleDestination.destination_id == destination_id)
        .with_for_update()
    )
    if member:
        member.sold_count += 1


def username(order: Order) -> str:
    return f"m_{order.number.lower()}_{secrets.token_hex(2)}"


def _upstream_bot_journal_username(order: Order) -> str | None:
    """Keep the provider username stable across retries of one journaled upstream-bot purchase."""
    journal = order.panel_operation_state
    if not isinstance(journal, dict) or journal.get("provider") != "upstream_bot":
        return None
    value = journal.get("username")
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    return value


async def _upstream_bot_purchase_uncertain(session: AsyncSession, order: Order, adapter) -> bool:
    """Unknown first-purchase outcomes with a durable provider journal must never auto-refund the customer."""
    if order.kind == "renewal" or getattr(adapter, "kind", None) != "upstream_bot":
        return False
    try:
        # The adapter writes the operation journal in its own short-lived session.
        await session.refresh(order, attribute_names=["panel_operation_state"])
    except SQLAlchemyError:
        # If we cannot determine whether a provider operation was armed, fail closed to manual reconciliation.
        log.warning("cannot refresh upstream-bot purchase journal order=%s; holding for review", order.id, exc_info=True)
        return True
    journal = order.panel_operation_state
    if not isinstance(journal, dict) or journal.get("provider") != "upstream_bot":
        return False
    state = journal.get("state")
    return isinstance(state, dict) and state.get("status") in {"pending", "active"}


async def enqueue(session: AsyncSession, order: Order, *, delay: float = 0) -> None:
    await events.emit(
        session,
        events.ORDER_PAID,
        {"order_id": order.id},
        dedup_key=f"provision:{order.id}:{order.provisioning_attempts}",
        delay_seconds=delay,
    )


# ---------------------------------------------------------------------------
# Provisioning policy: 1 initial attempt + 3 automatic retries (5s, 7s, 10s).
# On exhaustion -> immediate auto-refund.  Admin is ONLY notified, never
# asked to intervene manually.
# ---------------------------------------------------------------------------
_DEFAULT_MAX_ATTEMPTS = 4  # 1 initial + 3 retries
_DEFAULT_BACKOFF = [5, 7, 10]  # seconds before attempt 2, 3, 4


async def _fail(
    session: AsyncSession,
    order: Order,
    message: str,
    *,
    account: VpnAccount | None = None,
    hold_for_review: bool = False,
) -> str:
    """Handle a provisioning failure for *order*.

    - Retries remain  : mark PROCESSING, schedule a delayed re-enqueue.
    - Retries exhausted: auto-refund, or hold an uncertain paid bot renewal for review.

    Returns: 'retry_scheduled' | 'refunded' | 'refund_failed'
    """
    max_attempts = int(await settings_store.get(session, "provisioning.max_attempts") or _DEFAULT_MAX_ATTEMPTS)
    delays = await settings_store.get(session, "provisioning.backoff_seconds") or _DEFAULT_BACKOFF
    order.last_error = message

    # If a stub VpnAccount was created but the panel call failed before
    # returning a panel_ref, archive it so the next attempt starts fresh.
    if account is not None and account.status == VpnStatus.PROVISIONING and account.panel_ref is None:
        set_vpn_status(account, VpnStatus.ARCHIVED, source=VpnSource.PROVISIONING)
        # Mangle the username so UNIQUE does not block the next attempt.
        account.username = account.username[:55] + "_r" + str(order.provisioning_attempts)

    if order.provisioning_attempts < max_attempts:
        delay_idx = min(order.provisioning_attempts - 1, len(delays) - 1)
        delay = float(delays[delay_idx])
        order.status = OrderStatus.PROCESSING
        await session.commit()
        await enqueue(session, order, delay=delay)
        return "retry_scheduled"

    if hold_for_review:
        return await _needs_review(session, order, message)
    return await _give_up(session, order, message)


async def _give_up(session: AsyncSession, order: Order, message: str) -> str:
    """All retries exhausted: auto-refund immediately and notify admins via outbox.

    Admin is NOT expected to intervene; they receive an informational
    PROVISIONING_FAILED event. The customer money is returned automatically.
    """
    from melorin.modules.orders import service as order_service  # lazy: orders.service imports this module's neighbours

    # Capture plain values: after a rollback the ORM instance is expired and
    # touching it in async code would raise MissingGreenlet.
    order_id, store_id = order.id, order.store_id

    order.status = OrderStatus.PROVISIONING_FAILED
    order.needs_review = True  # kept for audit trail; no human action needed
    order.last_error = message

    # Notify admins via outbox (informational only, no action required).
    # Committed together with the status change, BEFORE the refund attempt,
    # so a refund failure can never swallow the alert.
    await events.emit(
        session,
        events.PROVISIONING_FAILED,
        {"order_id": order_id, "store_id": store_id, "error": message, "auto_refund": True},
        dedup_key=f"prov_fail:{order_id}",
        # Short delay: the worker reads the order's final state (refunded or
        # not) to build the Telegram message, so the refund below must be done.
        delay_seconds=10,
    )
    await session.commit()

    # Immediate system refund - no admin required
    try:
        await order_service.auto_refund(session, order_id, reason=message)
    except Exception as exc:  # noqa: BLE001
        # Refund failed (bad state, ledger error, ...). Drop the partial
        # refund work, then persist an audit record so it is visible.
        await session.rollback()
        audit.record(
            session,
            "provisioning.auto_refund_failed",
            actor_type="system",
            entity_type="order",
            entity_id=order_id,
            store_id=store_id,
            data={"reason": str(exc)},
        )
        await session.commit()
        return "refund_failed"

    return "refunded"


async def _needs_review(session: AsyncSession, order: Order, message: str) -> str:
    """A data defect no retry can fix (e.g. a renewal whose account has no destination): park the order for review, never guess."""
    order.status, order.last_error, order.needs_review = OrderStatus.PROVISIONING_FAILED, message, True
    await events.emit(
        session,
        events.PROVISIONING_FAILED,
        {"order_id": order.id, "store_id": order.store_id, "error": message, "auto_refund": False},
        dedup_key=f"prov_review:{order.id}",
    )
    await session.commit()
    return "needs_review"


async def provision_order(session: AsyncSession, order_id: uuid.UUID) -> str:
    """Called by worker. Claims order with row lock, calls panel outside DB transaction, reconciles result."""
    order = await session.get(Order, order_id, with_for_update=True, populate_existing=True)
    if not order:
        return "missing"
    if order.status not in (OrderStatus.PAID, OrderStatus.PROCESSING, OrderStatus.PROVISIONING):
        return "ignored"
    # A committed provisioning state is the single-writer lease. A second
    # worker must not call the remote panel for the same order concurrently.
    if order.status == OrderStatus.PROVISIONING:
        started = order.updated_at.replace(tzinfo=order.updated_at.tzinfo or dt.UTC) if order.updated_at else utcnow()
        if utcnow() - started < dt.timedelta(minutes=15):
            return "already_claimed"
        order.status = OrderStatus.PROCESSING
    if order.status == OrderStatus.PAID:
        order.status = OrderStatus.PROCESSING
    product = await session.get(Product, order.product_id)
    if not product:
        order.status, order.last_error, order.needs_review = OrderStatus.PROVISIONING_FAILED, "product missing", True
        await session.commit()
        return "failed"
    if not await flags.is_enabled(session, "provisioning", store_id=order.store_id):
        await session.commit()
        return "blocked"
    # Renewals keep their own panel. New accounts are placed by the single allocation core.
    account = await session.get(VpnAccount, order.vpn_account_id) if order.vpn_account_id else None
    group = None
    if order.kind == "renewal" or account is not None:
        # RENEWAL RULE: a renewal NEVER allocates. It stays on the account's own panel and destination, whatever their load.
        # An account that lost its destination/panel link cannot be renewed safely (a new allocation could extend a different
        # panel's user), so the order goes to review instead of guessing.
        if not (account and account.panel_id and account.destination_id):
            return await _needs_review(session, order, "اکانت این تمدید به پنل یا مقصد مشخصی متصل نیست؛ تمدید بدون تخصیص جدید ممکن نیست.")
        panel = await session.get(Panel, account.panel_id)
        destination = await session.get(Destination, account.destination_id)
    else:
        try:
            destination, panel, group = await resolve_allocation(session, order, product)
        except PanelError as e:
            # Allocation failure (no panel/destination available).
            # Retry like any transient failure; auto-refund when retries exhausted.
            order.provisioning_attempts += 1
            return await _fail(session, order, e.message)
    if panel is None or destination is None:
        # r15: an account pointing at a deleted panel/destination must stop for a human instead of crashing below.
        return await _needs_review(session, order, "پنل یا مقصد این اکانت پیدا نشد؛ بررسی دستی لازم است.")
    order.provisioning_attempts += 1
    attempt = ProvisioningAttempt(
        order_id=order.id,
        vpn_account_id=account.id if account else None,
        attempt_no=order.provisioning_attempts,
        action="extend" if account else "create",
        status="running",
    )
    session.add(attempt)
    order.status = OrderStatus.PROVISIONING
    await session.commit()

    # Only NEW accounts get the destination target merged in; a renewal talks to the panel with its plain config.
    adapter = build_adapter(panel, None if account else destination)
    try:
        return await _provision_with_adapter(session, order, product, account, group, panel, destination, attempt, adapter)
    finally:
        await close_adapter(adapter)


async def _provision_with_adapter(
    session: AsyncSession,
    order: Order,
    product: Product,
    account: VpnAccount | None,
    group,
    panel: Panel,
    destination: Destination,
    attempt: ProvisioningAttempt,
    adapter,
) -> str:
    """Use one adapter for the complete attempt, including any uncertain-outcome reconciliation."""
    if order.panel_operation_state is not None:
        journal = order.panel_operation_state
        if (
            not isinstance(journal, dict)
            or journal.get("provider") != "upstream_bot"
            or panel.kind != "upstream_bot"
            or getattr(adapter, "kind", None) != "upstream_bot"
        ):
            message = "an unresolved upstream-bot operation is bound to this order; provider allocation cannot change safely"
            attempt.status, attempt.error_kind, attempt.error, attempt.finished_at = (
                "failed",
                ErrorKind.UNKNOWN,
                message,
                utcnow(),
            )
            return await _needs_review(session, order, message)
    if account:
        seed_adapter(adapter, account)
    now = utcnow()
    queued = bool(account and order.kind == "renewal" and order.renewal_mode == plans.QUEUE)
    queued_template = int(((order.pricing_snapshot or {}).get("renewal_queue") or {}).get("template_id") or 0) if queued else 0
    if queued and queued_template <= 0:
        return await _needs_review(session, order, "تمدید پیش‌خرید بدون تمپلیت پنل ثبت شده است؛ بررسی دستی لازم است.")
    paid_bot_renewal = bool(account and order.kind == "renewal" and not queued and getattr(adapter, "kind", None) == "upstream_bot")
    try:
        if account and queued:
            # PG-09 prepaid renewal: the NEXT package is queued on the panel; the current one keeps running untouched.
            # Absolute value (a repeat changes nothing). The template was validated and stored when the order was created.
            pa = await plans.apply_queue(adapter, account, queued_template)
            expire = pa.expire_at
        elif account:
            # Renewal = the account becomes exactly what a new account of its package is (core rule: vpn.renewal):
            # package time from now, package volume, usage back to zero. The order id also identifies paid-provider retries.
            pa = await renewal.apply_to_panel(adapter, account, product, now=now, operation_id=str(order.id))
            expire = renewal.target(product, now=now).expires_at
        else:
            # Every account is created under the PasarGuard admin of ITS store (Main Store or the reseller), never the shared owner.
            owner = await panel_admins.owner_for(session, panel, order.store_id, adapter)
            expire = utcnow() + dt.timedelta(days=product.duration_days)
            traffic = product.traffic_gb * 1024**3 if product.traffic_gb else 0
            bundle = await session.get(Bundle, order.bundle_id) if order.bundle_id else None
            journal_username = _upstream_bot_journal_username(order) if panel.kind == "upstream_bot" else None
            if journal_username:
                generated_name = journal_username
            elif bundle and bundle.naming_mode == "custom" and order.requested_account_name:
                generated_name = f"{clean_custom_name(order.requested_account_name)}_{order.number}"
            elif bundle:
                prefix = re.sub(r"[^A-Za-z0-9]", "", panel.name)[:4] or "Pnl"
                store = await session.get(Store, order.store_id)
                generated_name = (
                    f"{prefix}_{product.traffic_gb}G{re.sub(r'[^A-Za-z0-9]', '', (store.name if store else 'S'))[:1]}{order.number}"
                )
            else:
                generated_name = username(order)
            account = VpnAccount(
                username=generated_name[:64],
                user_id=order.user_id,
                store_id=order.store_id,
                order_id=order.id,
                product_id=product.id,
                destination_id=destination.id,
                panel_id=panel.id,
                status=VpnStatus.PROVISIONING,
                is_test=order.kind == "test",
                sold_expires_at=expire,
                sold_traffic_bytes=traffic,
                placement=placement_snapshot(order=order, group=group, panel=panel, destination=destination, remote_ref=None),
            )
            session.add(account)
            await session.flush()
            pa = await adapter.create_account(
                AccountSpec(
                    account.username,
                    expire,
                    traffic,
                    product.max_devices,
                    order.number,
                    owner=owner,
                    operation_id=str(order.id),
                )
            )
    except PanelError as e:
        attempt.status, attempt.error_kind, attempt.error, attempt.finished_at = ("failed", e.kind, e.message, utcnow())
        if e.kind == ErrorKind.UNKNOWN:
            # A timeout does NOT mean the panel rejected the write. Read back
            # before giving up to avoid duplicating accounts on retry.
            if paid_bot_renewal and account:
                # A matching expiry can predate this order. Only provider evidence tied to this operation proves success.
                reconcile = getattr(adapter, "reconcile_renewal", None)
                try:
                    remote = await reconcile(account.username, str(order.id)) if callable(reconcile) else None
                except PanelError:
                    remote = None
                landed_ok = bool(remote)
            else:
                try:
                    remote = await adapter.get_account(account.username if account else username(order))
                except PanelError:
                    remote = None
                # For other renewal panels, a matching time and volume can settle a timed-out absolute update.
                landed_ok = bool(
                    plans.queued_landed(remote, queued_template) if queued else (remote and renewal.landed(remote, product, now=now))
                )
            if remote and (order.kind != "renewal" or landed_ok):
                # The panel actually succeeded despite the timeout - reconcile.
                if account is None:
                    account = VpnAccount(
                        username=remote.username,
                        user_id=order.user_id,
                        store_id=order.store_id,
                        order_id=order.id,
                        product_id=order.product_id,
                        destination_id=destination.id,
                        panel_id=panel.id,
                        placement=placement_snapshot(order=order, group=group, panel=panel, destination=destination, remote_ref=remote.ref),
                    )
                    session.add(account)
                account.panel_ref = remote.ref
                set_vpn_status(account, VpnStatus.ACTIVE, source=VpnSource.PROVISIONING)
                if queued:
                    plans.mark_queued(account, template_id=queued_template, product_id=product.id, order_id=order.id, now=now)
                elif order.kind == "renewal":
                    notices.reset_for_renewal(account)  # PG-06: a renewed account warns again before its NEXT expiry / quota end
                if not queued:  # R10: an act records what it applied; a queued package changes nothing of the running one yet
                    sync.record_sale(account, remote.expire_at, remote.traffic_limit_bytes)
                if account.delivery_snapshot is None:
                    account.delivery_snapshot = sync.delivery_snapshot(remote)
                attempt.vpn_account_id, attempt.status = account.id, "succeeded"
                order.vpn_account_id = account.id
                order.status, order.completed_at = OrderStatus.COMPLETED, utcnow()
                order.last_error, order.needs_review = None, False
                await _clear_panel_operation_journal(session, order)
                await _record_bundle_sale(session, order, destination.id)
                await events.emit(
                    session,
                    events.ORDER_COMPLETED,
                    {"order_id": order.id, "vpn_account_id": account.id, "store_id": order.store_id},
                    dedup_key=f"order_completed:{order.id}",
                )
                await events.emit(
                    session,
                    events.ORDER_DELIVERY,
                    {"order_id": order.id, "store_id": order.store_id},
                    dedup_key=f"order_delivery:{order.id}",
                )
                await session.commit()
                return "completed_after_reconcile"
        # Paid bot renewals and journaled first purchases can have an unknown external charge even when a later
        # attempt is transient. Exhausted retries go to review rather than refunding an operation that may still land.
        hold_for_review = paid_bot_renewal or (
            e.kind == ErrorKind.UNKNOWN and await _upstream_bot_purchase_uncertain(session, order, adapter)
        )
        return await _fail(session, order, e.message, account=account, hold_for_review=hold_for_review)
    except Exception as e:
        log.warning("provisioning failed unexpectedly order=%s", order.id, exc_info=True)
        attempt.status = "failed"
        attempt.error_kind, attempt.error, attempt.finished_at = ErrorKind.UNKNOWN, str(e), utcnow()
        hold_for_review = paid_bot_renewal or await _upstream_bot_purchase_uncertain(session, order, adapter)
        return await _fail(session, order, str(e), account=account, hold_for_review=hold_for_review)

    account.destination_id, account.panel_id, account.panel_ref = destination.id, panel.id, pa.ref
    if order.kind != "renewal" and account.placement is not None and account.placement.get("remote_ref") is None:
        account.placement = {**account.placement, "remote_ref": pa.ref}  # the snapshot is written once; only the panel's id is filled in
    set_vpn_status(account, VpnStatus.ACTIVE, source=VpnSource.PROVISIONING)
    if queued:
        plans.mark_queued(
            account, template_id=queued_template, product_id=product.id, order_id=order.id, now=now
        )  # PG-09: nothing restarts
    elif order.kind == "renewal":
        notices.reset_for_renewal(account)  # PG-06
    if not queued:  # R10: record what the act applied on the panel (absolute values); never a copy of the panel's usage
        sync.record_sale(account, pa.expire_at, pa.traffic_limit_bytes)
    if account.delivery_snapshot is None:
        account.delivery_snapshot = sync.delivery_snapshot(pa)  # written once: what the customer was handed
    attempt.vpn_account_id, attempt.status, attempt.finished_at = account.id, "succeeded", utcnow()
    order.vpn_account_id, order.status, order.completed_at = account.id, OrderStatus.COMPLETED, utcnow()
    order.last_error, order.needs_review = None, False
    await _clear_panel_operation_journal(session, order)
    await _record_bundle_sale(session, order, destination.id)
    audit.record(
        session,
        "provisioning.completed",
        actor_type="system",
        entity_type="vpn_account",
        entity_id=account.id,
        store_id=order.store_id,
        data={"order_id": str(order.id), "panel": panel.kind},
    )
    await events.emit(
        session,
        events.ORDER_COMPLETED,
        {"order_id": order.id, "vpn_account_id": account.id, "store_id": order.store_id},
        dedup_key=f"order_completed:{order.id}",
    )
    # One rich Telegram post (QR + subscription link + wallet balance) instead of a generic notice.
    await events.emit(
        session, events.ORDER_DELIVERY, {"order_id": order.id, "store_id": order.store_id}, dedup_key=f"order_delivery:{order.id}"
    )
    await session.commit()
    return "completed"
