"""Double-entry, append-only, idempotent ledger. Wallet.balance is a locked projection."""

import uuid
from collections.abc import Sequence
from decimal import Decimal, ROUND_HALF_UP
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import events
from melorin.core.errors import AppError
from melorin.domain.ledger import LedgerError, Line, apply_to_balance, validate_balanced
from melorin.kernel.models.identity import User
from melorin.kernel.models.person import Person
from melorin.kernel.models.wallet import LedgerEntry, LedgerTransaction, Wallet


def acc_wallet(w: Wallet) -> str:
    return f"wallet:{w.id}"


def acc_revenue(store_id) -> str:
    return f"store:{store_id}:revenue"


def acc_referral_expense(store_id) -> str:
    return f"store:{store_id}:referral_expense"


def acc_loyalty_expense(store_id) -> str:
    """What a store's loyalty club pays out: wallet credit given for points comes from here."""
    return f"store:{store_id}:loyalty_expense"


@dataclass
class Posting:
    amount: int
    wallet: Wallet | None = None
    account: str | None = None
    min_balance: int | None = 0  # for wallet debits; None = unchecked (reversal/admin)


def _posting_account(p: Posting) -> str:
    """Ledger account of one posting: its wallet's account, else the explicit one (a posting needs one of the two)."""
    if p.wallet:
        return acc_wallet(p.wallet)
    if p.account is None:
        raise ValueError("a ledger posting needs a wallet or an account")
    return p.account


async def get_wallet(
    session: AsyncSession, user_id: uuid.UUID, store_id: uuid.UUID, *, currency: str = "IRT", kind: str = "customer", route: bool = True
) -> Wallet:
    """The wallet an account spends from. After a person consolidation (docs/25) every account of that person is routed to the
    central account's wallet; ``route=False`` returns the account's own row (used by the consolidation itself)."""
    q = select(Wallet).where(Wallet.user_id == user_id, Wallet.store_id == store_id, Wallet.kind == kind, Wallet.currency == currency)
    w = await session.scalar(q)
    if route and kind == "customer":
        routed = await _central_wallet(session, user_id, store_id, currency, w)
        if routed is not None:
            return routed
    if w:
        return w
    try:
        async with session.begin_nested():
            w = Wallet(user_id=user_id, store_id=store_id, currency=currency, kind=kind, balance=0)
            session.add(w)
    except IntegrityError:  # concurrent creation
        w = await session.scalar(q)
    return w


async def _central_wallet(
    session: AsyncSession, user_id: uuid.UUID, store_id: uuid.UUID, currency: str, own: Wallet | None
) -> Wallet | None:
    """The central wallet to use instead of ``own``, or None. Funds that are still in an account's own active wallet stay usable
    there until a consolidation moves them (money is never hidden by a routing rule)."""
    hops = 0
    while own is not None and own.status == "consolidated" and own.consolidated_into_id and hops < 4:
        own = await session.get(Wallet, own.consolidated_into_id)
        hops += 1
        if own is not None and own.status != "consolidated":
            return own
    user = await session.get(User, user_id)
    person = await session.get(Person, user.person_id) if user is not None and user.person_id else None
    if person is None or person.central_user_id is None or person.central_user_id == user_id:
        return None
    if own is not None and own.balance != 0:
        return None
    return await get_wallet(session, person.central_user_id, store_id, currency=currency, route=False)


def acc_store_topup(store_id, provider: str) -> str:
    """Clearing account of a store's own payment destination (money landed at that seller)."""
    return f"store:{store_id}:topup:{provider}"


def acc_reseller_cash(store_id) -> str:
    """Cash a reseller collected directly from its customers (manual top-ups by the reseller)."""
    return f"store:{store_id}:reseller_cash"


def acc_manual_adjustment(store_id) -> str:
    """Platform-controlled balancing account for Main Store manual wallet corrections."""
    return f"store:{store_id}:manual_wallet_adjustment"


async def find_tx(session: AsyncSession, key: str) -> LedgerTransaction | None:
    return await session.scalar(select(LedgerTransaction).where(LedgerTransaction.idempotency_key == key))


async def lock_wallets(session: AsyncSession, wallets: list[Wallet]) -> None:
    # INVARIANT (audit V-29): this Python order (str of a canonical UUID) must equal the DB ``ORDER BY id`` used below, so every
    # transaction takes row locks in the same order and cannot deadlock. Do not change one without the other.
    ids = sorted({w.id for w in wallets}, key=str)
    if ids:
        await session.execute(
            select(Wallet).where(Wallet.id.in_(ids)).order_by(Wallet.id).with_for_update().execution_options(populate_existing=True)
        )


