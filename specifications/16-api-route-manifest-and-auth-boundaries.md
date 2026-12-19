# API Route Manifest and Authentication Boundaries

**Baseline:** branch `spec/code-derived-requirements`, source tree at commit `5db36f615d4c69807a1778e25bcd846f5e42d0c1`.  
**Evidence:** `apps/api/melorin/app.py`, router composition modules and route-family source files.  
**Status:** source-derived route manifest, not generated OpenAPI. The route strings below are router-local paths; the application mounts them under `/api/v1`. Router prefix composition is called out where applicable.

## 1. Global mounting and API behavior

The FastAPI application is created in `melorin/app.py`. It:
- sets title from configuration and version from package version;
- enables Swagger, ReDoc and `/openapi.json` only when `settings.is_dev`;
- installs correlation middleware, CORS, security headers and the shared application error handlers;
- mounts auth, Telegram web/OIDC, account linking, notifications, catalog, wallet, payments, orders, VPN accounts/tools, panel webhooks, reseller routes/API, reports, referral, loyalty, tickets, admin, button styles and Event Center routers below `/api/v1`;
- exposes `/health/live`, `/health/ready`, `/health`; `/healthz` is hidden from OpenAPI; `/metrics` is also hidden and requires a bearer token outside development.

**Important:** this manifest lists routes at router-local paths. To compute public paths, prepend `/api/v1` and preserve any prefix declared by that router (for example `/admin`, `/auth`, `/me`, `/reseller` where present). Do not mechanically add an extra `/admin` or `/reseller` prefix to families whose own routes already include it.

## 2. Identity and session route families

The identity composition root exports two routers: `auth` (sign-in) and `me` (account). It also imports registration modules for admin invites and Google redirect flow. Account-linking is a separate router mounted independently.

The source family map is:
- `identity/routes/sign_in.py`: email code, password, Google, Telegram, web hand-off, refresh and logout.
- `identity/routes/google_redirect.py`: Google start/callback/pending/confirm/cancel.
- `identity/routes/admin_invite.py`: admin invite flow.
- `identity/routes/account.py`: profile, stores, account security and TOTP.
- `identity/account_linking/router.py`: profile, linked identities, link operations/history, Telegram/Google/email linking, reauthentication, unlinking and account consolidation.

Exact operation-by-operation paths, request/response models and cookie semantics for these subrouters remain **PENDING SOURCE EXTRACTION**; do not infer them from this family summary.

## 3. Customer commerce, finance and account routes

Paths below are router-local, all mounted under `/api/v1`.

### Orders (`modules/orders/router.py`)
| Method | Path | Response / behavior |
|---|---|---|
| POST | `/stores/{store_id}/orders` | 201, `OrderOut`; requires Idempotency-Key |
| POST | `/stores/{store_id}/test-account` | 201, `OrderOut` |
| GET | `/stores/{store_id}/orders` | caller's own store-scoped orders |
| GET | `/stores/{store_id}/orders/{order_id}` | caller's own store-scoped order |
| POST | `/stores/{store_id}/vpn-accounts/{account_id}/return` | account return; rule/response detail in workflow spec |

### Payments (`modules/payments/router.py`)
| Method | Path | Notes |
|---|---|---|
| POST | `/stores/{store_id}/wallet/topups` | TopupRequest -> PaymentOut; Idempotency-Key |
| GET | `/stores/{store_id}/payments` | own store-scoped payments |
| GET | `/stores/{store_id}/payments/{payment_id}` | own store-scoped payment |
| POST | `/stores/{store_id}/payments/{payment_id}/receipt` | multipart receipt upload; 6/min rate limit |
| POST | `/payments/bank-sms/{store_id}` | token-authenticated SMS webhook; 120/min |
| GET | `/payments/callbacks/{provider}` | provider callback; operationId payment_callback_get |
| POST | `/payments/callbacks/{provider}` | provider callback; operationId payment_callback_post |

