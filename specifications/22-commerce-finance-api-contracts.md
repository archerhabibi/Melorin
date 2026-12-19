# 22. Commerce and finance API contracts: Catalog, Orders, Payments and Wallet

## Evidence and scope

Derived from route handlers, Pydantic schemas and application/service code in `modules/catalog`, `modules/orders`, `modules/payments`, and `modules/wallet`. This is a source-code contract, not a generated OpenAPI snapshot. Paths below are router-local; the global `/api/v1` prefix and router composition are described in document 16. The Catalog TLS authorization route is deliberately hidden from OpenAPI.

## 1. Route manifest

### Catalog

| Method | Path | Handler |
|---|---|---|
| GET | `/stores/main` | `get_main_store` |
| GET | `/stores/by-slug/{slug}` | `store_by_slug` |
| GET | `/stores/by-domain/{domain}` | `store_by_domain` |
| GET | `/tls/ask` | `tls_ask` (hidden; Caddy on-demand TLS authorization) |
| GET | `/stores/{store_id}` | `get_store` |
| GET | `/stores/{store_id}/catalog` | `catalog` |
| GET | `/stores/{store_id}/bundles` | `bundles` |
| GET | `/stores/{store_id}/bundles/{bundle_id}/packages` | `bundle_packages` |
| GET | `/stores/{store_id}/accounts/{account_id}/renewal` | `renewal_info` |
| GET | `/stores/{store_id}/accounts/{account_id}/renewal-packages` | `renewal_packages` |
| POST | `/stores/{store_id}/checkout/quote` | `checkout_quote` |
| POST | `/stores/{store_id}/coupons/validate` | `validate_coupon` |
| GET | `/stores/{store_id}/coupons` | `list_coupons` |
| POST | `/stores/{store_id}/coupons` | `create_coupon` (201) |
| PATCH | `/stores/{store_id}/coupons/{coupon_id}` | `patch_coupon` |
| GET | `/stores/{store_id}/coupons/redemptions` | `coupon_redemptions` |

### Orders

| Method | Path | Handler | Contract |
|---|---|---|---|
| POST | `/stores/{store_id}/orders` | `create_order` | `CreateOrder` → `OrderOut`, 201; Idempotency-Key required |
| POST | `/stores/{store_id}/test-account` | `test_account` | `OrderOut`, 201 |
| GET | `/stores/{store_id}/orders` | `list_orders` | Caller-scoped order list |
| GET | `/stores/{store_id}/orders/{order_id}` | `get_order` | Caller-scoped order |
| POST | `/stores/{store_id}/vpn-accounts/{account_id}/return` | `return_vpn_account` | Return/refund decision; business rejection uses 409 |

### Payments

| Method | Path | Handler | Contract |
|---|---|---|---|
| POST | `/stores/{store_id}/wallet/topups` | `topup` | `TopupRequest` → `PaymentOut`; Idempotency-Key required |
| GET | `/stores/{store_id}/payments` | `my_payments` | Caller-scoped payment list |
| GET | `/stores/{store_id}/payments/{payment_id}` | `get_payment` | Caller-scoped payment |
| POST | `/stores/{store_id}/payments/{payment_id}/receipt` | `upload_receipt` | Multipart receipt; rate limit 6/min |
| POST | `/payments/bank-sms/{store_id}` | `bank_sms_webhook` | Bank-SMS ingestion; rate limit 120/min |
| GET | `/payments/callbacks/{provider}` | `payment_callback_get` | Provider callback |
| POST | `/payments/callbacks/{provider}` | `payment_callback_post` | Provider callback |

### Wallet

| Method | Path | Handler | Contract |
|---|---|---|---|
| GET | `/stores/{store_id}/wallet` | `my_wallet` | `WalletOut` |
| GET | `/stores/{store_id}/wallet/transactions` | `my_transactions` | Paginated `Page[LedgerEntryOut]` |

## 2. Request and response shapes

### Quote and checkout

The quote request contains required `product_id: UUID`, optional `coupon_code` (max 50), `bundle_id`, `selected_panel_id`, `vpn_account_id`, and `renewal_mode: replace|queue` (default `replace`).

The wallet quote response extends the quote with `wallet_balance`, `sufficient_funds`, `balance_after`, `shortfall`, and `payment = wallet`; the underlying quote includes product, unit price, discount, total, currency, coupon and optional renewal projections.

A quote is a preview, not a reservation. Order creation must revalidate price, coupon quota, product availability, panel capacity, account eligibility and wallet funds inside its authoritative transaction. A successful quote must not guarantee a later checkout.

### Create order

The source schema accepts:
- `product_id: UUID` (required)
- `payment_method: wallet` (default and only supported method in this command)
- `coupon_code` (optional, max 50)
- `kind: purchase|renewal` (default `purchase`)
- optional `vpn_account_id`, `bundle_id`, `selected_panel_id`
- optional `account_name` (max 40)
- `renewal_mode: replace|queue` (default `replace`)

The endpoint requires `Idempotency-Key` length 8–100 and returns 201. The service builds a canonical request identity from material request fields, including normalized coupon and renewal mode. Reusing a key with a different request identity fails with `IDEMPOTENCY_KEY_REUSE` (409). A database uniqueness constraint is the concurrency backstop; the insert uses a savepoint so a losing concurrent request can recover the winner.

### Top-up, payment and wallet

Top-up request: `amount: int > 0`, `provider: string` defaulting to `manual_card`; the endpoint also requires an 8–100 character idempotency key.

Payment output includes payment/store/user identifiers, purpose, optional order ID, provider, amount, currency, status, receipt presence, redacted instructions, creation time and optional extracted receipt facts. Secret-bearing provider instructions must not be serialized. Bank-SMS responses expose token presence/hint, not stored plaintext; token creation/rotation may return plaintext only once.

