# API Route Inventory and Contract Requirements

> Source-derived inventory from `apps/api/melorin/app.py` and router modules at branch `spec/code-derived-requirements`. All listed application routes are mounted below `/api/v1` unless explicitly marked otherwise. Paths are route templates, not a complete OpenAPI schema. Request/response fields, status codes, security dependencies and error catalogs must be extracted endpoint-by-endpoint in the next pass.

## 1. API-wide contract

- **MEL-API-001:** Every operation MUST have a stable, unique OpenAPI operationId.
- **MEL-API-002:** Every operation MUST declare authentication mode, actor type, store scope, permission, rate limit and audit requirement.
- **MEL-API-003:** Every mutation that can create a financial, provisioning, identity or notification side effect MUST accept or derive a stable idempotency key.
- **MEL-API-004:** Every list endpoint MUST have bounded pagination, deterministic ordering and documented filters.
- **MEL-API-005:** Every path identifier MUST be checked against the authenticated actor's authorized scope; opaque UUIDs are not authorization.
- **MEL-API-006:** Response schemas MUST exclude password hashes, token hashes, encrypted secrets, provider credentials and internal risk signals.
- **MEL-API-007:** Errors MUST use stable machine-readable codes and a consistent envelope; clients must not parse free-form messages.
- **MEL-API-008:** Financial amounts MUST include currency and use integer minor/base units with a documented currency exponent.
- **MEL-API-009:** Date/time values MUST be ISO-8601 with timezone; filtering semantics are UTC instants with explicit store-local display timezone.
- **MEL-API-010:** OpenAPI and generated client schemas MUST be checked for drift in CI.

## 2. Authentication and identity