### Wallet (`modules/wallet/router.py`)
The router is mounted with the `/stores/{store_id}/wallet` prefix:
- GET `/stores/{store_id}/wallet`: WalletOut.
- GET `/stores/{store_id}/wallet/transactions`: Page[LedgerEntryOut], PageParams dependency.

### Catalog (`modules/catalog/router.py`)
- GET `/stores/main`
- GET `/stores/by-slug/{slug}`
- GET `/stores/by-domain/{domain}`
- GET `/stores/{store_id}`
- GET `/stores/{store_id}/catalog`
- GET `/stores/{store_id}/bundles`
- GET `/stores/{store_id}/bundles/{bundle_id}/packages`
- GET `/stores/{store_id}/accounts/{account_id}/renewal`
- GET `/stores/{store_id}/accounts/{account_id}/renewal-packages`
- POST `/stores/{store_id}/checkout/quote`
- Additional coupon validation and renewal/quote routes require the remaining router body to be included in the generated manifest.

### VPN accounts (`modules/vpn_accounts/router.py`)
- GET account collection, summary and return rules;
- POST account refresh;
- GET account detail;
- GET account QR PNG.
Exact mounted prefix and operation IDs must be confirmed from the router declaration before client generation.

### VPN tools (`modules/vpn_accounts/tools_router.py`)
A role factory generates parallel customer/owner tool routes:
- GET tool matrix, usage, devices, presence, connections;
- DELETE one device;
- POST reset devices, rotate subscription, suspend, resume, adjust account.
The actual path prefix is dynamically interpolated from role configuration; extract the router object after module import to obtain the final path list. This dynamic family is not safe to enumerate by static string guessing.

### Notifications, tickets, loyalty and referral
- Notifications: GET list, POST read-all, POST `/{notification_id}/read`.
- Tickets: attachment upload, create/list/detail/update, message list/create/edit and attachment retrieval. Customer routes use CurrentAuth/StoreCtx as appropriate; message visibility excludes internal notes for customers.
- Loyalty: customer summary/history/redeem/redemptions; management program/tiers/rewards/summary/adjust routes.
- Referral: customer referral summary, `/me/referrals`, owner rule management/summary and admin rule/summary routes.

## 4. Reseller API route families

The reseller composition root attaches family routers directly; routes below are already store-qualified and generally include `/stores/{store_id}/reseller`. Owner operations use `OwnerCtx`.

### Applications
- POST/GET `/reseller/applications`
- POST `/reseller/applications/{application_id}/cancel`
- POST `/reseller/applications/{application_id}/details`
- GET `/reseller/applications/{application_id}/verification`
- POST `/reseller/applications/{application_id}/verify-now`

### Store profile, pricing, customers, accounts
- GET `/stores/{store_id}/reseller/profile`; PATCH branding; GET reports; GET/PUT sub-branding.
- GET bundles/prices; PUT bundle enablement, product prices and bundle-product prices; POST batch price update.
- GET customer list; POST customer wallet adjustment.
- GET accounts/summary/detail/renewal/QR; POST account refresh/renew.
- GET panel-admins and change requests; POST change request and cancel request.

### Payments, bank SMS and receipt review
- GET/PUT payment configuration; GET payments; POST payment review.
- GET/PUT bank-SMS source; POST token rotation, reconcile, link and ignore.
- GET receipt review queue; PUT review settings; POST review resolution.
- GET/PUT receipt duplicate policy; GET payment receipt duplicate details.

### Credentials, usage, broadcasts and webhooks
- GET/POST API credentials; POST credential action (action is a path parameter and must be allow-listed).
- GET usage report.
- GET/POST broadcasts.
- GET/POST/PATCH/DELETE webhook endpoints; POST rotate-secret, redeliver and test; GET delivery history.
- Webhook creation and rotation return plaintext secrets once; rotation keeps the previous secret valid for a 24-hour overlap according to the route implementation.

