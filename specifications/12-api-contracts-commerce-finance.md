# API Contracts — Commerce and Finance

> Code-derived contract snapshot. Source branch: `spec/code-derived-requirements`. This document records behavior visible in FastAPI route functions and Pydantic models; it is not a substitute for a generated OpenAPI document. Fields not proven by the inspected source are marked **UNVERIFIED**.

## 1. Contract conventions

- Store-facing routes receive `StoreCtx`; reads of customer-owned orders/payments are scoped to both the authenticated user and the selected store.
- Mutating checkout and top-up requests require `Idempotency-Key` (8–100 characters) at the HTTP boundary.
- IDs are UUIDs in the inspected request/response models.
- Money is represented as integer minor/business units with a separate currency string. The API contract must explicitly state the currency exponent and unit per currency before external client generation.
- Error responses use application error codes. A complete error envelope and status-code matrix remains **UNVERIFIED** and must be generated from the shared exception handlers.

## 2. Orders

### POST /stores/{store_id}/orders

- Success: HTTP 201; response model `OrderOut`.
- Required header: `Idempotency-Key`, length 8..100.
- Request (`CreateOrder`):
  | Field | Type | Required | Constraints/default |
  |---|---|---:|---|
  | product_id | UUID | yes | — |
  | payment_method | string | no | exactly `wallet`; default `wallet` |
  | coupon_code | string/null | no | max 50; default null |
  | kind | string | no | `purchase` or `renewal`; default purchase |
  | vpn_account_id | UUID/null | no | — |
  | bundle_id | UUID/null | no | — |
  | selected_panel_id | UUID/null | no | — |
  | account_name | string/null | no | max 40 |
  | renewal_mode | string | no | `replace` or `queue`; default replace |
- Response (`OrderOut`): id, number, store_id, user_id, product_id, kind, renewal_mode, status, payment_method, channel, currency, unit_price, discount, total, coupon_code, product_snapshot, vpn_account_id, bundle_id, selected_panel_id, requested_account_name, needs_review, created_at, paid_at, completed_at; optional payment_id and payment_instructions.
- Business rules proven in service code:
  1. Only wallet payment is accepted for checkout.
  2. Membership must be active and purchase feature flag enabled.
  3. A renewal must target the caller's account in the same store and use the same product as the existing account.
  4. Queue mode is meaningful only for renewals and must pass queueability checks.
  5. Allocation, pricing, coupon resolution and checkout request identity are captured before money moves.
  6. Reusing an idempotency key with a different normalized request returns `IDEMPOTENCY_KEY_REUSE` (409).
  7. A unique database constraint is the final concurrency guard; a losing concurrent request reloads the winning order.
  8. Wallet debit, reseller cost/debt accounting, coupon redemption, order state and ledger effects are intended to share one transaction; provisioning is emitted after payment through the outbox.
- Important errors observed: `BAD_RENEWAL_MODE` (400), `WALLET_ONLY` (400), `NOT_A_MEMBER` (403), `RENEWAL_PRODUCT_MISMATCH` (409), `RENEWAL_PRODUCT_UNAVAILABLE` (409), `BAD_ORDER_KIND` (400), `IDEMPOTENCY_KEY_REUSE` (409), `INSUFFICIENT_FUNDS` (402). Full error payload shapes are **UNVERIFIED**.

### GET /stores/{store_id}/orders

Returns `list[OrderOut]`; only the caller's own orders in the selected store are returned. Pagination is not exposed by this route in the inspected implementation.

### GET /stores/{store_id}/orders/{order_id}

Returns one `OrderOut`. Cross-user or cross-store IDs are intentionally indistinguishable from missing resources (404 through StoreScope).

### POST /stores/{store_id}/test-account

Creates a test order and returns `OrderOut` with HTTP 201. Exact eligibility, quotas, and grant lifecycle are **UNVERIFIED** here; see system/test-account requirements.

### POST /stores/{store_id}/vpn-accounts/{account_id}/return

Returns the account through the orders/account-return service. Source docstring states volume accounts only, within 3 days, at most 5% used, and a maximum of 3 returns/day. Rejection is a 409 with a Persian reason. The exact JSON response schema is **UNVERIFIED**.

## 3. Wallet top-ups and payments

### POST /stores/{store_id}/wallet/topups

