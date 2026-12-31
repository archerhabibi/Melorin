"""M7.1: payment service against real tables - intent idempotency, callbacks (success, duplicate, tampered),
review approval, failure and refund. A fake gateway adapter is plugged in through the registry."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from _db import make_store, make_user, open_session
from melorin.core import events
from melorin.core.errors import AppError
from melorin.modules.payments import service as payments
from melorin.modules.payments.adapters import registry
from melorin.modules.payments.adapters.base import (
    CallbackResult,
    IntentResult,
    RefundResult,
)
from melorin.kernel.models.payments import Payment, PaymentAttempt
from melorin.kernel.models.stores import StorePaymentConfiguration
from melorin.kernel.models.system import AuditEvent, FeatureFlag, FileObject, OutboxEvent
from melorin.modules.wallet import service as wallet
from melorin.kernel.models.wallet import LedgerTransaction


class FakeGateway:
    name = "fake_gw"
    requires_review = False

    def __init__(self):
        self.refunds = 0
        self.fail_refund = False
        self.refund_unsupported = False
        self.intents = 0

    async def create_payment_intent(self, payment, *, callback_url, settings):
        self.intents += 1
        return IntentResult(
            instructions={"type": "redirect", "url": callback_url},
            external_ref=f"AUTH-{payment.id.hex[:8]}",
        )

    async def verify_callback(self, params, payment, *, settings):
        ok = params.get("Status") == "OK" and params.get("Authority") == payment.external_ref
        return CallbackResult(str(payment.id), params.get("Authority"), ok, dict(params))

    async def query_payment_status(self, payment, *, settings):
        return payment.status

    async def refund(self, payment, *, settings):
        if self.refund_unsupported:
            raise NotImplementedError("no automatic refund")
        if self.fail_refund:
            raise RuntimeError("gateway down")
        self.refunds += 1
        return RefundResult(external_ref="RF-1", status="succeeded", raw={"ok": True})

    def normalize_status(self, raw):
        return raw


@pytest.fixture
def gateway(monkeypatch):
    gw = FakeGateway()
    monkeypatch.setitem(registry._ADAPTERS, gw.name, gw)
    return gw


async def _setup(s, *, enabled=True, public=None):
    store = await make_store(s)
    user = await make_user(s)
    s.add(
        StorePaymentConfiguration(
            store_id=store.id,
            provider="fake_gw",
            is_enabled=enabled,
            public_config=public or {},
        )
    )
    await s.flush()
    return store, user


async def _intent(s, store, user, *, amount=5_000, key="idem-1", provider="fake_gw"):
    return await payments.create_intent(
        s,
        user=user,
        store=store,
        amount=amount,
        provider=provider,
        idempotency_key=key,
        callback_base="https://shop.test",
    )


async def _balance(s, user, store):
    return (await wallet.get_wallet(s, user.id, store.id)).balance


async def test_create_intent_persists_pending_payment_with_external_ref_and_callback_url(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        p, instructions = await _intent(s, store, user)
        assert p.status == "pending" and p.amount == 5_000 and p.currency == "IRT"
        assert p.external_ref.startswith("AUTH-")
        assert instructions["url"] == f"https://shop.test/api/v1/payments/callbacks/fake_gw?pid={p.id}"
        attempts = (await s.scalars(select(PaymentAttempt).where(PaymentAttempt.payment_id == p.id))).all()
        assert [a.result for a in attempts] == ["ok"]


async def test_same_idempotency_key_returns_same_payment_without_a_second_gateway_call(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        first, _ = await _intent(s, store, user)
        second, _ = await _intent(s, store, user)
        assert first.id == second.id and gateway.intents == 1


async def test_reusing_an_idempotency_key_with_another_amount_is_a_409(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        await _intent(s, store, user, amount=5_000)
        with pytest.raises(AppError) as exc:
            await _intent(s, store, user, amount=6_000)
        assert exc.value.code == "IDEMPOTENCY_KEY_REUSE" and exc.value.status == 409


@pytest.mark.parametrize("amount", [0, -10])
async def test_non_positive_amounts_are_rejected(gateway, amount):
    async with open_session() as s:
        store, user = await _setup(s)
        with pytest.raises(AppError) as exc:
            await _intent(s, store, user, amount=amount)
        assert exc.value.code == "BAD_AMOUNT"


async def test_min_and_max_limits_from_store_configuration_are_enforced(gateway):
    async with open_session() as s:
        store, user = await _setup(s, public={"min_amount": 1_000, "max_amount": 10_000})
        with pytest.raises(AppError) as low:
            await _intent(s, store, user, amount=999, key="a")
        with pytest.raises(AppError) as high:
            await _intent(s, store, user, amount=10_001, key="b")
        assert low.value.code == high.value.code == "BAD_AMOUNT"
        p, _ = await _intent(s, store, user, amount=10_000, key="c")
        assert p.amount == 10_000


async def test_disabled_payment_method_and_kill_switch_block_new_intents(gateway):
    async with open_session() as s:
        store, user = await _setup(s, enabled=False)
        with pytest.raises(AppError) as exc:
            await _intent(s, store, user)
        assert exc.value.code == "PAYMENT_METHOD_DISABLED"
    async with open_session() as s:
        store, user = await _setup(s)
        s.add(FeatureFlag(key="payment", scope_type="global", scope_id=None, enabled=False))
        await s.flush()
        with pytest.raises(AppError) as exc:
            await _intent(s, store, user)
        assert exc.value.code == "FEATURE_DISABLED" and exc.value.status == 503


async def test_disabling_gateway_blocks_new_intents_but_keeps_existing_refunds_available(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        await payments.mark_succeeded(s, p.id)
        cfg = await s.scalar(select(StorePaymentConfiguration).where(StorePaymentConfiguration.store_id == store.id))
        cfg.is_enabled = False
        await s.commit()

        with pytest.raises(AppError) as new_intent:
            await _intent(s, store, user, key="new-after-disable")
        assert new_intent.value.code == "PAYMENT_METHOD_DISABLED"

        refunded = await payments.refund_payment(s, p.id, actor_id=user.id, reason="pre-release test")
        assert refunded.status == "refunded"
        assert gateway.refunds == 1
        assert await _balance(s, user, store) == 0


async def test_disabling_gateway_does_not_break_callback_for_an_existing_intent(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        cfg = await s.scalar(select(StorePaymentConfiguration).where(StorePaymentConfiguration.store_id == store.id))
        cfg.is_enabled = False
        await s.commit()

        done = await payments.handle_callback(
            s,
            "fake_gw",
            {"pid": str(p.id), "Status": "OK", "Authority": p.external_ref},
        )
        assert done.status == "succeeded"
        assert await _balance(s, user, store) == 5_000


async def test_only_wallet_topups_are_accepted_and_unknown_gateway_is_rejected(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        with pytest.raises(AppError) as exc:
            await payments.create_intent(
                s,
                user=user,
                store=store,
                amount=1,
                provider="fake_gw",
                idempotency_key="k",
                purpose="order",
            )
        assert exc.value.code == "WALLET_ONLY"
        with pytest.raises(AppError) as exc:
            await _intent(s, store, user, provider="nope", key="k2")
        assert exc.value.code == "GATEWAY_UNKNOWN"


async def test_gateway_failure_is_unknown_and_same_key_never_reissues_create(gateway, monkeypatch):
    calls = 0

    async def boom(*a, **k):
        nonlocal calls
        calls += 1
        raise RuntimeError("gateway 500")

    monkeypatch.setattr(gateway, "create_payment_intent", boom)
    async with open_session() as s:
        store, user = await _setup(s)
        with pytest.raises(AppError) as first:
            await _intent(s, store, user)
        assert first.value.code == "PAYMENT_INTENT_OUTCOME_UNKNOWN" and first.value.status == 503
        p = await s.scalar(select(Payment))
        assert p.meta["external_operation"] == "create_unknown" and p.meta["reconciliation_required"] is True
        assert (await s.scalar(select(PaymentAttempt.result).where(PaymentAttempt.payment_id == p.id))) == "unknown"
        with pytest.raises(AppError) as retry:
            await _intent(s, store, user)
        assert retry.value.code == "PAYMENT_INTENT_OUTCOME_UNKNOWN" and calls == 1


async def test_definitive_gateway_rejection_allows_same_key_retry(gateway, monkeypatch):
    calls = 0
    real = gateway.create_payment_intent

    async def refuse_once(payment, *, callback_url, settings):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise AppError("GATEWAY_ERROR", "refused", 502)
        return await real(payment, callback_url=callback_url, settings=settings)

    monkeypatch.setattr(gateway, "create_payment_intent", refuse_once)
    async with open_session() as s:
        store, user = await _setup(s)
        with pytest.raises(AppError) as first:
            await _intent(s, store, user)
        assert first.value.code == "GATEWAY_ERROR"
        p, instructions = await _intent(s, store, user)
        assert calls == 2 and p.meta["external_operation"] == "created" and instructions
        assert await s.scalar(select(func.count()).select_from(Payment)) == 1


async def test_local_adapter_without_side_effect_retries_a_stuck_creating_row(gateway):
    gateway.create_has_external_side_effect = False
    async with open_session() as s:
        store, user = await _setup(s)
        payment = Payment(
            user_id=user.id,
            store_id=store.id,
            purpose="wallet_topup",
            provider="fake_gw",
            amount=5_000,
            currency=store.currency,
            status="pending",
            idempotency_key="idem-1",
            meta={"external_operation": "create_unknown", "reconciliation_required": True},
        )
        s.add(payment)
        await s.commit()
        p, instructions = await _intent(s, store, user)
        assert p.meta["external_operation"] == "created" and instructions and gateway.intents == 1


async def test_legacy_complete_row_without_operation_marker_is_returned_as_is(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        payment = Payment(
            user_id=user.id,
            store_id=store.id,
            purpose="wallet_topup",
            provider="fake_gw",
            amount=5_000,
            currency=store.currency,
            status="pending",
            idempotency_key="idem-1",
            external_ref="AUTH-OLD",
            meta={"instructions": {"type": "redirect"}},
        )
        s.add(payment)
        await s.commit()
        p, instructions = await _intent(s, store, user)
        assert p.id == payment.id and instructions == {"type": "redirect"} and gateway.intents == 0


async def test_admin_can_bind_or_abandon_an_unknown_create(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        admin = await make_user(s, super_admin=True)
        rows = []
        for key in ("idem-bind", "idem-drop"):
            pay = Payment(
                user_id=user.id,
                store_id=store.id,
                purpose="wallet_topup",
                provider="fake_gw",
                amount=5_000,
                currency=store.currency,
                status="pending",
                idempotency_key=key,
                meta={"external_operation": "create_unknown", "reconciliation_required": True},
            )
            s.add(pay)
            rows.append(pay)
        await s.commit()
        bound = await payments.reconcile_unknown_create(s, rows[0].id, action="bind", actor_id=admin.id, external_ref="AUTH-REAL")
        assert bound.external_ref == "AUTH-REAL" and bound.meta["external_operation"] == "created" and bound.status == "pending"
        with pytest.raises(AppError) as again:
            await payments.reconcile_unknown_create(s, rows[0].id, action="abandon", actor_id=admin.id)
        assert again.value.code == "PAYMENT_NOT_RECONCILABLE"
        dropped = await payments.reconcile_unknown_create(s, rows[1].id, action="abandon", actor_id=admin.id, reason="not at provider")
        assert dropped.status == "failed"
        with pytest.raises(AppError) as missing:
            await payments.reconcile_unknown_create(s, rows[1].id, action="bind", actor_id=admin.id, external_ref="x")
        assert missing.value.code == "PAYMENT_NOT_RECONCILABLE"


async def test_legacy_create_failed_payment_is_promoted_to_unknown_without_reissuing(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        payment = Payment(
            user_id=user.id,
            store_id=store.id,
            purpose="wallet_topup",
            provider="fake_gw",
            amount=5_000,
            currency=store.currency,
            status="pending",
            idempotency_key="idem-legacy-failed",
            meta={"external_operation": "create_failed", "error": "legacy adapter failure"},
        )
        s.add(payment)
        await s.commit()

        with pytest.raises(AppError) as exc:
            await _intent(s, store, user, key="idem-legacy-failed")

        assert exc.value.code == "PAYMENT_INTENT_OUTCOME_UNKNOWN"
        await s.refresh(payment)
        assert payment.meta["external_operation"] == "create_unknown"
        assert payment.meta["reconciliation_required"] is True
        assert gateway.intents == 0


async def test_abandoned_create_lease_is_promoted_to_unknown_without_reissuing(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        payment = Payment(
            user_id=user.id,
            store_id=store.id,
            purpose="wallet_topup",
            provider="fake_gw",
            amount=5_000,
            currency=store.currency,
            status="pending",
            idempotency_key="idem-stale",
            meta={
                "external_operation": "creating",
                "create_started_at": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=3)).isoformat(),
            },
        )
        s.add(payment)
        await s.commit()
        with pytest.raises(AppError) as exc:
            await _intent(s, store, user, key="idem-stale")
        assert exc.value.code == "PAYMENT_INTENT_OUTCOME_UNKNOWN"
        await s.refresh(payment)
        assert payment.meta["external_operation"] == "create_unknown"
        assert payment.meta["reconciliation_required"] is True and gateway.intents == 0


async def test_unmatched_callback_cannot_resolve_an_unknown_create_or_credit_wallet(gateway, monkeypatch):
    async def provider_claims_success(params, payment, *, settings):
        return CallbackResult(str(payment.id), params.get("Authority"), True, dict(params))

    monkeypatch.setattr(gateway, "verify_callback", provider_claims_success)
    async with open_session() as s:
        store, user = await _setup(s)
        payment = Payment(
            user_id=user.id,
            store_id=store.id,
            purpose="wallet_topup",
            provider="fake_gw",
            amount=5_000,
            currency=store.currency,
            status="pending",
            idempotency_key="idem-unknown",
            meta={"external_operation": "create_unknown", "reconciliation_required": True},
        )
        s.add(payment)
        await s.commit()
        result = await payments.handle_callback(
            s, "fake_gw", {"pid": str(payment.id), "Status": "OK", "Authority": "AUTH-FROM-ANOTHER-PAYMENT"}
        )
        assert result.status == "pending"
        assert await _balance(s, user, store) == 0
        attempt = await s.scalar(select(PaymentAttempt).where(PaymentAttempt.payment_id == payment.id, PaymentAttempt.action == "callback"))
        assert attempt.result == "unmatched_unknown"
        assert attempt.data["provider_verification_succeeded"] is True


async def test_same_key_while_provider_call_is_in_flight_is_not_reported_as_a_ready_intent(gateway, monkeypatch):
    async with open_session() as s:
        store, user = await _setup(s)
        payment = Payment(
            user_id=user.id,
            store_id=store.id,
            purpose="wallet_topup",
            provider="fake_gw",
            amount=5_000,
            currency=store.currency,
            status="pending",
            idempotency_key="idem-1",
            meta={"external_operation": "creating", "create_started_at": dt.datetime.now(dt.timezone.utc).isoformat()},
        )
        s.add(payment)
        await s.commit()
        with pytest.raises(AppError) as exc:
            await _intent(s, store, user)
        assert exc.value.code == "PAYMENT_INTENT_IN_PROGRESS" and gateway.intents == 0


# ------------------------------------------------------------- callbacks


async def test_successful_callback_credits_the_wallet_exactly_once(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        params = {"pid": str(p.id), "Status": "OK", "Authority": p.external_ref}
        done = await payments.handle_callback(s, "fake_gw", params)
        assert done.status == "succeeded"
        assert await _balance(s, user, store) == 5_000
        tx = await wallet.find_tx(s, f"payment:{p.id}")
        assert tx.kind == "topup" and tx.payment_id == p.id


async def test_duplicate_callback_is_acknowledged_and_never_double_credits(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        params = {"pid": str(p.id), "Status": "OK", "Authority": p.external_ref}
        await payments.handle_callback(s, "fake_gw", params)
        again = await payments.handle_callback(s, "fake_gw", params)
        assert again.status == "succeeded"
        assert await _balance(s, user, store) == 5_000
        results = (
            await s.scalars(
                select(PaymentAttempt.result).where(
                    PaymentAttempt.payment_id == p.id,
                    PaymentAttempt.action == "callback",
                )
            )
        ).all()
        assert sorted(results) == ["duplicate", "ok"]
        assert (await s.scalar(select(func.count()).select_from(LedgerTransaction))) == 1


async def test_flood_of_duplicate_callbacks_stores_a_bounded_number_of_small_rows(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        params = {"pid": str(p.id), "Status": "OK", "Authority": p.external_ref}
        await payments.handle_callback(s, "fake_gw", params)
        junk = {**params, **{f"x{i}": "A" * 10_000 for i in range(60)}}
        for _ in range(30):
            await payments.handle_callback(s, "fake_gw", junk)
        rows = (
            await s.scalars(select(PaymentAttempt).where(PaymentAttempt.payment_id == p.id, PaymentAttempt.result == "duplicate"))
        ).all()
        assert len(rows) == payments.MAX_DUPLICATE_ATTEMPTS
        assert all(len(r.data) <= 20 and all(len(v) <= 200 for v in r.data.values()) for r in rows)
        assert await _balance(s, user, store) == 5_000


async def test_tampered_authority_fails_the_payment_and_credits_nothing(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        res = await payments.handle_callback(s, "fake_gw", {"pid": str(p.id), "Status": "OK", "Authority": "FORGED"})
        assert res.status == "failed"
        assert await _balance(s, user, store) == 0


async def test_user_cancelled_callback_fails_without_credit(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        res = await payments.handle_callback(
            s,
            "fake_gw",
            {"pid": str(p.id), "Status": "NOK", "Authority": p.external_ref},
        )
        assert res.status == "failed" and await _balance(s, user, store) == 0


async def test_late_success_callback_after_failure_is_rejected_for_system_actor(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        await payments.handle_callback(
            s,
            "fake_gw",
            {"pid": str(p.id), "Status": "NOK", "Authority": p.external_ref},
        )
        with pytest.raises(AppError) as exc:
            await payments.handle_callback(
                s,
                "fake_gw",
                {"pid": str(p.id), "Status": "OK", "Authority": p.external_ref},
            )
        assert exc.value.code == "INVALID_PAYMENT_STATE" and exc.value.status == 409
        assert await _balance(s, user, store) == 0


async def test_late_success_after_failure_is_flagged_for_admin_review_without_crediting(gateway):
    """R-01: money settled at the gateway for a payment that was already closed here must not stay silent."""
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        pid, ref = p.id, p.external_ref
        await payments.handle_callback(s, "fake_gw", {"pid": str(pid), "Status": "NOK", "Authority": ref})
        late = {"pid": str(pid), "Status": "OK", "Authority": ref}
        for _ in range(2):  # a repeated late callback neither credits nor raises a second notice
            with pytest.raises(AppError) as exc:
                await payments.handle_callback(s, "fake_gw", late)
            assert exc.value.code == "INVALID_PAYMENT_STATE" and exc.value.status == 409
        closed = await s.get(Payment, pid, populate_existing=True)
        assert closed.status == "failed" and await _balance(s, user, store) == 0
        assert closed.meta["reconciliation"]["needs_review"] is True
        assert closed.meta["reconciliation"]["reason"] == "paid_at_gateway_while_failed"
        audits = (
            await s.scalars(
                select(AuditEvent).where(AuditEvent.action == "payment.paid_at_gateway_not_credited", AuditEvent.entity_id == str(pid))
            )
        ).all()
        assert len(audits) == 1 and audits[0].data["external_ref"] == ref
        notices = [
            e
            for e in (await s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.EVENT_CENTER))).all()
            if e.payload.get("kind") == "payment_paid_not_credited"
        ]
        assert len(notices) == 1 and str(pid) in notices[0].payload["text"]
        # the documented resolution stays an explicit admin decision, taken once
        approved = await payments.mark_succeeded(s, pid, actor_id=user.id, actor_type="admin")
        assert approved.status == "succeeded" and await _balance(s, user, store) == 5_000


async def test_late_success_callback_for_a_refunded_payment_is_not_flagged(gateway):
    """A replayed OK callback after a refund is noise, not a 'paid but not credited' case."""
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        params = {"pid": str(p.id), "Status": "OK", "Authority": p.external_ref}
        await payments.handle_callback(s, "fake_gw", params)
        await payments.refund_payment(s, p.id, actor_id=user.id)
        with pytest.raises(AppError) as exc:
            await payments.handle_callback(s, "fake_gw", params)
        assert exc.value.code == "INVALID_PAYMENT_STATE"
        flagged = await s.scalar(
            select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "payment.paid_at_gateway_not_credited")
        )
        assert flagged == 0


async def test_gateway_error_during_callback_verification_keeps_the_payment_pending(gateway, monkeypatch):
    """R-04: a timeout or non-JSON answer from the gateway is not a 500 for the customer and decides nothing."""
    healthy = gateway.verify_callback

    async def broken(params, payment, *, settings):
        raise ValueError("gateway answered with an HTML error page")

    monkeypatch.setattr(gateway, "verify_callback", broken)
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        params = {"pid": str(p.id), "Status": "OK", "Authority": p.external_ref}
        res = await payments.handle_callback(s, "fake_gw", params)
        assert res.status == "pending" and await _balance(s, user, store) == 0
        attempt = await s.scalar(select(PaymentAttempt).where(PaymentAttempt.payment_id == p.id, PaymentAttempt.action == "callback"))
        assert attempt.result == "error" and attempt.data == {"error": "ValueError"}
        # the customer's retry (or the reconciliation sweep) still settles it, exactly once
        monkeypatch.setattr(gateway, "verify_callback", healthy)
        done = await payments.handle_callback(s, "fake_gw", params)
        assert done.status == "succeeded" and await _balance(s, user, store) == 5_000


@pytest.mark.parametrize("pid", [None, "not-a-uuid", "7f3c1b52-9d4e-4a6b-8c21-5e0f1a2b3c4d"])
async def test_callback_with_missing_malformed_or_unknown_payment_id_is_404(gateway, pid):
    async with open_session() as s:
        await _setup(s)
        with pytest.raises(AppError) as exc:
            await payments.handle_callback(s, "fake_gw", {"pid": pid, "Status": "OK"})
        assert exc.value.code == "PAYMENT_NOT_FOUND" and exc.value.status == 404


async def test_callback_cannot_be_replayed_against_another_provider(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        with pytest.raises(AppError) as exc:
            await payments.handle_callback(
                s,
                "zarinpal",
                {"pid": str(p.id), "Status": "OK", "Authority": p.external_ref},
            )
        assert exc.value.code == "PAYMENT_NOT_FOUND"


# -------------------------------------------------- review / failure / refund


async def test_admin_approval_credits_once_and_records_reviewer(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        admin = await make_user(s, super_admin=True)
        p, _ = await _intent(s, store, user)
        await payments.mark_succeeded(s, p.id, actor_id=admin.id, actor_type="admin")
        await payments.mark_succeeded(s, p.id, actor_id=admin.id, actor_type="admin")
        assert await _balance(s, user, store) == 5_000
        assert p.reviewed_by == admin.id and p.reviewed_at is not None


async def test_admin_may_approve_a_previously_failed_payment_but_system_may_not(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        admin = await make_user(s, super_admin=True)
        p, _ = await _intent(s, store, user)
        await payments.mark_failed(s, p.id, reason="receipt unreadable")
        with pytest.raises(AppError):
            await payments.mark_succeeded(s, p.id)
        await payments.mark_succeeded(s, p.id, actor_id=admin.id, actor_type="admin")
        assert await _balance(s, user, store) == 5_000


async def test_mark_failed_is_a_noop_on_succeeded_payments(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        await payments.mark_succeeded(s, p.id)
        res = await payments.mark_failed(s, p.id, reason="late")
        assert res.status == "succeeded" and await _balance(s, user, store) == 5_000


async def test_refund_reverses_the_wallet_credit_once_and_calls_gateway_once(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        admin = await make_user(s, super_admin=True)
        p, _ = await _intent(s, store, user)
        await payments.mark_succeeded(s, p.id)
        refunded = await payments.refund_payment(s, p.id, actor_id=admin.id, reason="customer request")
        again = await payments.refund_payment(s, p.id, actor_id=admin.id)
        assert refunded.status == again.status == "refunded"
        assert gateway.refunds == 1
        assert await _balance(s, user, store) == 0
        assert refunded.meta["refund_external_ref"] == "RF-1"


async def test_refund_of_a_non_succeeded_payment_is_a_409(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        admin = await make_user(s, super_admin=True)
        p, _ = await _intent(s, store, user)
        with pytest.raises(AppError) as exc:
            await payments.refund_payment(s, p.id, actor_id=admin.id)
        assert exc.value.code == "INVALID_PAYMENT_STATE"


async def test_gateway_refund_failure_keeps_money_in_the_wallet_and_marks_the_operation_failed(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        admin = await make_user(s, super_admin=True)
        p, _ = await _intent(s, store, user)
        await payments.mark_succeeded(s, p.id)
        gateway.fail_refund = True
        with pytest.raises(RuntimeError):
            await payments.refund_payment(s, p.id, actor_id=admin.id)
        await s.refresh(p)
        assert p.status == "succeeded" and p.meta["refund_operation"] == "failed"
        assert await _balance(s, user, store) == 5_000


async def test_provider_without_automatic_refund_is_a_clean_409_and_money_stays(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        admin = await make_user(s, super_admin=True)
        p, _ = await _intent(s, store, user)
        await payments.mark_succeeded(s, p.id)
        gateway.refund_unsupported = True
        with pytest.raises(AppError) as exc:
            await payments.refund_payment(s, p.id, actor_id=admin.id)
        assert exc.value.code == "REFUND_NOT_SUPPORTED" and exc.value.status == 409
        await s.refresh(p)
        assert p.status == "succeeded"
        assert await _balance(s, user, store) == 5_000


async def test_refund_of_unknown_payment_is_404(gateway):
    async with open_session() as s:
        await _setup(s)
        with pytest.raises(AppError) as exc:
            await payments.refund_payment(s, uuid.uuid4(), actor_id=uuid.uuid4())
        assert exc.value.status == 404


async def test_receipt_upload_moves_manual_payment_to_review_and_rejects_other_providers(
    gateway,
):
    async with open_session() as s:
        store, user = await _setup(s)
        p, _ = await _intent(s, store, user)
        with pytest.raises(AppError) as exc:  # fake_gw is not a manual provider
            await payments.attach_receipt(s, p, uuid.uuid4())
        assert exc.value.code == "INVALID_PAYMENT_STATE"
        p.provider = "manual_card"
        receipt = FileObject(
            owner_user_id=user.id,
            store_id=store.id,
            purpose="receipt",
            storage_key="r/1",
            content_type="image/png",
            size=1,
            sha256="0" * 64,
        )
        s.add(receipt)
        await s.flush()  # a real file row: PostgreSQL enforces the receipt_file_id foreign key
        await payments.attach_receipt(s, p, receipt.id)
        assert p.status == "awaiting_review"


async def test_can_review_allows_super_admin_and_the_owner_of_a_reseller_store_only(
    gateway,
):
    async with open_session() as s:
        owner, stranger = await make_user(s), await make_user(s)
        admin = await make_user(s, super_admin=True)
        reseller = await make_store(s, kind="reseller", owner=owner)
        main = await make_store(s)
        p_res = Payment(
            user_id=stranger.id,
            store_id=reseller.id,
            purpose="wallet_topup",
            provider="manual_card",
            amount=1,
            currency="IRT",
            status="pending",
        )
        p_main = Payment(
            user_id=stranger.id,
            store_id=main.id,
            purpose="wallet_topup",
            provider="manual_card",
            amount=1,
            currency="IRT",
            status="pending",
        )
        assert await payments.can_review(s, admin, p_main)
        assert await payments.can_review(s, owner, p_res)
        assert not await payments.can_review(s, stranger, p_res)
        assert not await payments.can_review(s, owner, p_main)


# ---- durable refund workflow (M-10): refund_operations, crash recovery, idempotency ----------------------------------


async def _succeeded_payment(s, gateway):
    store, user = await _setup(s)
    admin = await make_user(s, super_admin=True)
    p, _ = await _intent(s, store, user)
    await payments.mark_succeeded(s, p.id)
    return store, user, admin, p


async def _op(s, payment_id):
    from melorin.kernel.models.payments import RefundOperation

    return await s.scalar(select(RefundOperation).where(RefundOperation.payment_id == payment_id))


async def test_refund_records_a_succeeded_operation_with_the_gateway_reference(gateway):
    async with open_session() as s:
        _, _, admin, p = await _succeeded_payment(s, gateway)
        await payments.refund_payment(s, p.id, actor_id=admin.id, reason="r")
        op = await _op(s, p.id)
        assert (op.status, op.external_ref, op.attempts, op.requested_by) == (
            "succeeded",
            "RF-1",
            1,
            admin.id,
        )
        assert op.idempotency_key == f"payment:{p.id}:refund" and op.lease_owner is None


async def test_failed_gateway_refund_can_be_retried_and_never_refunds_twice(gateway):
    async with open_session() as s:
        store, user, admin, p = await _succeeded_payment(s, gateway)
        gateway.fail_refund = True
        with pytest.raises(RuntimeError):
            await payments.refund_payment(s, p.id, actor_id=admin.id)
        assert (await _op(s, p.id)).status == "failed"
        gateway.fail_refund = False
        await payments.refund_payment(s, p.id, actor_id=admin.id)
        await payments.refund_payment(s, p.id, actor_id=admin.id)
        op = await _op(s, p.id)
        assert op.status == "succeeded" and op.attempts == 2 and gateway.refunds == 1


async def test_unsupported_refund_goes_to_manual_review_and_blocks_further_attempts(
    gateway,
):
    async with open_session() as s:
        _, _, admin, p = await _succeeded_payment(s, gateway)
        gateway.refund_unsupported = True
        with pytest.raises(AppError) as first:
            await payments.refund_payment(s, p.id, actor_id=admin.id)
        assert first.value.code == "REFUND_NOT_SUPPORTED"
        assert (await _op(s, p.id)).status == "manual_review"
        with pytest.raises(AppError) as again:
            await payments.refund_payment(s, p.id, actor_id=admin.id)
        assert again.value.code == "REFUND_MANUAL_REVIEW"


async def test_refund_in_progress_with_live_lease_is_a_409(gateway):
    async with open_session() as s:
        _, _, admin, p = await _succeeded_payment(s, gateway)
        op, _, _ = await payments._claim_refund(s, p.id, actor_id=admin.id, reason=None)
        with pytest.raises(AppError) as exc:
            await payments.refund_payment(s, p.id, actor_id=admin.id)
        assert exc.value.code == "REFUND_IN_PROGRESS" and gateway.refunds == 0


async def test_crash_after_gateway_success_is_finished_by_recovery_without_a_second_gateway_call(
    gateway,
):
    import datetime as dt

    async with open_session() as s:
        store, user, admin, p = await _succeeded_payment(s, gateway)
        op, _, _ = await payments._claim_refund(s, p.id, actor_id=admin.id, reason="r")
        op.external_ref = "RF-CRASH"  # gateway answered, then the process died before the ledger step
        op.lease_expires_at = op.lease_expires_at - dt.timedelta(hours=1)
        await s.commit()
        assert await _balance(s, user, store) == 5_000
        assert await payments.recover_refunds(s) == {"finalized": 1, "manual_review": 0}
        await s.refresh(p)
        assert p.status == "refunded" and await _balance(s, user, store) == 0
        assert gateway.refunds == 0 and (await _op(s, p.id)).status == "succeeded"
        assert await payments.recover_refunds(s) == {"finalized": 0, "manual_review": 0}


async def test_unknown_gateway_outcome_after_lease_expiry_is_parked_not_resent(gateway):
    import datetime as dt

    async with open_session() as s:
        store, user, admin, p = await _succeeded_payment(s, gateway)
        op, _, _ = await payments._claim_refund(s, p.id, actor_id=admin.id, reason=None)
        op.lease_expires_at = op.lease_expires_at - dt.timedelta(hours=1)
        await s.commit()
        assert await payments.recover_refunds(s) == {"finalized": 0, "manual_review": 1}
        assert (await _op(s, p.id)).status == "manual_review"
        with pytest.raises(AppError) as exc:
            await payments.refund_payment(s, p.id, actor_id=admin.id)
        assert exc.value.code == "REFUND_MANUAL_REVIEW" and gateway.refunds == 0
        assert await _balance(s, user, store) == 5_000


async def test_finalize_is_idempotent_for_the_ledger(gateway):
    async with open_session() as s:
        store, user, admin, p = await _succeeded_payment(s, gateway)
        await payments.refund_payment(s, p.id, actor_id=admin.id)
        await payments.finalize_refund(s, p.id)
        count = await s.scalar(select(func.count()).select_from(LedgerTransaction).where(LedgerTransaction.payment_id == p.id))
        assert count == 2 and await _balance(s, user, store) == 0


async def test_purchase_intent_survives_topup_creation_and_approval_adds_resume_button(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        intent = {
            "kind": "purchase",
            "product_id": str(uuid.uuid4()),
            "bundle_id": str(uuid.uuid4()),
            "selected_destination_id": str(uuid.uuid4()),
            "account_name": "my-vpn-user",
            "coupon_code": "WELCOME",
        }
        p, _ = await payments.create_intent(
            s,
            user=user,
            store=store,
            amount=5_000,
            provider="fake_gw",
            idempotency_key="purchase-intent-topup-1",
            callback_base="https://shop.test",
            purchase_intent=intent,
        )
        pid = p.id
        assert (p.meta or {}).get("purchase_intent") == intent
        assert (p.meta or {}).get("purchase_intent_expires_at")
        await payments.mark_succeeded(s, pid, actor_id=user.id, actor_type="admin")
        row = await s.scalar(select(Payment).where(Payment.id == pid))
        assert row.status == "succeeded" and row.meta["purchase_intent"] == intent
        notice = await s.scalar(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))
        assert notice is not None
        assert notice.payload["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"resume:{pid}"


async def test_topup_idempotency_key_cannot_be_reused_for_another_purchase_intent(gateway):
    async with open_session() as s:
        store, user = await _setup(s)
        first = {
            "kind": "purchase",
            "product_id": str(uuid.uuid4()),
            "bundle_id": None,
            "selected_destination_id": None,
            "account_name": None,
            "coupon_code": None,
            "vpn_account_id": None,
            "renewal_mode": "replace",
        }
        await payments.create_intent(
            s,
            user=user,
            store=store,
            amount=5_000,
            provider="fake_gw",
            idempotency_key="purchase-intent-topup-2",
            callback_base="https://shop.test",
            purchase_intent=first,
        )
        with pytest.raises(AppError) as exc:
            await payments.create_intent(
                s,
                user=user,
                store=store,
                amount=5_000,
                provider="fake_gw",
                idempotency_key="purchase-intent-topup-2",
                callback_base="https://shop.test",
                purchase_intent={**first, "product_id": str(uuid.uuid4())},
            )
        assert exc.value.code == "IDEMPOTENCY_KEY_REUSE"