Router mount: `/auth`, plus identity/account-linking routes mounted by app composition.

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/email/request-code` | Request email login code |
| POST | `/auth/email/verify-code` | Verify code and issue token pair |
| POST | `/auth/password/login` | Password login |
| GET | `/auth/google/config` | Public Google sign-in configuration |
| GET | `/auth/google/nonce` | Nonce bootstrap |
| POST | `/auth/google` | Google token sign-in |
| POST | `/auth/telegram/webapp` | Telegram WebApp sign-in |
| POST | `/auth/telegram/bot` | Telegram bot sign-in |
| POST | `/auth/telegram/link` | Telegram link sign-in |
| POST | `/auth/web-handoff/redeem` | Redeem web handoff |
| POST | `/auth/refresh` | Refresh session |
| POST | `/auth/logout` | Revoke session |
| GET | `/me` | Current user profile |
| GET | `/linked-accounts` | List linked identities |
| GET | `/link-operations` | Link operation history/status |
| GET | `/history` | Identity history |
| POST | `/link/telegram/start` | Start Telegram link |
| POST | `/link/google` | Link Google identity |
| POST | `/link/email/start` | Start email link |
| POST | `/link/email/confirm` | Confirm email link |
| POST | `/link/confirm` | Confirm link operation |
| POST | `/link/reject` | Reject link operation |
| GET | `/reauth` | Reauthentication options |
| POST | `/reauth/email/start` | Start email reauthentication |
| POST | `/reauth/telegram/start` | Start Telegram reauthentication |
| POST | `/unlink` | Unlink provider identity |
| POST | `/consolidation` | Request account consolidation |
| GET | `/consolidation-status` | Consolidation status |

## 3. Catalog, checkout and orders

| Method | Path | Purpose |
|---|---|---|
| GET | `/stores/main` | Main store lookup |
| GET | `/stores/by-slug/{slug}` | Resolve store by slug |
| GET | `/stores/by-domain/{domain}` | Resolve store by domain |
| GET | `/stores/{store_id}` | Store details |
| GET | `/stores/{store_id}/catalog` | Store catalog |
| GET | `/stores/{store_id}/bundles` | Store bundles |
| GET | `/stores/{store_id}/bundles/{bundle_id}/packages` | Bundle packages |
| GET | `/stores/{store_id}/accounts/{account_id}/renewal` | Renewal quote/context |
| GET | `/stores/{store_id}/accounts/{account_id}/renewal-packages` | Renewal package choices |
| POST | `/stores/{store_id}/checkout/quote` | Calculate checkout quote |
| POST | `/stores/{store_id}/coupons/validate` | Validate coupon |
| GET | `/stores/{store_id}/coupons` | List store coupons |
| POST | `/stores/{store_id}/coupons` | Create coupon |
| PATCH | `/stores/{store_id}/coupons/{coupon_id}` | Update coupon |
| GET | `/stores/{store_id}/coupons/redemptions` | Coupon redemptions |
| POST | `/stores/{store_id}/orders` | Create order |
| POST | `/stores/{store_id}/test-account` | Request test account |
| GET | `/stores/{store_id}/orders` | List customer orders |
| GET | `/stores/{store_id}/orders/{order_id}` | Read order |
| POST | `/stores/{store_id}/vpn-accounts/{account_id}/return` | Return/refund eligible account |

## 4. Wallet and payments

| Method | Path | Purpose |
|---|---|---|
| GET | `/stores/{store_id}/wallet` | Wallet summary |
| GET | `/stores/{store_id}/wallet/transactions` | Paginated ledger history |
| POST | `/stores/{store_id}/wallet/topups` | Create top-up payment |
| GET | `/stores/{store_id}/payments` | List user's payments |
| GET | `/stores/{store_id}/payments/{payment_id}` | Read payment |
| POST | `/stores/{store_id}/payments/{payment_id}/receipt` | Receipt upload (confirm exact path/body in OpenAPI) |
| POST | `/payments/bank-sms/{store_id}` | Bank SMS inbound webhook |
| GET | `/payments/callbacks/{provider}` | Gateway callback GET |
| POST | `/payments/callbacks/{provider}` | Gateway callback POST |

## 5. VPN account operations

Router prefix: `/stores/{store_id}/vpn-accounts`.

| Method | Path suffix | Purpose |
|---|---|---|
| GET | `/` | List accounts |
| GET | `/summary` | Account summary |
| GET | `/return-rules` | Return policy |
| POST | `/{account_id}/refresh` | Refresh provider state |
| GET | `/{account_id}` | Account details |
| GET | `/{account_id}/qr.png` | QR image |
| GET | `/{account_id}/tools` | Available account tools |
| GET | `/{account_id}/tools/usage` | Usage |
| GET | `/{account_id}/tools/devices` | Devices |
| DELETE | `/{account_id}/tools/devices/{hwid}` | Remove device |
| POST | `/{account_id}/tools/devices/reset` | Reset devices |
| POST | `/{account_id}/tools/rotate-subscription` | Rotate subscription |
| GET | `/{account_id}/tools/presence` | Presence |
| POST | `/{account_id}/tools/suspend` | Suspend account |
| POST | `/{account_id}/tools/resume` | Resume account |
| GET | `/{account_id}/tools/connections` | Connections, where provider supports it |
| POST | `/{account_id}/tools/adjust` | Adjust account, privileged path |

The tools router dynamically registers role-specific routes. The final API specification MUST document the concrete prefixes and role policy rather than treating the pseudo suffixes above as literal paths.

## 6. Reseller APIs

| Method | Path | Purpose |
|---|---|---|
| POST | `/reseller/applications` | Submit application |
| GET | `/reseller/applications` | List applicant's applications |
| POST | `/reseller/applications/{application_id}/cancel` | Cancel application |
| POST | `/reseller/applications/{application_id}/details` | Supply requested details |
| GET | `/reseller/applications/{application_id}/verification` | Domain/bot verification status |
| POST | `/reseller/applications/{application_id}/verify-now` | Trigger verification |
| GET | `/stores/{store_id}/reseller/accounts` | Owner account list |
| GET | `/stores/{store_id}/reseller/accounts/summary` | Owner account summary |
| GET | `/stores/{store_id}/reseller/accounts/{account_id}` | Owner account detail |
| POST | `/stores/{store_id}/reseller/accounts/{account_id}/refresh` | Refresh account |
| GET | `/stores/{store_id}/reseller/accounts/{account_id}/renewal` | Renewal context |
| POST | `/stores/{store_id}/reseller/accounts/{account_id}/renew` | Renew account |
| GET/POST | `/stores/{store_id}/reseller/broadcasts` | List/create broadcast |
| GET/POST | `/stores/{store_id}/reseller/api-credentials` | List/create API credentials |
| POST | `/stores/{store_id}/reseller/api-credentials/{cred_id}/{action}` | Credential lifecycle action |
| GET | `/stores/{store_id}/reseller/customers` | Customer list |
| POST | `/stores/{store_id}/reseller/customers/{customer_id}/wallet` | Owner wallet adjustment |
| GET | `/stores/{store_id}/reseller/bundles` | Reseller bundle view |
| PUT | `/stores/{store_id}/reseller/bundles/{bundle_id}` | Bundle availability |
| GET | `/stores/{store_id}/reseller/prices` | Product prices |
| PUT | `/stores/{store_id}/reseller/prices/{product_id}` | Set product price |
| PUT | `/stores/{store_id}/reseller/bundles/{bundle_id}/prices/{product_id}` | Set bundle price |
| POST | `/stores/{store_id}/reseller/prices/batch` | Batch price update |
| GET | `/stores/{store_id}/reseller/payment-config` | Payment configuration |
| PUT | `/stores/{store_id}/reseller/payment-config/{provider}` | Update provider config |
| GET | `/stores/{store_id}/reseller/payments` | Payment list |
| POST | `/stores/{store_id}/reseller/payments/{payment_id}/review` | Review payment |
| GET/PUT/POST | `/stores/{store_id}/reseller/bank-sms/*` | Bank SMS source/token/reconcile/link/ignore |
| GET/PUT/POST | `/stores/{store_id}/reseller/receipt-review/*` | Receipt review settings/actions |
| GET/PUT | `/stores/{store_id}/reseller/receipt-duplicates/settings` | Duplicate receipt policy |
| GET/PATCH | `/stores/{store_id}/reseller/profile`, `/branding` | Store profile and branding |
| GET/PUT | `/stores/{store_id}/reseller/sub-branding` | Sub-branding |
| GET | `/stores/{store_id}/reseller/reports` | Store report |
| GET | `/stores/{store_id}/reseller/usage-report` | Usage report |
| GET/POST/PATCH/DELETE | `/stores/{store_id}/reseller/webhooks/*` | Webhook endpoint lifecycle |
| GET/POST | `/stores/{store_id}/catalog`, `/customers`, `/orders`, `/reports` | Scoped reseller API |
| POST | `/stores/{store_id}/customers/{customer_id}/wallet` | Reseller API wallet action |

## 7. Other customer modules

| Module | Methods and route templates |
|---|---|
| Notifications | GET `/notifications`; POST `/notifications/read-all`; POST `/notifications/{notification_id}/read` |
| Tickets | POST `/stores/{store_id}/tickets/attachments`; POST/GET `/stores/{store_id}/tickets`; GET/PATCH `/tickets/{ticket_id}`; GET/POST `/tickets/{ticket_id}/messages`; GET `/tickets/{ticket_id}/messages/{message_id}/attachment`; PATCH `/tickets/{ticket_id}/messages/{message_id}` |
| Loyalty | GET `/stores/{store_id}/loyalty`, `/history`, `/redemptions`; POST `/loyalty/rewards/{reward_id}/redeem`; GET/PUT `/loyalty/manage/program`; PUT `/loyalty/manage/tiers`; GET/POST/PUT `/loyalty/manage/rewards`; GET `/loyalty/manage/summary`; POST `/loyalty/manage/adjust` |
| Referral | GET `/stores/{store_id}/referral`; GET `/me/referrals`; GET/PUT `/stores/{store_id}/referral-rules`; GET `/stores/{store_id}/referrals/summary`; GET/PUT `/admin/referral-rules`; GET `/admin/stores/{store_id}/referrals/summary` |
| Reports | GET `/stores/{store_id}/sales`; GET `/payments`; admin GET `/reports/summary`, `/reports/timeseries`, `/reports/analytics`, `/reports/analytics.csv`, `/reports/orders.csv` |

## 8. Admin control plane

The admin router is mounted at `/admin`. The following paths are relative to that prefix.

- **Team/access:** GET `/me`, `/admins/roles`, `/admins`; POST `/admins`, `/admins/{admin_id}/reset-access`, `/admins/{admin_id}/revoke-sessions`; PATCH `/admins/{admin_id}`; DELETE `/admins/{admin_id}`.
- **Dashboard/health:** GET `/health`, `/dashboard`, `/operations/backups`, `/bot-store-bindings`; POST `/bot-store-bindings`.
- **Catalog:** GET/POST `/products`; PATCH/DELETE `/products/{product_id}`; GET/POST `/products/{product_id}/availability`; GET/POST/PATCH/DELETE `/bundles/*`; GET/PUT/DELETE `/bundles/{bundle_id}/products/{product_id}`; GET `/bundle-products/unassigned`; PUT/DELETE `/bundles/{bundle_id}/stores/{store_id}`; GET/POST/PATCH `/coupons/*`.
- **Directory:** GET `/users`, `/stores`, `/vpn-accounts`, `/stores/{store_id}/reseller-prices`; PATCH `/stores/main`.
- **Orders:** GET `/orders`; POST `/orders/{order_id}/retry`, `/manual-review`, `/refund`, `/attach-account`.
- **Payments:** GET `/payment-destinations`, `/payments`, `/payments/{payment_id}/receipt`, `/payments/{payment_id}/receipt-duplicates`; PUT `/payment-destinations/{provider}`; POST `/payments/{payment_id}/review`, `/reconcile-create`, `/refund`; bank-SMS and receipt-review routes under `/stores/{store_id}`.
- **Panels/servers:** POST/GET `/panels`; PATCH `/panels/{panel_id}`; POST `/panels/{panel_id}/state`, `/health`; DELETE `/panels/{panel_id}`; GET/POST `/servers`; PATCH/POST/DELETE `/servers/{server_id}`.
- **Panel operations:** GET `/panels/{panel_id}/ops`, `/ops/infra`; POST node action, core restart, family toggle; subscription check; bulk operation preview/list/detail/confirm/cancel/resume; store admin refresh/edit; reseller suspend policy.
- **Panel governance:** panel admins, panel admin requests, panel events connect/disconnect/process/retry; metrics; settings drift; lifecycle policy; panel backups; service-access keys/provision/rotate; store role apply/revert; sub-branding apply/revert.
- **Reconciliation:** GET panel nodes, reconciliation issues and summary; POST reconcile and issue action; GET panel orphans; POST orphan ignore/manual/assign/reopen.
- **Targets/templates/capacity:** GET targets; POST servers from targets; GET/POST templates; link/sync/enable/disable/delete templates; GET/POST capacity.
- **Resellers:** GET `/reseller-applications`, `/resellers`, `/resellers/{store_id}`; POST application review/verify-bot and reseller bot verification; PATCH reseller; PUT/DELETE bot token; PUT reseller API.
- **Identity governance:** trusted-device list/summary/revoke; identity persons, links, conflicts, consolidations; identity-link review dismiss/reopen; consolidation approve/review.
- **Support/communications:** ticket list/detail/update/attachments/messages; broadcasts audience/list/create; manual tasks list/done/reopen; Telegram channel join config/check; button style config/preview.
- **Settings/audit:** GET/PUT feature flags; GET/PUT settings; GET audit.
- **Store VPN notices:** GET/PUT notice settings/texts; PUT digest; DELETE notice settings.

## 9. Infrastructure and hidden routes

- Health: `GET /health/live`, `GET /healthz` (hidden), `GET /health/ready`, `GET /health`.
- `GET /openapi-version` and `GET /metrics` are hidden from OpenAPI; metrics exposure requires a deployment-specific network/auth policy.
- Panel webhook: `POST /webhooks/pasarguard/{panel_id}`, hidden from OpenAPI.
- Payment callback and bank-SMS inbound routes are externally reachable integration surfaces and need independent authentication/signature/replay policies.

## 10. Required next extraction

This inventory is not yet a complete API reference. For each operation, generate a row containing: operationId, full path, method, tags, summary, request schema, response schema, status codes, auth dependency, permission area, StoreScope rule, rate limit, idempotency, audit action, side effects, outbox topic, error codes, source symbol and test references. The generated OpenAPI document should be the machine-readable source of truth.
