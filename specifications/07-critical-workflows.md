# Critical Workflow Specifications

This document defines target contracts for the most financially and operationally sensitive workflows. Current code behavior is the source for existing facts; the target requirements below are normative and permit breaking redesign.

## 1. Checkout quote and order creation

### Actors
Customer (web/Telegram/API), Store, Catalog/Pricing, Coupon, Wallet/Payments, Order Management, Allocation, Provisioning, Outbox Worker.

### Required flow
1. Resolve actor identity and channel.
2. Resolve requested store using a trusted store context, not only the URL parameter.
3. Verify store active, sales enabled, channel allowed and membership/account eligibility.
4. Load product/bundle and applicable store-specific price.
5. Validate package eligibility, capacity and renewal rules.
6. Validate coupon scope, currency, time window, usage limit and customer limit.
7. Compute a quote using integer arithmetic and explicit currency.
8. Persist an immutable quote snapshot containing catalog version, product facts, price components, coupon, tax/fee policy (if any), store, currency and expiry.
9. On order creation, validate quote expiry and revalidate mutable constraints.
10. Acquire idempotency key and lock the wallet/stock/coupon/allocation resources in a deterministic order.
11. Create order and payment intent/ledger reservation atomically.
12. Commit and emit outbox event in the same transaction.
13. Return order ID, stable state, payment action and correlation ID.

### Requirements
- **MEL-WF-CHK-001:** Quote MUST be side-effect free except explicit quote/audit telemetry.
- **MEL-WF-CHK-002:** The server MUST calculate all prices; client-submitted price/discount/total is ignored.
- **MEL-WF-CHK-003:** Quote MUST include a deterministic breakdown and currency.
- **MEL-WF-CHK-004:** Quote expiry MUST be explicit; order creation MUST reject expired quotes.
- **MEL-WF-CHK-005:** Product, bundle, store and coupon snapshots MUST be retained for later dispute/audit.
- **MEL-WF-CHK-006:** Same idempotency key + same semantic request returns the original order; same key + different request returns conflict.
- **MEL-WF-CHK-007:** Concurrent coupon redemption cannot exceed global or per-customer limits.
- **MEL-WF-CHK-008:** Capacity allocation MUST be reserved atomically or be safely compensatable.
- **MEL-WF-CHK-009:** Order state transitions MUST go through a single state machine with actor/reason and allowed-transition matrix.
- **MEL-WF-CHK-010:** No external panel call occurs inside the database transaction.
- **MEL-WF-CHK-011:** Failure after commit is handled by outbox worker; API retry does not create another order.

### Example
A store sells a 30-day package for 500,000 IRT and a coupon applies a 10% discount capped at 40,000 IRT. The server calculates 50,000 nominal discount, applies the cap, and stores 460,000 IRT as total in the quote snapshot. If the catalog price changes before order creation, the server either accepts the still-valid signed/retained quote under its stated validity policy or rejects and requires a new quote; it must never silently recalculate a different amount while displaying the old quote.

## 2. Payment intent, callback and wallet credit

### Required state model
Payment intent: `created → pending_provider → succeeded | failed | expired | manual_review`.
Provider attempt: `started → succeeded | failed | unknown`.
Refund: `requested → processing → succeeded | failed | manual_review`.

These are target states; existing enum values must be extracted before mapping.

### Requirements
- **MEL-WF-PAY-001:** Payment intent is distinct from gateway attempt and wallet ledger posting.
- **MEL-WF-PAY-002:** Provider callback authenticity MUST be verified using provider-specific signature/state verification, not redirect parameters alone.
- **MEL-WF-PAY-003:** Callback processing MUST verify merchant account, amount, currency, external reference, purpose, store and payment ownership.
- **MEL-WF-PAY-004:** Callback handling MUST be idempotent across concurrent duplicate callbacks.
- **MEL-WF-PAY-005:** A successful top-up MUST create one balanced ledger transaction; it MUST not update wallet balance directly.
- **MEL-WF-PAY-006:** An order payment MUST transition the associated order once and enqueue provisioning once.
- **MEL-WF-PAY-007:** Provider timeout is an unknown outcome, not proof of failure; reconcile before retrying charge/refund.
- **MEL-WF-PAY-008:** Manual receipt review MUST preserve reviewer, decision, reason, receipt fingerprint and timestamps.
- **MEL-WF-PAY-009:** Receipt duplicate detection is a risk signal; policy must distinguish exact duplicate, near duplicate and false positive.
- **MEL-WF-PAY-010:** Bank-SMS matching MUST be explainable, auditable and never auto-credit ambiguous matches.
- **MEL-WF-PAY-011:** Refunds MUST reference original payment/ledger entries and use compensating postings, not deletion/edit of original entries.
- **MEL-WF-PAY-012:** Unknown refund outcome MUST be reconciled with provider before a second refund request.