### Reseller public API (`api_router`)
- GET `/stores/{store_id}/catalog` — `catalog:read`
- GET `/stores/{store_id}/customers` — `customers:read`
- GET `/stores/{store_id}/orders` — `orders:read`
- POST `/stores/{store_id}/customers/{customer_id}/wallet` — write scope to be confirmed in source
- GET `/stores/{store_id}/reports` — `reports:read`

## 5. Admin route families

The admin composition root attaches route families directly; most operations explicitly depend on `AdminUser`. The table lists family coverage, not a permission matrix.

| Family | Route coverage evidenced in source |
|---|---|
| Admin accounts | `/me`, roles, admins list/invite/patch/reset-access/revoke-sessions/delete |
| Overview | bot-store-bindings, health, dashboard, backup status |
| Products | products CRUD and store-specific availability |
| Bundles | bundles CRUD, bundle products, store assignment, unassigned products |
| Panels/servers | panels and servers CRUD/state/health |
| Panel admins | list/sync/profile/credentials/reset-password and change-request review |
| Capacity/targets/templates | panel capacity/refresh, targets, create servers from targets, templates create/link/sync/enable/disable |
| Panel reconciliation | nodes, reconcile, issue list/summary/action |
| Panel orphans | list, ignore, manual, assign, reopen |
| Panel events | event status/connect/disconnect/list/process/retry-failed |
| Panel monitoring | metrics, settings drift, lifecycle policy, backups, store-role and service-access operations |
| Panel operations | infra/node/core operations, toggles, subscription check, bulk-operation preview/list/detail/confirm/cancel/resume |
| Payments | destinations, payments/receipt/review/reconcile/refund, bank-SMS source/token/reconcile/link/ignore, receipt review and duplicate settings |
| Orders | list, retry, manual review, refund, attach account |
| Directory | users, stores, reseller prices, main store rename, VPN account list |
| Resellers | list/detail/edit, bot token set/clear/verify, application review and API toggle |
| Identity | trusted-device management, identity persons/accounts/links/conflicts, consolidations and review queue |
| Tickets/manual tasks | ticket list/detail/update, attachments/messages, manual-task list/done/reopen |
| Broadcasts | audiences, history, send |
| Settings/governance | feature flags, settings, audit, Telegram channel join and button styles |
| Store VPN notices | notice settings/texts/digest get/update/reset |
| Reports/referral | admin reporting and referral rules/summaries |
| Integrations | backup S3, SMTP, Google login, OCR, Telegram login/diagnostics and admin access integration settings |

A full exact path list for every admin family should be generated from the assembled `admin_router.routes`, not maintained manually from the above family names.

## 6. Public/internal endpoints and security notes

- Health liveness is public; readiness reveals details only in development or when the health token is correct.
- Metrics is hidden from OpenAPI and requires bearer token outside development.
- Panel webhook route `/webhooks/pasarguard/{panel_id}` is hidden from OpenAPI.
- Telegram Web sessions, bot endpoints and OIDC start/callback have route-specific rate limits and cookie/no-store behavior.
- Internal reseller bot routes are mounted separately from customer and owner routes.
- UI visibility is not authorization. Every operation must have a server-side permission and store-scope assertion.

## 7. Contract generation requirement

The canonical route registry MUST be produced from the fully imported FastAPI application in the target runtime:
- method, full path, name, operation_id, tags, include_in_schema;
- request body media type/schema and parameter schemas;
- response schema/status codes and documented error responses;
- dependency tree and effective authentication/authorization requirement;
- rate-limit key/window/limit, idempotency requirement and StoreScope/OwnerCtx scope;
- source module and function symbol.

Commit generated OpenAPI JSON and a normalized route registry. CI MUST fail if either changes without an updated reviewed artifact. Routes hidden from OpenAPI MUST still be included in the normalized internal route registry with an explicit reason.
