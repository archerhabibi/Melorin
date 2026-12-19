# 21. Reseller API: operation catalog and tenant-boundary requirements

## Scope and evidence

This catalog is extracted from the reseller route-family modules and the versioned public API router. The regular reseller routes are composed into the reseller router; the public API is mounted separately under `/reseller-api/v1`. The application adds its global API prefix. All paths below are router-local; confirm final paths from the imported FastAPI app before publishing an external API reference.

- Extracted operations in this selected catalog: **65**.
- This catalog covers the listed reseller families, not every admin-side reseller management operation (see document 20).

## Route inventory

### Accounts and renewals

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/reseller/accounts` | `store_accounts` |
| GET | `/stores/{store_id}/reseller/accounts/summary` | `store_accounts_summary` |
| GET | `/stores/{store_id}/reseller/accounts/{account_id}` | `store_account` |
| POST | `/stores/{store_id}/reseller/accounts/{account_id}/refresh` | `store_account_refresh` |
| GET | `/stores/{store_id}/reseller/accounts/{account_id}/renewal` | `store_account_renewal` |
| POST | `/stores/{store_id}/reseller/accounts/{account_id}/renew` | `store_account_renew` |
| GET | `/stores/{store_id}/reseller/accounts/{account_id}/qr.png` | `store_account_qr` |

### Applications

| Method | Router-local path | Handler |
|---|---|---|
| POST | `/reseller/applications` | `apply` |
| GET | `/reseller/applications` | `my_applications` |
| POST | `/reseller/applications/{application_id}/cancel` | `cancel_application` |
| POST | `/reseller/applications/{application_id}/details` | `submit_details` |
| GET | `/reseller/applications/{application_id}/verification` | `verification_status` |
| POST | `/reseller/applications/{application_id}/verify-now` | `verify_now` |

### Broadcasts

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/reseller/broadcasts` | `broadcasts` |
| POST | `/stores/{store_id}/reseller/broadcasts` | `send_broadcast` |

### API credentials

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/reseller/api-credentials` | `list_credentials` |
| POST | `/stores/{store_id}/reseller/api-credentials` | `create_credential` |
| POST | `/stores/{store_id}/reseller/api-credentials/{cred_id}/{action}` | `credential_action` |

### Customers and panel profile

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/reseller/customers` | `customers` |
| POST | `/stores/{store_id}/reseller/customers/{customer_id}/wallet` | `adjust_customer_wallet` |
| GET | `/stores/{store_id}/reseller/panel-admin` | `my_panel_admins` |
| GET | `/stores/{store_id}/reseller/panel-admin/change-requests` | `my_requests` |
| POST | `/stores/{store_id}/reseller/panel-admin/change-requests` | `request_change` |
| POST | `/stores/{store_id}/reseller/panel-admin/change-requests/{request_id}/cancel` | `cancel_request` |

### Pricing

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/reseller/bundles` | `reseller_bundles` |
| PUT | `/stores/{store_id}/reseller/bundles/{bundle_id}` | `toggle_reseller_bundle` |
| GET | `/stores/{store_id}/reseller/prices` | `reseller_prices` |
| PUT | `/stores/{store_id}/reseller/prices/{product_id}` | `set_reseller_price` |
| PUT | `/stores/{store_id}/reseller/bundles/{bundle_id}/prices/{product_id}` | `set_reseller_bundle_price` |
| POST | `/stores/{store_id}/reseller/prices/batch` | `set_reseller_prices_batch` |

### Payments and receipts

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/reseller/payment-config` | `get_payment_config` |
| PUT | `/stores/{store_id}/reseller/payment-config/{provider}` | `put_payment_config` |
| GET | `/stores/{store_id}/reseller/payments` | `store_payments` |
| POST | `/stores/{store_id}/reseller/payments/{payment_id}/review` | `review_store_payment` |
| GET | `/stores/{store_id}/reseller/bank-sms` | `reseller_bank_sms_overview` |
| PUT | `/stores/{store_id}/reseller/bank-sms/source` | `reseller_bank_sms_save_source` |
| POST | `/stores/{store_id}/reseller/bank-sms/token` | `reseller_bank_sms_rotate_token` |
| POST | `/stores/{store_id}/reseller/bank-sms/reconcile` | `reseller_bank_sms_reconcile` |
| POST | `/stores/{store_id}/reseller/bank-sms/{sms_id}/link` | `reseller_bank_sms_link` |
| POST | `/stores/{store_id}/reseller/bank-sms/{sms_id}/ignore` | `reseller_bank_sms_ignore` |
| GET | `/stores/{store_id}/reseller/receipt-review` | `reseller_receipt_review_queue` |
| PUT | `/stores/{store_id}/reseller/receipt-review/settings` | `reseller_receipt_review_settings` |
| POST | `/stores/{store_id}/reseller/receipt-review/{payment_id}` | `reseller_receipt_review_resolve` |
| GET | `/stores/{store_id}/reseller/receipt-duplicates/settings` | `reseller_receipt_dup_settings` |
| PUT | `/stores/{store_id}/reseller/receipt-duplicates/settings` | `reseller_receipt_dup_save_settings` |
| GET | `/stores/{store_id}/reseller/payments/{payment_id}/receipt-duplicates` | `reseller_payment_receipt_duplicates` |