### Example
Gateway callback arrives twice simultaneously. Both transactions attempt to claim the payment success transition. One wins the row lock/idempotency constraint and posts the ledger transaction; the other observes the already-settled state and returns the same semantic success response. There is one wallet credit and one notification.

## 3. Provisioning and delivery

### Required flow
1. Worker claims an outbox event with a lease.
2. Validate order is paid and provisionable.
3. Re-check store, product snapshot, account limits and allocation.
4. Create a durable provisioning attempt with attempt number.
5. Call panel adapter outside DB transaction using a stable external correlation/reference where supported.
6. On success, persist remote identifiers, account state and delivery snapshot; transition order to completed.
7. On transient failure, schedule bounded retry.
8. On permanent failure, route to manual review/compensation.
9. On unknown outcome, query panel for the intended username/reference before create retry.
10. Emit notification and webhook events after commit.

### Requirements
- **MEL-WF-PRV-001:** Provisioning MUST be idempotent at the application and provider boundary where possible.
- **MEL-WF-PRV-002:** Every attempt MUST have an explicit transient/permanent/unknown classification.
- **MEL-WF-PRV-003:** Unknown provider outcome MUST trigger reconciliation before another create.
- **MEL-WF-PRV-004:** Credentials/configuration MUST be loaded from a versioned panel integration record.
- **MEL-WF-PRV-005:** Adapter capabilities MUST be checked before invoking optional provider operations.
- **MEL-WF-PRV-006:** Delivery credentials/configuration MUST be snapshotted at completion but secret fields must be excluded.
- **MEL-WF-PRV-007:** Order and account transitions MUST be persisted with audit and outbox atomically.
- **MEL-WF-PRV-008:** A panel outage MUST not block unrelated stores/providers.

### Example
Panel request times out after remote account creation. The attempt becomes `unknown`, not `failed`. Worker searches the panel by deterministic username or external reference. If found, it binds the remote account and completes the order; if not found after the provider's consistency window, it may retry with the same idempotency/correlation identity.

## 4. Refund and account return

- Eligibility must be computed from an immutable policy snapshot, account usage and order/payment history.
- Return preview must disclose used traffic, limit, elapsed period, calculated refund and any deductions.
- Approval/commit must lock order, account, wallet and ledger resources consistently.
- Provider account disable/delete is a separate side effect with its own attempt/outcome.
- Refund ledger posting must be exactly once and linked to the original debit/credit.
- If remote disable fails after refund approval, mark the account as operationally at-risk and retry/alert; do not silently imply it is disabled.
- A return after prior renewal, transfer, partial use or account merge must follow explicit rules.

## 5. Wallet adjustment and person consolidation

- Manual wallet adjustments require reason, actor, store, currency and balanced ledger entries.
- Reseller/customer wallet actions cannot cross store scope.
- Person consolidation preflight lists identities, wallets, account ownership, referral links, orders, open payments, tickets and active VPN accounts.
- Consolidation approval must state what is transferred, retained, merged or blocked.
- Wallet transfer uses ledger postings and a durable transfer record.
- Operations are idempotent and resumable; partial failure cannot leave two independently spendable copies of the same balance.

## 6. Workflow test matrix

| Scenario | Expected invariant |
|---|---|
| Duplicate checkout request | One order |
| Same key, changed payload | Conflict |
| Concurrent coupon use at limit | Limit never exceeded |
| Duplicate payment callback | One payment settlement |
| Provider timeout after charge | Reconcile before retry |
| Worker crash after panel success | Reconcile remote object, no duplicate |
| Refund callback replay | One compensating ledger posting |
| Cross-store account return | Denied |
| Two simultaneous wallet spends | No negative balance unless policy explicitly permits |
| Duplicate reward event | One points/commission posting |
| Duplicate outbox delivery | Handler idempotent |
