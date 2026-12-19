"""PRE-006: periodic reconciliation of gateway payments whose callback never arrived.

Inquiry is read-only; only the shared verify path may credit, once."""

import datetime as dt

import pytest
from sqlalchemy import select

from _db import make_store, make_user, open_session
from melorin.kernel.models.payments import Payment, PaymentAttempt
from melorin.kernel.models.stores import StorePaymentConfiguration
from melorin.modules.payments import service as payments
from melorin.modules.payments.adapters import registry
from melorin.modules.payments.adapters.base import CallbackResult, IntentResult
from melorin.modules.wallet import service as wallet


class InquiryGateway:
    name = "inq_gw"
    requires_review = False

    def __init__(self):
        self.status = "PAID"
        self.raise_exc: Exception | None = None
        self.inquiries = 0
        self.verifies = 0

    async def create_payment_intent(self, payment, *, callback_url, settings):
        return IntentResult(instructions={"type": "redirect", "url": callback_url}, external_ref=f"AUTH-{payment.id.hex[:8]}")

    async def verify_callback(self, params, payment, *, settings):
        self.verifies += 1
        ok = params.get("Status") == "OK" and params.get("Authority") == payment.external_ref
        return CallbackResult(str(payment.id), params.get("Authority"), ok, dict(params))

    async def query_payment_status(self, payment, *, settings):
        self.inquiries += 1
        if self.raise_exc:
            raise self.raise_exc
        return self.status

    def normalize_status(self, raw):
        return raw


@pytest.fixture
def gw(monkeypatch):
    g = InquiryGateway()
    monkeypatch.setitem(registry._ADAPTERS, g.name, g)
    return g


async def _pending(s, *, age=dt.timedelta(hours=1)):
    store = await make_store(s)
    user = await make_user(s)
    s.add(StorePaymentConfiguration(store_id=store.id, provider="inq_gw", is_enabled=True, public_config={}))
    await s.flush()
    p, _ = await payments.create_intent(
        s, user=user, store=store, amount=5_000, provider="inq_gw", idempotency_key="k1", callback_base="https://shop.test"
    )
    p.created_at = dt.datetime.now(dt.UTC) - age
    await s.commit()
    return store, user, p


async def _balance(s, user, store):
    return (await wallet.get_wallet(s, user.id, store.id)).balance


async def test_paid_inquiry_triggers_one_verify_and_one_credit(gw):
    async with open_session() as s:
        store, user, p = await _pending(s)
        pid = p.id
        out = await payments.reconcile_pending_gateway_payments(s)
        assert out["verified"] == 1 and gw.inquiries == 1 and gw.verifies == 1
        p = await s.get(Payment, pid, populate_existing=True)  # handle_callback detaches its working copy
        assert p.status == "succeeded" and await _balance(s, user, store) == 5_000
        # a second sweep finds nothing pending: no second credit, no second provider call
        assert (await payments.reconcile_pending_gateway_payments(s))["checked"] == 0
        assert await _balance(s, user, store) == 5_000 and gw.inquiries == 1


async def test_young_payments_are_left_for_the_customers_own_callback(gw):
    async with open_session() as s:
        _, _, p = await _pending(s, age=dt.timedelta(minutes=2))
        assert (await payments.reconcile_pending_gateway_payments(s))["checked"] == 0
        assert gw.inquiries == 0


async def test_in_bank_stays_pending_and_never_credits(gw):
    gw.status = "IN_BANK"
    async with open_session() as s:
        store, user, p = await _pending(s)
        out = await payments.reconcile_pending_gateway_payments(s)
        assert out["pending"] == 1 and gw.verifies == 0
        await s.refresh(p)
        assert p.status == "pending" and await _balance(s, user, store) == 0


async def test_failed_inquiry_status_marks_payment_failed(gw):
    gw.status = "FAILED"
    async with open_session() as s:
        store, user, p = await _pending(s)
        assert (await payments.reconcile_pending_gateway_payments(s))["failed"] == 1
        await s.refresh(p)
        assert p.status == "failed" and await _balance(s, user, store) == 0


async def test_reversed_or_unrecognised_status_is_flagged_not_credited(gw):
    gw.status = "REVERSED"
    async with open_session() as s:
        store, user, p = await _pending(s)
        assert (await payments.reconcile_pending_gateway_payments(s))["needs_review"] == 1
        await s.refresh(p)
        assert p.status == "pending" and p.meta["reconciliation"]["needs_review"] is True
        assert await _balance(s, user, store) == 0


async def test_provider_error_backs_off_and_stays_pending(gw):
    gw.raise_exc = RuntimeError("timeout")
    async with open_session() as s:
        _, _, p = await _pending(s)
        assert (await payments.reconcile_pending_gateway_payments(s))["errors"] == 1
        # immediately again: inside the backoff window, so the provider is not hammered
        assert (await payments.reconcile_pending_gateway_payments(s))["checked"] == 0 and gw.inquiries == 1
        await s.refresh(p)
        assert p.status == "pending" and p.meta["reconciliation"]["count"] == 1
        assert dt.datetime.fromisoformat(p.meta["reconciliation"]["next_at"]) > dt.datetime.now(dt.UTC)
        attempts = (
            await s.scalars(select(PaymentAttempt).where(PaymentAttempt.payment_id == p.id, PaymentAttempt.action == "inquiry"))
        ).all()
        assert [a.result for a in attempts] == ["error"]


async def test_stale_in_bank_is_escalated_for_review(gw):
    gw.status = "IN_BANK"
    async with open_session() as s:
        _, _, p = await _pending(s, age=payments.RECON_STALE_AFTER + dt.timedelta(hours=1))
        assert (await payments.reconcile_pending_gateway_payments(s))["needs_review"] == 1
        await s.refresh(p)
        assert p.meta["reconciliation"]["reason"] == "stale_in_bank"


async def test_due_newer_payment_is_not_starved_by_older_payment_in_backoff(gw):
    async with open_session() as s:
        _, _, older = await _pending(s, age=dt.timedelta(hours=3))
        _, _, newer = await _pending(s, age=dt.timedelta(hours=1))
        newer_id = newer.id
        older.meta = {
            **(older.meta or {}),
            "reconciliation": {
                "last_at": (dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)).isoformat(),
                "count": 4,
            },
        }
        await s.commit()
        out = await payments.reconcile_pending_gateway_payments(s, limit=1)
        assert out["verified"] == 1 and gw.inquiries == 1
        await s.refresh(older)
        newer = await s.get(Payment, newer_id, populate_existing=True)
        assert older.status == "pending"
        assert newer is not None and newer.status == "succeeded"


async def test_reconciliation_backlog_counts_needs_review_and_stale_pending(gw):
    async with open_session() as s:
        _, _, p = await _pending(s, age=payments.RECON_STALE_AFTER + dt.timedelta(hours=1))
        p.meta = {**(p.meta or {}), "reconciliation": {"needs_review": True, "reason": "unknown"}}
        await s.commit()
        backlog = await payments.reconciliation_backlog(s)
        assert backlog == {"needs_review": 1, "stale_pending": 1}


async def test_unbound_create_unknown_payments_are_never_inquired(gw):
    async with open_session() as s:
        _, _, p = await _pending(s)
        p.meta = {**(p.meta or {}), "external_operation": "create_unknown"}
        await s.commit()
        assert (await payments.reconcile_pending_gateway_payments(s))["checked"] == 0 and gw.inquiries == 0