- Request (`TopupRequest`): `amount: int > 0`, `provider: str = "manual_card"`.
- Required `Idempotency-Key` header, length 8..100.
- Calls payment intent creation with purpose `wallet_topup`; returns `PaymentOut`.
- `PaymentOut`: id, store_id, user_id, purpose, order_id|null, provider, amount, currency, status, has_receipt, instructions|null, created_at, receipt_read|null.
- Secrets are stripped from payment instructions before serialization.
- Provider allow-list, amount ceiling, and currency conversion rules are **UNVERIFIED** in this route/schema excerpt.

### GET /stores/{store_id}/payments and GET /stores/{store_id}/payments/{payment_id}

Return the caller's own payments/top-ups in the current store; detail access is scoped through StoreScope.

### POST /stores/{store_id}/payments/{payment_id}/receipt

- Multipart fields: required `file`; optional `paid_at` (max 40), `reference` (max 40), `source_card_last4` (max 8), `file_unique_id` (max 128).
- Rate limit: 6 uploads per 60 seconds under key `receipt-upload`.
- File size is bounded by configured `max_upload_bytes`; content is validated before storage.
- Duplicate receipt fingerprint policy is store-specific: `warn` accepts and flags; `block` rejects with 409 `RECEIPT_DUPLICATE`.
- OCR is asynchronous; request processing does not call OCR inline. The response can show a pending OCR state.
- A Telegram-origin stable file id can complement the SHA-256 digest.
- The bank SMS, not the receipt image, is the proof when SMS auto-verification is enabled.
- The exact accepted MIME types and validation error schema are delegated to storage validation and remain **UNVERIFIED** here.

### POST /payments/bank-sms/{store_id}

- Auth: `X-Webhook-Token` or Bearer token; token is authenticated against the store's configured source.
- Accepts JSON or form body. Text may be supplied under one of: text, message, body, msg, content, sms. Sender aliases: sender, from, address, number, originating_address.
- Body max 8192 bytes; missing text => 422; malformed body => 400; too large => 413.
- Rate limit: 120 requests per 60 seconds.
- Response: `{ok: true, status, duplicate}`; duplicate indicates an idempotent replay.
- Token is stored as SHA-256 hash; plaintext is shown only when created/rotated.

### GET/POST /payments/callbacks/{provider}

Both methods are supported with distinct operation IDs. Callback parameters are read from query string and, for POST, string-valued form fields. The callback body is not logged. Success redirects (303) to the store web payment page with payment id and status. Provider-specific signature verification and replay rules live in the service layer and must be documented per adapter before production.

## 4. Wallet read API

### GET /stores/{store_id}/wallet

Returns `WalletOut`: id, store_id, kind, currency, balance, telegram_id|null. It is the authenticated user's wallet for the store's configured currency.

### GET /stores/{store_id}/wallet/transactions

Returns `Page[LedgerEntryOut]` using shared `PageParams`. Entry fields: transaction_id, kind, amount, balance_after|null, memo|null, order_id|null, created_at. Exact default/max page size is **UNVERIFIED** in this route excerpt.

## 5. Sequence: wallet checkout

```mermaid
sequenceDiagram
    actor Customer
    participant API as Orders API
    participant App as Checkout service
    participant DB as PostgreSQL
    participant Ledger as Wallet/Ledger
    participant Outbox
    participant Worker
    Customer->>API: POST order + Idempotency-Key
    API->>App: CreateOrder + StoreCtx
    App->>DB: Check existing key + request fingerprint
    App->>DB: Validate membership, product, renewal and allocation
    App->>DB: Lock coupon / wallet / reseller profile as required
    App->>Ledger: Post balanced debit/credit entries
    App->>DB: Persist order + state transition + outbox
    DB-->>API: Commit transaction
    API-->>Customer: 201 OrderOut
    Outbox-->>Worker: Provisioning event
    Worker->>DB: Record provisioning outcome
```

## 6. Contract completion gates

- Generate and check in OpenAPI JSON from the actual application factory with production-equivalent dependency overrides.
- For every operation, record auth scheme, permission, store scope, request schema, response schema, status codes, stable error codes, idempotency, rate limits and examples.
- Add contract tests that compare generated OpenAPI against the committed artifact.
- Treat this file as a verified subset, not a complete API specification.
