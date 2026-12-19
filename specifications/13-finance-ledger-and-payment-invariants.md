# Finance, Ledger and Payment Invariants

## 1. Scope and source model

This specification is derived from the inspected order/payment/wallet services and SQLAlchemy models. It describes the intended accounting semantics visible in code; it does not certify external gateway settlement or production accounting compliance.

Core records:
- `Wallet`: unique by (user_id, store_id, kind, currency); balance is a projection, not the source of truth.
- `LedgerTransaction`: idempotent transaction header; may reference store, order, payment and reversal.
- `LedgerEntry`: signed amount against a named account and optionally a wallet.
- `Payment`: intent/status/provider/external reference; unique provider+external_ref and user+store+idempotency key.
- `PaymentAttempt`: appendable trace of gateway interactions.
- `RefundOperation`: durable gateway-refund workflow state.
- `PaymentReceiptFingerprint`: receipt duplicate detection by SHA-256 and/or Telegram file_unique_id.
- `BankSmsSource` / `BankSmsMessage`: store SMS forwarder configuration and deduplicated inbound messages.

## 2. Non-negotiable invariants

| ID | Invariant | Enforcement evidenced in code |
|---|---|---|
| FIN-001 | Wallet identity is scoped by user, store, kind and currency. | UniqueConstraint on wallets |
| FIN-002 | A wallet balance is derived from ledger postings and is not the accounting source of truth. | Wallet model docstring; ledger posting service |
| FIN-003 | Every ledger transaction is idempotent by key. | Unique idempotency_key |
| FIN-004 | A ledger transaction cannot reverse itself. | CheckConstraint |
| FIN-005 | A ledger transaction can be reversed at most once, regardless of caller key. | Partial unique index on non-null reverses_id |
| FIN-006 | Zero-value ledger lines are forbidden. | CheckConstraint amount <> 0 |
| FIN-007 | Ledger entries for a transaction must balance to zero. | Model comment identifies deferred PostgreSQL trigger in baseline; trigger definition must be checked against migration |
| FIN-008 | Payment amount must be positive. | CheckConstraint amount > 0 |
| FIN-009 | Payment status is restricted to pending, awaiting_review, succeeded, failed, cancelled, refunded. | CheckConstraint |
| FIN-010 | A gateway external reference is unique per provider. | UniqueConstraint(provider, external_ref) |
| FIN-011 | Payment creation is idempotent per user+store+key. | UniqueConstraint |
| FIN-012 | Refund operation is unique per payment and by idempotency key. | Two UniqueConstraints |
| FIN-013 | Refund gateway I/O must not occur while payment DB locks are held. | RefundOperation model workflow documentation |
| FIN-014 | A receipt image may not be silently treated as bank proof when SMS auto-verification is configured. | Payment receipt route documentation |
| FIN-015 | Receipt fingerprint persists independently of replacement of the payment's current receipt file. | Dedicated fingerprint model |
| FIN-016 | Bank SMS forwarding token is not stored in plaintext. | BankSmsSource stores token_hash and token_hint |
| FIN-017 | One SMS fingerprint per store and one SMS per payment. | UniqueConstraints on bank_sms_messages |

## 3. Ledger posting contract

A ledger transaction consists of one header and two or more non-zero signed postings. For a single currency:

`sum(postings.amount) = 0`

For each wallet posting, the service must:
1. lock all involved wallet rows in a deterministic order;
2. validate status is active;
3. validate applicable minimum balance/debt limit;
4. create the transaction using a stable idempotency key;
5. create all entries in the same database transaction;
6. update the wallet balance projection from the postings;
7. commit only through the transaction owner.

The exact account catalogue, permitted account names, currency cross-account rules, and PostgreSQL deferred trigger implementation require a migration-level audit and are **UNVERIFIED** in this document.

## 4. Wallet-first purchase

The inspected checkout path accepts only `payment_method=wallet`. The customer wallet is the wallet for the current store and currency. For reseller sales, the reseller owner’s Main Store wallet is also locked and debited for reseller cost, subject to the reseller profile debt limit.

Example (illustrative units, not a declared currency exponent):
- Customer wallet: -1,000 for purchase.
- Store revenue account: +1,000.
- If reseller cost is 700: reseller owner's Main Store wallet: -700; corresponding payable/settlement account: +700 (exact account name is service-defined and must be extracted).
- Each posting group must net to zero within its ledger transaction/currency.

No cross-store wallet balance may be used to satisfy the customer purchase. A wallet in one store is not interchangeable with another store's wallet.

## 5. Top-up lifecycle

Expected lifecycle, to be verified against each provider adapter:
1. Create a payment intent with purpose `wallet_topup`, amount > 0, provider and idempotency key.
2. Persist provider instructions with secret redaction at response serialization.
3. For manual-card flows, accept a receipt claim and optionally OCR it asynchronously.
4. Match bank SMS using store configuration, time window, sender allow-list and amount/reference rules.
5. Transition payment to a terminal success state only after the provider/SMS/manual-review authority is satisfied.
6. Post exactly one balanced ledger transaction crediting the correct store wallet.
7. Persist attempts and audit facts sufficient for reconciliation.

**Open verification:** all provider-specific signature algorithms, callback status maps, amount/currency comparison, stale callback handling and terminal-state transition graph need per-adapter extraction.

## 6. Refund workflow

The `RefundOperation` model documents a durable external-side-effect protocol:
- create/commit one operation before contacting the gateway;
- make gateway call without holding payment row locks;
- persist external reference/outcome before reversing ledger;
- if process restarts with processing + external_ref, finish ledger reversal without a second gateway call;
- if processing has no external_ref, outcome is unknown and operation goes to manual review;
- uniqueness by payment and idempotency key prevents duplicate refunds.

A refund must reverse the original financial effect, not create an unrelated credit. Reversal linkage must use `reverses_id`; the unique partial index enforces one reversal per transaction. Exact partial-refund policy, fee handling, and whether multiple refund operations per payment are intentionally forbidden are decisions to retain or revisit before redesign.

## 7. Failure and recovery scenarios

| Scenario | Required outcome |
|---|---|
| Same top-up request repeated with same key | Return same payment intent; never create a second payment |
| Same key with different amount/provider | Stable idempotency conflict; do not mutate original payment |
| Duplicate gateway callback | No second wallet credit; record/replay safely |
| Callback arrives after cancellation/refund | No illegal state regression; record attempt and reconcile |
| Two simultaneous checkout requests spend same wallet | Wallet row locking serializes; one may fail insufficient funds |
| Reseller debt limit exceeded | Reject before any debit; no partial ledger |
| Worker crashes after refund gateway success | Resume ledger reversal from persisted external_ref |
| Worker crashes before gateway outcome is known | Manual reconciliation; do not blindly call gateway again |
| Receipt duplicate under warn policy | Accept but mark for reviewer attention |
| Receipt duplicate under block policy | Reject before attaching/storing the receipt |
| SMS forwarder retries same message | Return duplicate=true; do not create second match |

## 8. Required acceptance tests

- Property-based ledger balancing across 2..N postings and multiple currencies.
- Concurrent idempotency race tests for order, payment and ledger transaction.
- Concurrent wallet spending and reseller debt-limit boundary tests.
- Exactly-once wallet credit under duplicate callback and worker retry.
- Refund crash-point tests at every boundary before/after external call and before/after ledger reversal.
- Reversal uniqueness across different idempotency keys.
- Cross-store wallet isolation tests.
- Receipt duplicate warn/block tests using both digest and Telegram file ID.
- Bank SMS replay, ambiguity, time-window, sender allow-list and balance-gap tests.