async def post(
    session: AsyncSession,
    *,
    kind: str,
    key: str,
    currency: str,
    postings: list[Posting],
    store_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    payment_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    memo: str | None = None,
    reverses_id: uuid.UUID | None = None,
) -> tuple[LedgerTransaction, bool]:
    """Returns (transaction, created). Same key => same transaction, no double posting."""
    existing = await find_tx(session, key)
    if existing:
        return existing, False
    wallets = [p.wallet for p in postings if p.wallet is not None]
    if any(w.currency != currency for w in wallets):
        raise AppError("CURRENCY_MISMATCH", "واحد پول ناهمخوان است.", 400)
    await lock_wallets(session, wallets)
    lines = [Line(_posting_account(p), p.amount, p.wallet.id if p.wallet else None, p.min_balance) for p in postings]
    try:
        validate_balanced(lines)
    except LedgerError as e:
        raise AppError(e.code, e.message, 500) from e
    tx = LedgerTransaction(
        kind=kind,
        idempotency_key=key,
        store_id=store_id,
        order_id=order_id,
        payment_id=payment_id,
        actor_id=actor_id,
        currency=currency,
        memo=memo,
        reverses_id=reverses_id,
    )
    try:
        async with session.begin_nested():
            session.add(tx)
            await session.flush()
    except IntegrityError:
        existing = await find_tx(session, key)
        if existing:
            return existing, False
        raise
    for p, line in zip(postings, lines, strict=True):
        after = None
        if p.wallet is not None:
            try:
                after = apply_to_balance(p.wallet.balance, line)
            except LedgerError as e:
                raise AppError(e.code, e.message, 402) from e
            p.wallet.balance = after
            await events.emit(
                session,
                events.WALLET_CHANGED,
                {
                    "wallet_id": p.wallet.id,
                    "user_id": p.wallet.user_id,
                    "store_id": p.wallet.store_id,
                    "amount": p.amount,
                    "balance": after,
                    "kind": kind,
                },
            )
        session.add(
            LedgerEntry(transaction_id=tx.id, account=line.account, wallet_id=line.wallet_key, amount=line.amount, balance_after=after)
        )
    return tx, True


async def find_reversal(session: AsyncSession, tx: LedgerTransaction) -> LedgerTransaction | None:
    """The compensating transaction of ``tx`` when it has already been reversed."""
    return await session.scalar(select(LedgerTransaction).where(LedgerTransaction.reverses_id == tx.id))


class _WalletRouteChanged(Exception):
    pass


async def _lock_reversal_wallets(session: AsyncSession, entries: Sequence[LedgerEntry]) -> dict[uuid.UUID, Wallet]:
    """Lock current destinations, retrying if a consolidation changes a route while we wait."""
    source_ids = {entry.wallet_id for entry in entries if entry.wallet_id is not None}
    for _ in range(3):
        try:
            async with session.begin_nested():
                routed: dict[uuid.UUID, Wallet] = {}
                for source_id in sorted(source_ids, key=str):
                    source = await session.get(Wallet, source_id, populate_existing=True)
                    if source is None:
                        raise AppError("WALLET_ROUTE_INVALID", "مسیر کیف پول معتبر نیست.", 409)
                    current = source
                    seen: set[uuid.UUID] = set()
                    person_id: uuid.UUID | None = None
                    while current.status == "consolidated":
                        if current.id in seen or current.consolidated_into_id is None:
                            raise AppError("WALLET_ROUTE_INVALID", "مسیر کیف پول معتبر نیست.", 409)
                        seen.add(current.id)
                        if person_id is None:
                            owner = await session.get(User, source.user_id, populate_existing=True)
                            if owner is None or owner.person_id is None:
                                raise AppError("WALLET_ROUTE_INVALID", "مسیر کیف پول معتبر نیست.", 409)
                            person_id = owner.person_id
                        target = await session.get(Wallet, current.consolidated_into_id, populate_existing=True)
                        if target is None or (target.store_id, target.currency, target.kind) != (
                            source.store_id,
                            source.currency,
                            source.kind,
                        ):
                            raise AppError("WALLET_ROUTE_INVALID", "مسیر کیف پول معتبر نیست.", 409)
                        target_owner = await session.get(User, target.user_id, populate_existing=True)
                        if target_owner is None or target_owner.person_id != person_id:
                            raise AppError("WALLET_ROUTE_INVALID", "مسیر کیف پول معتبر نیست.", 409)
                        current = target
                    if current.status != "active":
                        raise AppError("WALLET_ROUTE_INVALID", "مسیر کیف پول معتبر نیست.", 409)
                    routed[source_id] = current
                await lock_wallets(session, list(routed.values()))
                if any(target.status != "active" for target in routed.values()):
                    raise _WalletRouteChanged
                return routed
        except _WalletRouteChanged:
            continue
    raise AppError("WALLET_ROUTE_CHANGED", "مسیر کیف پول تغییر کرده است؛ دوباره تلاش کنید.", 409)


