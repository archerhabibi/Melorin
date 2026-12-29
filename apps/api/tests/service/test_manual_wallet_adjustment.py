"""Main Store manual wallet credit/debit uses the same immutable ledger path as reseller corrections."""

import pytest
from sqlalchemy import func, select

from _db import make_store, make_user, open_session
from melorin.core.errors import AppError
from melorin.kernel.models.stores import StoreMembership
from melorin.kernel.models.system import AuditEvent
from melorin.kernel.models.wallet import LedgerEntry, LedgerTransaction
from melorin.modules.wallet.manual_adjustment import adjust_customer_wallet
from melorin.modules.wallet.schemas import ManualWalletAdjustmentIn
from melorin.modules.wallet.service import get_wallet


async def _customer(s, store):
    user = await make_user(s)
    s.add(StoreMembership(store_id=store.id, user_id=user.id, role="customer", status="active"))
    await s.flush()
    return user


async def test_main_store_credit_and_debit_use_balanced_ledger():
    async with open_session() as s:
        store = await make_store(s, kind="main")
        user = await _customer(s, store)
        credit = await adjust_customer_wallet(
            s,
            store,
            user.id,
            amount=5_000,
            reason="دریافت وجه نقد",
            reference="R-1",
            idempotency_key="credit-0001",
            actor_id=user.id,
            actor_type="admin",
        )
        assert credit["created"] and credit["balance"] == 5_000
        debit = await adjust_customer_wallet(
            s,
            store,
            user.id,
            amount=-1_250,
            reason="اصلاح اشتباه",
            reference=None,
            idempotency_key="debit-0001",
            actor_id=user.id,
            actor_type="admin",
        )
        assert debit["created"] and debit["balance"] == 3_750
        assert await s.scalar(select(func.sum(LedgerEntry.amount))) == 0
        assert await s.scalar(select(func.count()).select_from(LedgerTransaction)) == 2
        audits = (await s.scalars(select(AuditEvent).where(AuditEvent.action == "main_store.customer_wallet_adjusted"))).all()
        assert len(audits) == 2
        assert {row.data["amount"] for row in audits} == {5_000, -1_250}


async def test_manual_debit_cannot_overdraw():
    async with open_session() as s:
        store = await make_store(s, kind="main")
        user = await _customer(s, store)
        with pytest.raises(AppError) as exc:
            await adjust_customer_wallet(
                s,
                store,
                user.id,
                amount=-1,
                reason="اصلاح",
                reference=None,
                idempotency_key="debit-0002",
                actor_id=user.id,
                actor_type="admin",
            )
        assert exc.value.code == "INSUFFICIENT_FUNDS"
        wallet = await get_wallet(s, user.id, store.id, currency=store.currency)
        assert wallet.balance == 0
        assert await s.scalar(select(func.count()).select_from(LedgerTransaction)) == 0


async def test_idempotent_replay_posts_once_and_key_reuse_is_rejected():
    async with open_session() as s:
        store = await make_store(s, kind="main")
        user = await _customer(s, store)
        args = dict(amount=800, reason="شارژ دستی", reference=None, idempotency_key="same-key-0001", actor_id=user.id, actor_type="admin")
        first = await adjust_customer_wallet(s, store, user.id, **args)
        replay = await adjust_customer_wallet(s, store, user.id, **args)
        assert first["transaction_id"] == replay["transaction_id"]
        assert replay["created"] is False and replay["balance"] == 800
        with pytest.raises(AppError) as exc:
            await adjust_customer_wallet(s, store, user.id, **{**args, "amount": 900})
        assert exc.value.code == "IDEMPOTENCY_KEY_REUSE"
        assert await s.scalar(select(func.count()).select_from(LedgerTransaction)) == 1


async def test_other_store_membership_cannot_be_used():
    async with open_session() as s:
        store = await make_store(s, kind="main")
        other = await make_store(s, kind="reseller")
        user = await _customer(s, other)
        with pytest.raises(AppError):
            await adjust_customer_wallet(
                s,
                store,
                user.id,
                amount=100,
                reason="شارژ",
                reference=None,
                idempotency_key="wrong-store-01",
                actor_id=user.id,
                actor_type="admin",
            )
        assert await s.scalar(select(func.count()).select_from(LedgerTransaction)) == 0


async def test_reseller_adjustment_keeps_reseller_cash_counter_account():
    async with open_session() as s:
        store = await make_store(s, kind="reseller")
        user = await _customer(s, store)
        result = await adjust_customer_wallet(
            s,
            store,
            user.id,
            amount=250,
            reason="نقدی",
            reference=None,
            idempotency_key="reseller-0001",
            actor_id=user.id,
            actor_type="reseller",
        )
        assert result["balance"] == 250
        counter = await s.scalar(
            select(LedgerEntry.account).where(LedgerEntry.transaction_id == result["transaction_id"], LedgerEntry.wallet_id.is_(None))
        )
        assert counter == f"store:{store.id}:reseller_cash"


@pytest.mark.parametrize(("amount", "reason", "code"), [(0, "شارژ دستی", "BAD_AMOUNT"), (100, "  x ", "BAD_REASON")])
async def test_core_refuses_a_change_without_an_amount_or_a_reason(amount, reason, code):
    async with open_session() as s:
        store = await make_store(s, kind="main")
        user = await _customer(s, store)
        with pytest.raises(AppError) as exc:
            await adjust_customer_wallet(
                s,
                store,
                user.id,
                amount=amount,
                reason=reason,
                reference="  ",
                idempotency_key="refused-0001",
                actor_id=user.id,
                actor_type="admin",
            )
        assert exc.value.code == code
        assert await s.scalar(select(func.count()).select_from(LedgerTransaction)) == 0


def test_the_request_trims_reason_and_reference_before_core_sees_them():
    body = ManualWalletAdjustmentIn(amount=5, reason="  cash received  ", reference="   ", idempotency_key="trim-0001")
    assert (body.reason, body.reference) == ("cash received", None)
    with pytest.raises(ValueError, match="دلیل"):
        ManualWalletAdjustmentIn(amount=5, reason="  a  ", idempotency_key="trim-0002")
