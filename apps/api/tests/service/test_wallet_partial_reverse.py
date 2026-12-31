import pytest
from sqlalchemy import select

from _db import make_store, make_user, open_session
from melorin.core.errors import AppError
from melorin.kernel.models.wallet import LedgerEntry
from melorin.modules.wallet import service as wallet


async def _purchase(s, amount=5_000):
    store, user = await make_store(s), await make_user(s)
    customer = await wallet.get_wallet(s, user.id, store.id)
    await wallet.post(
        s,
        kind="topup",
        key="seed:topup",
        currency="IRT",
        store_id=store.id,
        postings=[
            wallet.Posting(-amount, account=wallet.acc_store_topup(store.id, "manual_card")),
            wallet.Posting(amount, wallet=customer),
        ],
    )
    purchase, _ = await wallet.post(
        s,
        kind="purchase",
        key="order:purchase",
        currency="IRT",
        store_id=store.id,
        postings=[
            wallet.Posting(-amount, wallet=customer, min_balance=0),
            wallet.Posting(amount, account=wallet.acc_revenue(store.id)),
        ],
    )
    return store, user, customer, purchase


@pytest.mark.asyncio
async def test_partial_refund_is_balanced_idempotent_and_leaves_retained_revenue():
    async with open_session() as s:
        _store, _user, customer, purchase = await _purchase(s)
        reversal, amount = await wallet.partial_reverse(
            s,
            purchase,
            key="account-return:1:customer",
            numerator=2,
            denominator=3,
            kind="account_return_refund",
            memo="partial account return",
        )
        replay, replay_amount = await wallet.partial_reverse(
            s,
            purchase,
            key="account-return:1:customer",
            numerator=2,
            denominator=3,
            kind="account_return_refund",
            memo="partial account return",
        )
        await s.commit()
        assert reversal.id == replay.id
        assert amount == replay_amount == 3333
        await s.refresh(customer)
        assert customer.balance == 3333
        entries = (await s.scalars(select(LedgerEntry).where(LedgerEntry.transaction_id == reversal.id))).all()
        assert sum(entry.amount for entry in entries) == 0
        audit = await wallet.ledger_audit(s)
        assert audit["ok"] is True


@pytest.mark.asyncio
async def test_partial_refund_rejects_changed_ratio_and_second_reversal_key():
    async with open_session() as s:
        _store, _user, _customer, purchase = await _purchase(s)
        await wallet.partial_reverse(
            s,
            purchase,
            key="account-return:1:customer",
            numerator=2,
            denominator=3,
            kind="account_return_refund",
            memo="partial account return",
        )
        with pytest.raises(AppError) as changed:
            await wallet.partial_reverse(
                s,
                purchase,
                key="account-return:1:customer",
                numerator=3,
                denominator=4,
                kind="account_return_refund",
                memo="partial account return",
            )
        assert changed.value.code == "IDEMPOTENCY_KEY_REUSE"
        with pytest.raises(AppError) as second:
            await wallet.partial_reverse(
                s,
                purchase,
                key="account-return:1:another",
                numerator=1,
                denominator=3,
                kind="account_return_refund",
                memo="partial account return",
            )
        assert second.value.code == "LEDGER_ALREADY_REVERSED"
        with pytest.raises(AppError) as full:
            await wallet.reverse(s, purchase, key="order:full-refund")
        assert full.value.code == "LEDGER_PARTIALLY_REVERSED"