async def partial_reverse(
    session: AsyncSession,
    tx: LedgerTransaction,
    *,
    key: str,
    numerator: int,
    denominator: int,
    kind: str,
    actor_id=None,
    memo=None,
) -> tuple[LedgerTransaction, int]:
    """Reverse an exact fraction of a balanced transaction, once, preserving its original account routing.

    ``numerator / denominator`` is the refund ratio (for example, customer refund / original paid amount). Integer rounding
    is half-up and a one-unit remainder is allocated deterministically so the new transaction still balances exactly.
    The DB's unique ``reverses_id`` constraint prevents a full or second partial reversal of the same source transaction.
    Returns (reversal, amount reversed from the positive side of the source transaction).
    """
    if denominator <= 0 or numerator <= 0 or numerator > denominator:
        raise AppError("BAD_REVERSAL_RATIO", "نسبت استرداد نامعتبر است.", 400)
    entries = (await session.scalars(select(LedgerEntry).where(LedgerEntry.transaction_id == tx.id))).all()
    if not entries:
        raise AppError("EMPTY_LEDGER_TRANSACTION", "تراکنش مالی برای استرداد یافت نشد.", 409)

    scaled: list[int] = []
    for entry in entries:
        value = (Decimal(abs(entry.amount)) * Decimal(numerator) / Decimal(denominator)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        amount = min(abs(entry.amount), max(0, int(value)))
        scaled.append(amount if entry.amount > 0 else -amount)

    # The source sums to zero, but per-line rounding can leave a one-unit remainder. Fix it on the largest line
    # of the side that can absorb it without changing sign or exceeding the source amount.
    remainder = sum(scaled)
    if remainder:
        sign = 1 if remainder > 0 else -1
        candidates = [i for i, amount in enumerate(scaled) if amount * sign > 0]
        if not candidates:
            raise AppError("PARTIAL_REVERSAL_UNBALANCED", "تراکنش جزئی قابل تراز نیست.", 409)
        index = max(candidates, key=lambda i: abs(scaled[i]))
        scaled[index] -= remainder
    if sum(scaled) != 0 or any(
        amount and (amount * entry.amount <= 0 or abs(amount) > abs(entry.amount)) for entry, amount in zip(entries, scaled, strict=True)
    ):
        raise AppError("PARTIAL_REVERSAL_UNBALANCED", "تراکنش جزئی قابل تراز نیست.", 409)

    reversed_amount = sum(amount for amount in scaled if amount > 0)
    final_memo = f"{memo or ''} [ratio={numerator}/{denominator}]"

    existing = await find_tx(session, key)
    if existing:
        if existing.reverses_id != tx.id or existing.kind != kind or existing.memo != final_memo:
            raise AppError("IDEMPOTENCY_KEY_REUSE", "درخواست استرداد با همان کلید تغییر کرده است.", 409)
        actual_amount = await session.scalar(
            select(func.coalesce(func.sum(-LedgerEntry.amount), 0)).where(LedgerEntry.transaction_id == existing.id, LedgerEntry.amount < 0)
        )
        return existing, int(actual_amount or 0)
    already = await find_reversal(session, tx)
    if already:
        raise AppError("LEDGER_ALREADY_REVERSED", "این تراکنش قبلاً مسترد شده است.", 409)

    routed = await _lock_reversal_wallets(session, entries)
    postings = [
        Posting(
            -amount,
            wallet=routed[entry.wallet_id] if entry.wallet_id is not None else None,
            account=None if entry.wallet_id is not None else entry.account,
            min_balance=None,
        )
        for entry, amount in zip(entries, scaled, strict=True)
        if amount
    ]
    try:
        reversal, _ = await post(
            session,
            kind=kind,
            key=key,
            currency=tx.currency,
            postings=postings,
            store_id=tx.store_id,
            order_id=tx.order_id,
            payment_id=tx.payment_id,
            actor_id=actor_id,
            memo=final_memo,
            reverses_id=tx.id,
        )
    except IntegrityError as exc:
        done = await find_reversal(session, tx)
        if done is None or done.idempotency_key != key:
            raise AppError("LEDGER_ALREADY_REVERSED", "این تراکنش هم‌زمان توسط درخواست دیگری مسترد شده است.", 409) from exc
        return done, reversed_amount
    return reversal, reversed_amount


async def reverse(
    session: AsyncSession, tx: LedgerTransaction, *, key: str, kind: str = "reversal", actor_id=None, memo=None
) -> LedgerTransaction:
    """Compensating transaction: negate each amount, routing consolidated wallets to their active destination.

    A transaction is reversed at most once (DB-003): a second call under another key returns the first reversal instead of
    debiting the books twice, and ``uq_ledger_transactions_reverses_id`` keeps that true when two callers race.
    """
    existing = await find_tx(session, key)
    if existing:
        return existing
    existing_reversal = await find_reversal(session, tx)
    if existing_reversal:
        if existing_reversal.kind in {"account_return_refund", "account_return_reseller_cost"}:
            raise AppError("LEDGER_PARTIALLY_REVERSED", "این تراکنش قبلاً به‌صورت جزئی مسترد شده است.", 409)
        return existing_reversal
    entries = (await session.scalars(select(LedgerEntry).where(LedgerEntry.transaction_id == tx.id))).all()
    routed = await _lock_reversal_wallets(session, entries)
    postings = []
    for e in entries:
        w = routed[e.wallet_id] if e.wallet_id is not None else None
        postings.append(Posting(-e.amount, wallet=w, account=None if w else e.account, min_balance=None))
    try:
        new, _ = await post(
            session,
            kind=kind,
            key=key,
            currency=tx.currency,
            postings=postings,
            store_id=tx.store_id,
            order_id=tx.order_id,
            payment_id=tx.payment_id,
            actor_id=actor_id,
            memo=memo,
            reverses_id=tx.id,
        )
    except IntegrityError:  # a concurrent reversal of the same transaction (another key) won the unique index
        done = await find_reversal(session, tx)
        if done is None:
            raise
        return done
    return new


async def ledger_audit(session: AsyncSession, *, limit: int = 100, offset: int = 0) -> dict:
    """Read-only reconciliation of the ledger (PRE-007). Never writes; safe to run any time.

    * ``unbalanced_transactions``: transactions whose entries do not sum to zero.
    * ``wallet_drift``: wallets whose projected ``balance`` differs from the sum of their ledger entries.
    * ``reversal_mismatch``: reversals whose per-wallet totals are not the exact negation of the reversed transaction.

    Each list returns one stable page of ``limit`` rows; pass ``offset`` to inspect subsequent pages. The DB trigger makes
    the first list empty by construction on PostgreSQL; it stays here to catch history written before the guard or by raw SQL.
    """
    if limit < 1 or offset < 0:
        raise ValueError("ledger audit limit must be positive and offset non-negative")
    unbalanced = (
        await session.execute(
            select(LedgerEntry.transaction_id, func.sum(LedgerEntry.amount))
            .group_by(LedgerEntry.transaction_id)
            .having(func.sum(LedgerEntry.amount) != 0)
            .order_by(LedgerEntry.transaction_id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    sums = (
        select(LedgerEntry.wallet_id.label("wallet_id"), func.sum(LedgerEntry.amount).label("total"))
        .where(LedgerEntry.wallet_id.is_not(None))
        .group_by(LedgerEntry.wallet_id)
        .subquery()
    )
    drift = (
        await session.execute(
            select(Wallet.id, Wallet.balance, func.coalesce(sums.c.total, 0))
            .outerjoin(sums, sums.c.wallet_id == Wallet.id)
            .where(Wallet.balance != func.coalesce(sums.c.total, 0))
            .order_by(Wallet.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    mismatch: list[uuid.UUID] = []
    reversals = (
        await session.execute(
            select(LedgerTransaction.id, LedgerTransaction.reverses_id)
            .where(LedgerTransaction.reverses_id.is_not(None))
            .order_by(LedgerTransaction.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    for rev_id, orig_id in reversals:

        async def per_wallet(tx_id):
            rows = await session.execute(
                select(LedgerEntry.account, LedgerEntry.wallet_id, func.sum(LedgerEntry.amount))
                .where(LedgerEntry.transaction_id == tx_id)
                .group_by(LedgerEntry.account, LedgerEntry.wallet_id)
            )
            return {(a, w): s for a, w, s in rows.all()}

        reversal_tx = await session.get(LedgerTransaction, rev_id)
        orig, rev = await per_wallet(orig_id), await per_wallet(rev_id)
        if reversal_tx and reversal_tx.kind in {"account_return_refund", "account_return_reseller_cost"}:
            valid = sum(rev.values()) == 0 and all(
                key in orig and amount * orig[key] < 0 and abs(amount) <= abs(orig[key]) for key, amount in rev.items()
            )
            if not valid:
                mismatch.append(rev_id)
        elif rev != {k: -v for k, v in orig.items()}:
            mismatch.append(rev_id)
    out = {
        "unbalanced_transactions": [(str(tx), int(total)) for tx, total in unbalanced],
        "wallet_drift": [(str(wid), int(bal), int(total)) for wid, bal, total in drift],
        "reversal_mismatch": [str(i) for i in mismatch],
    }
    out["ok"] = not (out["unbalanced_transactions"] or out["wallet_drift"] or out["reversal_mismatch"])
    return out
