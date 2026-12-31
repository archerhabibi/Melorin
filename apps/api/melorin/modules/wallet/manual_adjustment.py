"""Authorized manual customer-wallet adjustments for Main Store and reseller stores.

All writes use the shared double-entry ledger. Store-specific counter-accounts
are selected here so callers cannot accidentally post a Main Store adjustment
against a reseller's cash account (or vice versa).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from melorin.core import audit, settings_store
from melorin.core.errors import AppError, NotFound
from melorin.kernel.models.stores import Store, StoreMembership
from melorin.kernel.models.wallet import LedgerEntry
from melorin.modules.wallet import service as wallet


async def adjust_customer_wallet(
    session,
    store: Store,
    customer_id: uuid.UUID,
    *,
    amount: int,
    reason: str,
    reference: str | None,
    idempotency_key: str,
    actor_id: uuid.UUID,
    actor_type: str,
) -> dict:
    """Credit/debit an active customer wallet in exactly one store, once.

    Positive amounts credit the wallet; negative amounts debit it. The contra
    account differs by store type because reseller cash and platform manual
    adjustments represent different economic events.
    """
    if store.kind not in {"main", "reseller"}:
        raise AppError("INVALID_STORE_KIND", "نوع فروشگاه برای اصلاح موجودی معتبر نیست.", 409)
    reason = reason.strip()
    reference = reference.strip() if reference else None
    if len(reason) < 3:
        raise AppError("BAD_REASON", "ثبت دلیل معتبر برای تغییر موجودی الزامی است.", 400)
    if amount == 0:
        raise AppError("BAD_AMOUNT", "مبلغ باید بزرگ‌تر یا کوچک‌تر از صفر باشد.", 400)

    membership = await session.scalar(
        select(StoreMembership)
        .where(
            StoreMembership.store_id == store.id,
            StoreMembership.user_id == customer_id,
            StoreMembership.role == "customer",
        )
        .with_for_update()
    )
    if membership is None or membership.status != "active":
        raise NotFound("مشتری فعال این فروشگاه")

    key = f"reseller-adjust:{store.id}:{idempotency_key}" if store.kind == "reseller" else f"main-store-adjust:{store.id}:{idempotency_key}"
    kind = (
        ("main_store_manual_credit" if amount > 0 else "main_store_manual_debit")
        if store.kind == "main"
        else ("reseller_manual_topup" if amount > 0 else "reseller_manual_correction")
    )
    counter_account = wallet.acc_manual_adjustment(store.id) if store.kind == "main" else wallet.acc_reseller_cash(store.id)

    async with session.begin_nested():
        customer_wallet = await wallet.get_wallet(session, customer_id, store.id, currency=store.currency)
        await wallet.lock_wallets(session, [customer_wallet])
        existing = await wallet.find_tx(session, key)

        if existing is not None:
            # Idempotent replay is valid only for the exact same operation.
            existing_amount = await session.scalar(
                select(LedgerEntry.amount).where(
                    LedgerEntry.transaction_id == existing.id,
                    LedgerEntry.wallet_id == customer_wallet.id,
                )
            )
            if existing.kind != kind or existing.store_id != store.id or existing_amount != amount:
                raise AppError("IDEMPOTENCY_KEY_REUSE", "کلید idempotency قبلاً برای عملیات دیگری استفاده شده است.", 409)
            tx, created = existing, False
        else:
            if store.kind == "reseller":
                cap = await settings_store.get(session, "reseller.manual_topup_max")
                if cap and abs(amount) > int(cap):
                    raise AppError("BAD_AMOUNT", "مبلغ از سقف مجاز اصلاح دستی بیشتر است.", 400)
            if amount < 0 and customer_wallet.balance + amount < 0:
                raise AppError("INSUFFICIENT_FUNDS", "کسر دستی نمی‌تواند موجودی کیف پول را منفی کند.", 409)
            tx, created = await wallet.post(
                session,
                kind=kind,
                key=key,
                currency=store.currency,
                store_id=store.id,
                postings=[
                    wallet.Posting(amount, wallet=customer_wallet, min_balance=0),
                    wallet.Posting(-amount, account=counter_account),
                ],
                actor_id=actor_id,
                memo=(reason + (f" | ref: {reference}" if reference else ""))[:500],
            )
            if not created:
                # A concurrent caller won the unique idempotency key race. Verify
                # its exact intent before returning the existing transaction.
                existing_amount = await session.scalar(
                    select(LedgerEntry.amount).where(
                        LedgerEntry.transaction_id == tx.id,
                        LedgerEntry.wallet_id == customer_wallet.id,
                    )
                )
                if tx.kind != kind or tx.store_id != store.id or existing_amount != amount:
                    raise AppError("IDEMPOTENCY_KEY_REUSE", "کلید idempotency قبلاً برای عملیات دیگری استفاده شده است.", 409)

        if created:
            audit.record(
                session,
                "reseller.customer_wallet_adjusted" if store.kind == "reseller" else "main_store.customer_wallet_adjusted",
                actor_id=actor_id,
                actor_type=actor_type,
                entity_type="wallet",
                entity_id=customer_wallet.id,
                store_id=store.id,
                data={
                    "customer_id": str(customer_id),
                    "amount": amount,
                    "currency": store.currency,
                    "reason": reason,
                    "reference": reference,
                    "transaction_id": str(tx.id),
                    "tx": str(tx.id),
                    "store_kind": store.kind,
                },
            )

    await session.commit()
    return {
        "ok": True,
        "balance": customer_wallet.balance,
        "currency": store.currency,
        "transaction_id": tx.id,
        "created": created,
    }
