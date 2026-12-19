# Module Specification — Payments, Wallet and Finance

## 1. Responsibility

Payments manages payment intents, provider callbacks, receipt upload/review, bank-SMS ingestion/matching/reconciliation, OCR assistance and refund operations. Wallet manages balanced ledger postings and wallet projection. Orders calls wallet services during checkout. These boundaries must remain explicit: a payment success funds a wallet; the order purchase debits that wallet.

Primary code areas: `modules.payments`, `modules.payments.adapters`, `modules.wallet`, `domain.ledger`, `domain.order_state`, `kernel.models.payments`, `kernel.models.wallet`, `core.events`.

## 2. Payment methods and providers

Code includes manual-card destination, Zarinpal and a provider registry with a common adapter protocol. Payment adapters create intent, verify callback, query status, refund and normalize provider status. Store-owned payment configuration separates public destination/instructions from encrypted credentials. Disabling new charges must not erase credentials needed for existing callbacks/refunds.

## 3. Functional requirements

- **MEL-FR-PAY-001:** Create a payment intent scoped to authenticated user and store with amount, currency, purpose, provider and idempotency key.
- **MEL-FR-PAY-002:** Validate provider/store currency compatibility and configured destination before intent creation.
- **MEL-FR-PAY-003:** Never expose provider credentials in customer-facing instructions, logs or generic settings responses.
- **MEL-FR-PAY-004:** Verify callback authenticity and correlate callback to a known payment/provider reference before changing state.
- **MEL-FR-PAY-005:** Duplicate, out-of-order and concurrent callbacks MUST be replay-safe.
- **MEL-FR-PAY-006:** Unknown external create outcome MUST be marked unknown/reconciliation-required; blind retry is forbidden when duplicate external intents are possible.
- **MEL-FR-PAY-007:** Payment status inquiry/reconciliation MUST resolve ambiguous state without creating a second charge.
- **MEL-FR-PAY-008:** Manual receipt upload MUST validate ownership, file type, size, purpose and payment state.
- **MEL-FR-PAY-009:** Receipt fingerprint policy MUST support warning or blocking duplicates as configured; duplicate blocking must happen before durable acceptance.
- **MEL-FR-PAY-010:** OCR is advisory extraction; human/admin review or bank-SMS evidence remains authoritative according to configured verification mode.
- **MEL-FR-PAY-011:** Bank-SMS messages MUST be authenticated, deduplicated and matched to at most one eligible payment under deterministic matching rules.
- **MEL-FR-PAY-012:** Refund requests MUST track provider operation, external reference and local ledger reversal separately.
- **MEL-FR-PAY-013:** Existing payment callbacks/refunds MUST remain processable after new payment method creation is disabled.

## 4. Wallet and ledger requirements

- **MEL-FR-FIN-001:** Wallet lookup MUST include user, store, currency and wallet kind.
- **MEL-FR-FIN-002:** Every credit/debit MUST create a balanced ledger transaction and update wallet projection atomically.
- **MEL-FR-FIN-003:** Wallet debit MUST enforce available balance or explicitly authorized credit/debt limit under row lock.
- **MEL-FR-FIN-004:** All wallet locks MUST use deterministic ordering to avoid deadlocks.
- **MEL-FR-FIN-005:** Ledger history MUST be append-only; corrections use compensating entries.
- **MEL-FR-FIN-006:** Wallet top-up, purchase, refund, reseller cash, revenue, referral and loyalty expense accounts MUST have documented posting semantics.
- **MEL-FR-FIN-007:** Person consolidation MUST route wallet access without hiding nonzero balances or losing funds.
- **MEL-FR-FIN-008:** Daily ledger audit MUST reconcile balances and report discrepancies with sufficient evidence for investigation.

## 5. Payment lifecycle

```text
Intent requested → created/pending → provider callback or inquiry
                         │                 ├── succeeded → wallet credit + outbox
                         │                 ├── failed
                         │                 └── unknown → reconciliation/manual review
                         └── manual receipt → OCR/matching/review → approved or rejected
```

Refund is a separate lifecycle: request → provider refund/inquiry → confirmed result → compensating ledger posting and order state update. A refund must not be recorded as complete merely because a request was sent.

## 6. Acceptance scenarios

- Same idempotency key and same request yields the same payment; changed request yields conflict.
- Callback replay does not credit the wallet twice.
- Provider timeout after request transmission results in unknown state, not immediate blind retry.
- A disabled gateway still permits verification/refund for pre-existing payments.
- A receipt belonging to another user/store cannot be attached to a payment.
- Two bank SMS messages with the same provider reference cannot both settle separate payments.
- Wallet debit under concurrent purchase requests cannot make balance negative unless an explicit credit policy permits it.
- A ledger transaction with unbalanced lines is rejected before commit.

## 7. Open decisions

Define amount units per currency, fees/tax treatment, payment expiration, bank-SMS trust model, receipt evidence retention, OCR provider privacy, manual reviewer separation-of-duty and refund service-level expectations.