### Store profile and reports

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/reseller/profile` | `profile` |
| PATCH | `/stores/{store_id}/reseller/branding` | `branding` |
| GET | `/stores/{store_id}/reseller/reports` | `report` |
| GET | `/stores/{store_id}/reseller/sub-branding` | `sub_branding_get` |
| PUT | `/stores/{store_id}/reseller/sub-branding` | `sub_branding_put` |
| GET | `/stores/{store_id}/reseller/usage-report` | `usage_report` |

### Webhook management

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/reseller/webhooks` | `list_webhooks` |
| POST | `/stores/{store_id}/reseller/webhooks` | `create_webhook` |
| PATCH | `/stores/{store_id}/reseller/webhooks/{endpoint_id}` | `patch_webhook` |
| POST | `/stores/{store_id}/reseller/webhooks/{endpoint_id}/rotate-secret` | `rotate_webhook_secret` |
| DELETE | `/stores/{store_id}/reseller/webhooks/{endpoint_id}` | `delete_webhook` |
| GET | `/stores/{store_id}/reseller/webhooks/{endpoint_id}/deliveries` | `webhook_deliveries` |
| POST | `/stores/{store_id}/reseller/webhooks/{endpoint_id}/deliveries/{delivery_id}/redeliver` | `redeliver` |
| POST | `/stores/{store_id}/reseller/webhooks/{endpoint_id}/test` | `test_webhook` |

### Versioned public reseller API

| Method | Router-local path | Handler |
|---|---|---|
| GET | `/stores/{store_id}/catalog` | `api_catalog` |
| GET | `/stores/{store_id}/customers` | `api_customers` |
| GET | `/stores/{store_id}/orders` | `api_orders` |
| POST | `/stores/{store_id}/customers/{customer_id}/wallet` | `api_customer_wallet` |
| GET | `/stores/{store_id}/reports` | `api_reports` |

## Tenant and ownership requirements

### Store context

- Resolve the path `store_id` to an active store and require an active owner/reseller membership for the authenticated principal before reading or mutating store-scoped data.
- A request scoped to one reseller store must never read another store's customer, account, payment, price, panel profile, webhook, or broadcast data.
- Use one canonical StoreScope/OwnerCtx contract across every route family. Avoid each router independently resolving owner identity and store membership.
- Return not-found semantics for inaccessible child resources where revealing their existence would enable cross-tenant enumeration.

### Customer and account visibility

- Account lists and account search must have explicitly documented scopes. The current account handler documents list results as the reseller's own accounts and search as including the reseller's own customers' accounts; preserve this distinction intentionally or normalize it as a product decision.
- Customer wallet adjustment must identify the customer within the same reseller store, enforce amount/currency/limit invariants, and produce balanced ledger postings plus audit trail.
- Live panel refresh must be rate-limited and must not expose provider credentials or unrelated panel data.
- QR/subscription links are sensitive bearer-like data: return private no-store responses and avoid analytics/logging of the link itself.

### Pricing and bundles

- Validate reseller price against product base price, currency, configured floor/ceiling, and store policy.
- Batch pricing must be atomic or return per-item outcomes with clear partial-success semantics; never silently apply only part of a request.
- Bundle eligibility, reseller enablement, and product membership must be checked at the same store scope used for the price mutation.
- Historical order lines must snapshot the effective price and product description so future pricing changes do not rewrite history.

### Payment operations

- Payment configuration secrets must be encrypted at rest and write-only in read APIs.
- Receipt review must be a state machine with reviewer, decision, reason, timestamp, and idempotent resolution.
- Bank SMS ingestion must authenticate source, deduplicate provider messages, preserve raw evidence securely, and prevent the same SMS from crediting multiple payments.
- Reconciliation must distinguish unmatched, matched, ignored, duplicate, and conflict states; linking an SMS must not directly bypass the payment/ledger state machine.
- Payment review and refund must obey the same Finance invariants as Admin operations.

### API credentials and webhooks

- Public API credentials must be stored as hashes or verifiable derived secrets, displayed only once, scoped to store and explicit capabilities, revocable, expirable, and rotatable.
- Every public API operation must authenticate credential scope before resolving resource IDs; support per-credential rate limits and audit attribution.
- The public API must use explicit versioning and stable error schemas; breaking changes require a new version or a documented compatibility window.
- Webhook secrets must be write-only, rotatable, and scoped to one endpoint. Sign payloads with timestamped signatures and enforce replay windows.
- Delivery records must capture attempt count, response class, next retry, terminal status, and safe error metadata. Redelivery must be idempotent and authorized.
- Webhook test endpoints must use synthetic payloads and must not leak customer or financial production data.

### Broadcasts, profile and reporting

- Broadcast recipient selection must be store-scoped, deduplicated, bounded by daily quota, and auditable; provider delivery must occur asynchronously.
- Branding and sub-branding values must be sanitized and constrained to an allowlist; never allow arbitrary script injection or unsafe external asset references.
- Reports must define timezone, currency, date-boundary semantics, and whether values are live or eventually consistent.

## Acceptance scenarios

- A reseller cannot access an account, payment, customer, or webhook by substituting another store's `store_id`.
- A customer wallet adjustment creates exactly one balanced ledger transaction and is rejected if the customer is outside the reseller's store.
- Replaying an account-renewal idempotency key cannot create a second order or debit.
- An API credential with read-only scope cannot call wallet mutation; a revoked credential fails immediately.
- A webhook signature with an expired timestamp or invalid secret is rejected; redelivery creates a new attempt but not a duplicate business event.
- Replaying one bank SMS cannot create a second payment match or wallet credit.
- A batch price update either commits fully or reports every rejected item without hiding partial changes.
- Broadcasts cannot target customers from sibling reseller stores.

## Remaining work

1. Extract exact OwnerCtx and public API credential dependency trees and verify every operation applies them.
2. Extract Pydantic request/response schemas, query constraints, status codes, headers, idempotency behavior, and error mapping.
3. Trace renewal, customer wallet adjustment, receipt review, SMS reconciliation, webhook delivery, and public API commands into Finance/Application services.
4. Verify store isolation using adversarial cross-tenant tests for every route family.
5. Confirm the final route paths and OpenAPI schemas from the imported FastAPI app.
