"""PRE-007: read-only ledger reconciliation detects drift, unbalanced history and bad reversals, and is clean otherwise."""

from sqlalchemy import update

from _db import make_store, make_user, open_session
from melorin.kernel.models.wallet import LedgerEntry, LedgerTransaction, Wallet
from melorin.modules.wallet import service as wallet


async def _fund(s, amount=5_000):
    store, user = await make_store(s), await make_user(s)
    w = await wallet.get_wallet(s, user.id, store.id)
    tx, _ = await wallet.post(
        s,
        kind="topup",
        key=f"t:{w.id}",
        currency=w.currency,
        store_id=store.id,
        postings=[wallet.Posting(-amount, account=wallet.acc_store_topup(store.id, "manual_card")), wallet.Posting(amount, wallet=w)],
    )
    await s.commit()
    return store, user, w, tx


async def test_clean_ledger_reports_ok():
    async with open_session() as s:
        await _fund(s)
        out = await wallet.ledger_audit(s)
        assert out["ok"] is True and out["wallet_drift"] == [] and out["unbalanced_transactions"] == []


async def test_wallet_balance_drift_is_reported():
    async with open_session() as s:
        _, _, w, _ = await _fund(s, 5_000)
        await s.execute(update(Wallet).where(Wallet.id == w.id).values(balance=9_999))
        await s.commit()
        out = await wallet.ledger_audit(s)
        assert out["ok"] is False and out["wallet_drift"] == [(str(w.id), 9_999, 5_000)]


async def test_unbalanced_history_is_reported():
    async with open_session() as s:
        _, _, _, tx = await _fund(s)
        s.add(LedgerEntry(transaction_id=tx.id, account="rogue", wallet_id=None, amount=7))
        await s.commit()
        out = await wallet.ledger_audit(s)
        assert out["ok"] is False and out["unbalanced_transactions"] == [(str(tx.id), 7)]


async def test_ledger_audit_pages_past_the_first_hundred_unbalanced_transactions():
    async with open_session() as s:
        rows = [LedgerTransaction(kind="audit", idempotency_key=f"audit-page:{i}", currency="IRT") for i in range(101)]
        s.add_all(rows)
        await s.flush()
        s.add_all([LedgerEntry(transaction_id=row.id, account="rogue", wallet_id=None, amount=1) for row in rows])
        await s.commit()
        first = await wallet.ledger_audit(s, limit=100, offset=0)
        second = await wallet.ledger_audit(s, limit=100, offset=100)
        assert len(first["unbalanced_transactions"]) == 100
        assert len(second["unbalanced_transactions"]) == 1
        assert first["unbalanced_transactions"][0][0] != second["unbalanced_transactions"][0][0]


async def test_reversal_that_is_not_the_exact_negation_is_reported():
    async with open_session() as s:
        store, user, w, tx = await _fund(s, 5_000)
        rev = LedgerTransaction(kind="reversal", idempotency_key="rev-bad", currency=w.currency, reverses_id=tx.id, store_id=store.id)
        s.add(rev)
        await s.flush()
        acc = wallet.acc_store_topup(store.id, "manual_card")
        s.add_all(
            [
                LedgerEntry(transaction_id=rev.id, account=acc, wallet_id=None, amount=4_000),
                LedgerEntry(transaction_id=rev.id, account=wallet.acc_wallet(w), wallet_id=w.id, amount=-4_000),
            ]
        )
        await s.execute(update(Wallet).where(Wallet.id == w.id).values(balance=1_000))
        await s.commit()
        out = await wallet.ledger_audit(s)
        assert out["wallet_drift"] == [] and out["unbalanced_transactions"] == []
        assert out["reversal_mismatch"] == [str(rev.id)] and out["ok"] is False