Wallet output includes wallet/store IDs, kind, currency, balance and optional linked Telegram ID. Ledger-entry output includes transaction ID, kind, signed amount, optional balance-after, memo, optional order ID and creation time. The ledger is the financial source of truth; wallet balance is a projection.

## 3. Transaction and money movement invariants

### Order creation

The create-order use case owns one database transaction covering:
1. Membership, feature flag, purchase/renewal eligibility and renewal-mode validation.
2. Product, sellable bundle, panel selection and account-name resolution.
3. Coupon eligibility/quota lock, price calculation and immutable order/pricing snapshots.
4. Order insertion under the unique idempotency constraint.
5. Coupon redemption.
6. Customer wallet debit and, for reseller sales, reseller-owner Main Store wallet debit for reseller cost.
7. Paid-state transition and durable order-paid event/outbox record.

VPN provisioning and other external panel operations occur asynchronously after commit, never inside the checkout transaction.

### Wallet payment

The payment use case locks involved wallets in canonical UUID order. For reseller sales it locks the reseller profile and verifies debt capacity before any debit. It checks customer funds and posts balanced movements:
- customer wallet: `-order.total`
- store revenue clearing: `+order.total`
- where applicable reseller owner wallet: `-reseller_cost`
- Main Store revenue clearing: `+reseller_cost`

The order paid transition and idempotent order-paid event belong to the same transaction. Customer wallet cannot go below zero; reseller-owner wallet may go negative only within its configured debt floor.

### Refund and return

Refund is a single-writer compensating operation: lock order; make already-refunded an idempotent no-op; reject non-refundable states; transition to `REFUND_PENDING`; reverse original customer and reseller-cost ledger transactions with deterministic idempotency keys; release coupon; transition to `REFUNDED`; emit required renewal rollback/VPN revoke, order-refunded and notice events; write audit; commit. Automatic refunds after exhausted provisioning retries must use this same path.

The account-return route's current policy is volume accounts only, within 3 days, at most 5% usage, and no more than 3 returns per day. Refund credits the caller's wallet in the same store. These limits should become named domain policy values and have boundary tests, rather than being duplicated in route/UI code.

## 4. Target architecture requirements

1. **Application command ownership:** HTTP handlers validate transport data and invoke use cases. Pricing, ledger postings, refund orchestration and state transitions do not belong in routers.
2. **Quote/checkout parity:** share pure calculations, but revalidate mutable state at command time. Quote expiry is needed only if price/inventory is actually reserved.
3. **Durable idempotency:** persist key, principal, store, operation, canonical request hash, result/response reference and retention policy. Unique scope must match principal/store/operation.
4. **Callback inbox:** authenticate provider callbacks, normalize status, safely retain callback evidence, deduplicate provider event/reference IDs and apply guarded payment-state transitions.
5. **No external I/O under DB locks:** gateway create/verify/refund, OCR, object storage and panel provisioning run outside long DB transactions. Use durable intents, inbox/outbox and reconciliation for ambiguous outcomes.
6. **Immutable ledger:** never update/delete posted transactions or entries; corrections are compensating postings. Enforce balanced postings at database commit and in domain tests.
7. **Explicit currency semantics:** every amount has currency and defined minor-unit/rial convention. Reject cross-currency wallet use unless an exchange transaction is modeled.
8. **Payment/ledger separation:** provider payment status and wallet credit are distinct facts. Only verified, deduplicated settlement may post a top-up ledger transaction.
9. **Receipt privacy:** private storage, content validation, malware scanning, bounded OCR, redaction and no-store download semantics.
10. **Canonical StoreScope:** all order/payment/wallet reads and writes use a single tenant context. Cross-tenant IDs must not leak existence through response details or timing.
11. **Bounded pagination:** order/payment list handlers currently show no explicit page parameters; introduce bounded pagination and deterministic ordering before dataset growth.
12. **Transaction ownership:** avoid hidden commits in query handlers; wallet balance and ledger rows must reflect committed transactions.

## 5. Acceptance scenarios

- A quote cannot be relied on after balance, coupon quota or product availability changes.
- Same idempotency key and same canonical request returns the original order; changing product, coupon, bundle, account or renewal mode returns 409.
- Concurrent identical checkout requests create one order and one set of ledger debits.
- Concurrent renewals of one VPN account cannot both charge successfully.
- Customer funds and reseller debt capacity are checked before any debit; failure leaves order and balances unchanged.
- Replayed provider callbacks, including GET/POST variants, cannot credit a wallet twice.
- One successful settlement creates exactly one balanced top-up ledger transaction.
- Repeating admin/system refund creates no additional reversal postings or duplicate revocation.
- Receipt upload is rate-limited, private and validated; it reveals neither OCR internals nor secrets.
- Reseller cannot access another store's order, payment or wallet by substituting IDs.
- Ledger pagination is deterministic and never exposes mutable/deleted postings.
- Return policy rejects >3 days, >5% usage, exhausted daily quota and non-volume accounts; valid return credits the correct wallet exactly once.

## 6. Verification still required

- Generate canonical FastAPI route registry/OpenAPI from the imported app; compare final paths, methods, status codes, schemas, dependencies and hidden routes.
- Extract complete callback and receipt-upload schemas, provider-specific state mapping and signature validation.
- Verify ledger invariants against PostgreSQL constraints/triggers and run concurrent checkout/refund tests.
- Run existing order/payment/wallet test suites. Tests were inventoried in document 11 but were not executed during this documentation pass.
- Exercise gateway timeout, ambiguous callback, OCR/object-storage failure and outbox worker crash recovery.
