# Product Requirements — Melorin

**Code baseline:** `main` @ `d35107cf` (inspected 2026-12-02/03) · **Document status:** corrected and completed revision of the code-derived product requirements.  
**Normative language:** MUST / MUST NOT / SHOULD / MAY.  
**Evidence tags used in this document** (same meaning as in `README.md` and `srs/README.md`):

| Tag | Meaning |
|---|---|
| `[IMPL]` | Implemented — direct evidence in code (model, service, router, job, domain rule or test) |
| `[PART]` | Partially implemented — a code path exists but a guarantee, edge case or lifecycle step is missing or not uniformly enforced |
| `[TARGET]` | Target requirement for the clean-slate redesign (the product is unreleased and has no users, so breaking changes are allowed) |
| `[OPEN]` | Product-owner decision that cannot be derived from code |

> Reading guide: sections 1–3 define *what the product is and who acts in it*; section 4 defines each capability with its real rules; section 5 lists the business rules; section 6 is the stable, testable requirement table; section 7 gives worked numeric examples taken from the actual formulas; sections 8–10 list gaps, non-functional requirements and open decisions.

## 1. Product boundary

Melorin is a **multi-store digital-service storefront and reseller-management platform** for selling VPN subscriptions that are provisioned on external VPN panels.

Central workflow `[IMPL]`:

1. A customer reaches a store through a **channel** (the store's website or its Telegram bot) and authenticates.
2. The customer browses the store catalog (packages grouped in bundles), asks for a **quote**, and **pays from the wallet of that same store**.
3. A paid order enters a durable provisioning workflow; an account is created on a selected **panel** (3x-ui/Sanaei, PasarGuard, or an upstream reseller bot) and the credentials/subscription link are delivered through the originating channel.
4. Wallets are funded separately by **top-ups** (manual card-to-card receipt review, bank-SMS auto-verification, or an automatic gateway adapter).
5. The platform operator administers stores, resellers, panels, catalog, payments, support and governance; resellers administer only their own store.

**What Melorin is not** (boundaries that keep the model simple):

- It is not a VPN panel: it never terminates VPN traffic; it orchestrates remote panels through adapters.
- It is not a payment gateway: it records and reconciles payments; money movement is external.
- It does not convert currencies implicitly (see BR-08).
- A purchase is never paid directly by a gateway or by a manual transfer: those only **top up the wallet** (see BR-03). `[IMPL]` (`orders/service/create.py` rejects any `payment_method` other than `wallet` with `WALLET_ONLY`.)

This is a code-derived boundary. It does not imply that every capability is production-ready or commercially approved.

## 2. Store topology, channels and vocabulary

### 2.1 Two store kinds `[IMPL]`

| Store kind | Purpose | Pricing | Wallet role |
|---|---|---|---|
| `main` | The platform's own store (exactly one) | Sells at the main price | Revenue account of the platform; its wallets also act as **reseller accounts** |
| `reseller` | A third party's store with its own domain/bot, branding, prices, customers and payment destination | Sells at the reseller's customer price; the reseller pays the **reseller (wholesale) price** to the platform | Customer wallets are per store; the owner's **Main Store wallet** is debited with the wholesale cost and may go negative down to `-debt_limit` |

A store has `status` `active | suspended`. Reseller stores may enable the website (`site_enabled`) and/or Telegram bot (`bot_enabled`); the main store is always served on both. Bot runtime state is reported as `bot_status` `connecting | running | error | stopped | disabled`.

### 2.2 Channels `[IMPL]`

Every request is authenticated through exactly one **channel**, and the channel is bound to one store (`core/channel.py`):

| Channel | How Core proves it | Store binding | Typical caller |
|---|---|---|---|
| `site` | Effective `Host` equals a registered `Store.domain` (or a main-store host); `X-Forwarded-Host` only from a trusted proxy | One store | Customer/store web app |
| `bot` | Runner proves itself with its secret; Core checks the named store (active, bot enabled, runner kind allowed) | One store | Main bot or a reseller bot |
| `admin` | Password+TOTP or Google+TOTP admin login | Platform-wide, never store-bound | Admin web app |
| `api` | Reseller API key (prefix-hashed); no session, no token; the key is bound to one store when created | One store (path `store_id` may only *agree*) | Reseller server-to-server integration |

The binding travels in the access token (`chn`, `sid` claims) and in the refresh-token family, so rotating a session can never move it to another store. A session without a valid binding is refused with `SESSION_UNBOUND`; a token used on another store's path is refused with `CHANNEL_MISMATCH`.

### 2.3 Vocabulary

| Term | Meaning |
|---|---|
| Product / package | A sellable VPN plan (duration, traffic volume or unlimited, currency); a *test* product exists for free trials |
| Bundle | A named group of packages sold together with the panels/targets that serve them (`Bundle`, `BundleMember`, `StoreBundle`, `StoreBundlePrice`) |
| Panel / server / target | An external VPN panel, a server slot on it, and the destination inside it (3x-ui *inbound*, PasarGuard *group* or *template*) |
| Store wallet | Balance of one customer in one store and one currency (`UNIQUE(user_id, store_id, kind, currency)`); a **projection** of ledger entries |
| Reseller cost | Wholesale price owed to the platform for a reseller-store sale |
| Order kind | `purchase`, `renewal`, `test`, `manual` (see 4.3) |
| Event Center | Telegram forum-group destinations (one topic per event family) used for operator notifications |

## 3. Actors and authority

| Actor | Authority evidenced by code |
|---|---|
| Anonymous visitor | Read public store information (`GET /stores/main`, `/stores/by-slug`, `/stores/by-domain`, `/stores/{id}/catalog`, bundles) and begin sign-in flows |
| Customer | Operate only their own data **inside the store of their session**: membership, wallet, top-ups, orders, VPN accounts, tickets, loyalty, referral, identity links |
| Reseller owner | Manage their store: profile, prices, customers, accounts, payment configuration/review, bot, API keys, webhooks, broadcasts, usage |
| Reseller API client | Perform the public reseller API operations scoped to its one store |
| Platform administrator | Admin-channel session (password/Google **and** TOTP); authority limited by **role** (below) |
| Main/reseller Telegram runner | Transport only; business authorization stays in Core |
| Worker | ARQ jobs for outbox delivery, reconciliation, polling and scheduled maintenance |
| External provider | Payment gateway, VPN panel, Telegram, Google OIDC, SMTP, S3-compatible storage, OCR, webhook receiver |

### 3.1 Admin team roles `[IMPL]` (`domain/admin_access.py`)

Roles: `owner`, `manager`, `finance`, `support`, `viewer`. Each role grants an **area** either read (`r`) or read+write (`rw`). Areas: `overview`, `reports`, `orders`, `payments`, `catalog`, `infrastructure`, `resellers`, `customers`, `support`, `audit`, `system`, `admins`, `self`.

- Every admin request path is mapped to an area by an ordered rule table (first match wins). HTTP `GET/HEAD` is read; everything else is write; a few secret-revealing `GET`s are declared as writes.
- A path no rule knows falls into `system` (owner only): a new admin route can be too strict, never too open (**fail closed**).
- An admin whose role list is empty/unknown has no access.
- An admin account may also shop as a customer, but **only in the main store**: a reseller store belongs to a third party, so the platform owner's identity never joins one.

**Authority principle:** clients and runners are untrusted presentation/transport surfaces. Core MUST resolve actor, channel, store and permission on the server. A client-supplied store identifier MUST NOT by itself grant access.

## 4. Product capabilities

### 4.1 Identity and account access

**Implemented** `[IMPL]`

- **Customer sign-in:** email one-time code (code lifetime 10 minutes, at most 5 attempts), Google OIDC, and Telegram (signed login payload verified by hash; 2-minute handoff window; a future-dated `auth_date` is refused, 60 s clock skew tolerated).
- **Admin sign-in:** a separate admin channel with password+TOTP or Google+TOTP; invited admins choose a password under the admin password policy (12–128 characters, common-password list); only users flagged `is_super_admin` can open an admin session.
- **Sessions:** short-lived access token + rotating refresh token, both bound to `(channel, store)`; refresh tokens are stored hashed with family-based rotation.
- **Person graph:** a `Person` groups several `User`/`Identity` records; account linking, link reviews (`IdentityLinkReview`), consolidation operations with evidence/audit, trusted devices and password/identity **re-authentication** gates protect high-risk merges; an automatic link job settles unambiguous matches (an empty shell account is absorbed by the verified one).
- **Membership:** a customer acts in a store only through an *active* `StoreMembership`; blocked members are refused at purchase and at test-account claim.

**Product requirement:** a customer MUST end with one coherent identity per person per store context without cross-store leakage; merging two accounts MUST be explicit, evidenced and auditable.

### 4.2 Storefront and catalog

`[IMPL]`

- Public store lookup by main/slug/domain and a public catalog per store; the catalog exposes only sellable packages for that store.
- **Products and packages** with duration, traffic (volume or unlimited), currency, activation state and a store-specific sale record (`StoreProduct`); reseller prices (`StoreBundlePrice`) and the allocation rules that choose the bundle, panel/target and account name **inside Core** (`catalog/allocation`: offers, routing, sale planning, reseller prices).
- **Quote** (`POST /stores/{store_id}/checkout/quote`) returns unit price, discount, total, currency, wallet balance, `sufficient_funds`, `shortfall` and — for renewals — the expected state after renewal. The quote and the order use the same pricing code so a quote never disagrees with the order.
- **Coupons:** one coupon per order (not combinable by default); percent and/or fixed amount, `max_discount`, `min_amount`, validity window, global and per-customer quotas, per-product scope, store-scoped or Admin-defined multi-store *domain* scope; funded by `store` or `platform` (a reseller's cost shrinks only for platform-funded coupons). Coupon lookup is case-insensitive and ignores surrounding whitespace.
- **Free test account:** one *test* product, claimed per **customer per store** under `test.max_per_user` and `test.cooldown_hours` limits, serialized by a membership row lock so parallel taps cannot exceed the quota.

**Rule:** a quote MUST NOT imply an implicit currency conversion; product, store, payment destination and wallet currency must be compatible (BR-08).

### 4.3 Checkout and order lifecycle

`[IMPL]`

**Order kinds** (`domain/order_kinds.py`):

| Kind | Meaning | Counts as revenue? | Rewards / refund |
|---|---|---|---|
| `purchase` | New paid account | Yes | Referral + loyalty settle on completion; refundable |
| `renewal` | Paid renewal of an existing account; mode `replace` (immediately) or `queue` (pre-purchase queued on the panel template) | Yes | Same as purchase |
| `test` | Free trial, `total = 0`, payment method `free` | **No** | No rewards, not refundable |
| `manual` | Bookkeeping carrier for a panel user an admin assigned to a store/customer (`total = 0`, no reseller cost) | **No** | No rewards, never refundable; silent in order topics |

**Checkout contract:**

- `POST /stores/{store_id}/orders` requires an `Idempotency-Key` header (8–100 characters) and body `CreateOrder` (`product_id`, optional `bundle_id`, `selected_panel_id`, `coupon_code`, `kind`, `vpn_account_id`, `account_name`, `renewal_mode`, `payment_method` = `wallet` only).
- The request identity (`product`, `payment_method`, normalized coupon, `kind`, account, bundle, panel, name, mode) is stored inside the order's `pricing_snapshot`. Same key + same identity returns the existing order; same key + different identity → `409 IDEMPOTENCY_KEY_REUSE`. A losing concurrent request recovers the winner through the unique constraint instead of failing.
- One database transaction commits: the order, its state transition, coupon redemption, audit record, customer wallet debit, reseller-cost debit, ledger entries, status `PAID`, and the `ORDER_PAID` outbox event.
- Feature flags `purchase` (and `reseller_sales` for reseller stores) are enforced per global/store/channel scope **before** money moves.
- A **renewal** locks the account row through the buyer's store scope (another customer's or another store's account reads as not found), requires the *same package* the account was created with, and is accepted until `GRACE_DAYS = 10` days after expiry; afterwards a new account must be bought. `queue` mode is valid only for renewals.

**Order status machine** `[IMPL]` (`domain/order_state.py`):

| From | Allowed next states |
|---|---|
| `pending` | `payment_pending`, `paid`, `cancelled` |
| `payment_pending` | `paid`, `payment_failed`, `cancelled` |
| `payment_failed` | `payment_pending`, `cancelled` |
| `paid` | `processing`, `refund_pending` |
| `processing` | `provisioning`, `provisioning_failed`, `paid` |
| `provisioning` | `completed`, `provisioning_failed`, `processing` |
| `provisioning_failed` | `processing`, `manual_review`, `refund_pending`, `completed` |
| `manual_review` | `processing`, `refund_pending`, `completed` |
| `completed` | `refund_pending` |
| `refund_pending` | `refunded`, `manual_review` |
| `cancelled`, `refunded` | — (terminal) |

`cancelled` and `refunded` are terminal. Retryable states: `provisioning_failed`, `manual_review`. Refundable states: `paid`, `provisioning_failed`, `manual_review`, `completed`. Every transition is recorded in `OrderStateTransition`; invalid transitions raise `InvalidTransition`.

### 4.4 Wallet, payments and finance

**Wallet-first checkout** `[IMPL]`: a purchase debits the customer's wallet in that store and currency; if the store is a reseller store, the owner's Main Store wallet is debited with the reseller cost in the same transaction under row locks.

**Top-up destinations** `[IMPL]` for catalog, `[PART]` for automation (`payments/gateway_catalog.py`):

| Destination | Currencies | Needs human review | Automatic adapter in code |
|---|---|---|---|
| `manual_card` | IRT, IRR | Yes | Yes (receipt upload, review, OCR assist, bank-SMS match) |
| `zarinpal` | IRT, IRR | No | Yes (intent creation, callback, reconciliation) |
| `external_gateway` | IRT, IRR, USD, EUR, AED, TRY | Yes | **No adapter** — catalog entry only |
| `crypto` | USDT, USD, EUR | Yes | **No adapter** — catalog entry only |
| `telegram_stars` | XTR | No | **No adapter** — catalog entry only |

Supported currency codes: `IRT, IRR, USD, EUR, USDT, AED, TRY, XTR`. `validate_destination(provider, currency)` rejects unsupported pairs.

**Payment lifecycle** `[IMPL]`: `pending → awaiting_review → succeeded | failed | cancelled → refunded`. Capabilities:

- Payment intent creation (`POST /stores/{store_id}/wallet/topups`, body `amount` + `provider`), gateway callbacks (`/payments/callbacks/{provider}`), receipt upload (`POST .../payments/{payment_id}/receipt`).
- **Receipt handling:** OCR assistance, receipt fingerprinting against re-use of the same image/reference, per-store review queue (admin or reseller).
- **Grace approval (provisional credit)** `[IMPL]`: an unclear receipt waiting more than `minutes` (default 5) may be credited *provisionally* when the store enabled it (amount cap, store exposure cap, per-customer open limit); never for amount mismatch, reused receipt image, seen reference, or a customer with a past revoked provisional credit; the first reviewer confirms (credit stays) or revokes (reversed through the ledger).
- **Bank-SMS auto-verification** `[IMPL]`: the store owner's phone posts bank SMS to `POST /payments/bank-sms/{store_id}` with a source token; messages are parsed once, matched uniquely with a waiting receipt (amount, time, not older than the request) and credit the wallet through the normal `mark_succeeded` path; anything ambiguous stays in manual review.
- **Refund recovery** `[IMPL]`: refunds go through a lease-protected `RefundOperation`; a worker retries expired leases; unknown outcomes are reconciled before retry.
- **Unknown gateway outcomes** `[IMPL]`: a create/inquiry timeout marks the payment unknown and a worker reconciles it; non-idempotent side effects are never blindly retried.

**Ledger** `[IMPL]` (`domain/ledger.py`, `wallet/service.py`): double-entry, integer amounts only, no zero lines, each transaction sums to zero, every posting carries a unique idempotency key (for example `order:<id>:payment`, `order:<id>:reseller_cost`), balances are a projection and cannot go below the line's `min_balance` (default 0); reversals are compensating entries and may push a balance negative by policy. A scheduled **ledger audit** job verifies invariants daily.

### 4.5 Provisioning and VPN account lifecycle

`[IMPL]`

- **Panel provider families** (`panel_integrations/adapters/providers.py`): `sanaei` (3x-ui; target kind *inbound*), `pasarguard` (targets *group*/*template*; features `panel_ops`, `webhook_events`, `per_store_admin`), `upstream_bot` (a reseller bot driven through a Telegram user account via Telethon; feature `name_mapping`; no HTTPS egress policy), and `mock` for tests. New families register through one `ProviderSpec`; callers ask capabilities, never compare `panel.kind`.
- **Egress policy:** an HTTPS panel URL MUST be public (https, no embedded credentials, every resolved address public); a same-host/private panel is refused in staging/production. Verdicts are cached ≤ 60 s (refusals 10 s).
- **Provisioning:** `ProvisioningAttempt` records each try; settings `provisioning.max_attempts` and `provisioning.backoff_seconds` bound retries; a timeout or unknown remote outcome is reconciled (never blindly retried).
- **Account status machine** (`VpnStatus`): `pending → provisioning → active → suspended | expired | limited → revoked → archived`; `limited` means the panel stopped the account because its traffic quota is exhausted (renewable); renewal brings `expired`/`limited` back to `active`.
- **Account return (مرجوعی)** `[IMPL]`: a volume (non-unlimited) paid purchase may be returned within `RETURN_MAX_DAYS = 3` days, with at most `RETURN_MAX_USAGE_PERCENT = 5` % of volume used (usage is re-read from the panel; if the panel cannot answer the return is **refused — fail closed**), at most `RETURN_DAILY_LIMIT = 3` returns per customer per rolling 24 h, and only if still unrenewed. Test, manual, revoked and archived accounts cannot be returned. A return is a normal order refund (wallet credit in that store, reseller cost reversed, referral/loyalty reversed, account revoked on the panel) plus an `AccountReturn` audit row.
- **Reconciliation:** local rows are reconciled with remote panel state; orphans (`PanelOrphan`), `ReconciliationIssue`s and settings drift are surfaced to the operator.
- **Account tools:** live refresh, QR, inquiry/sync, manual assignment of a panel user to a store/customer (creates a `manual` order).

### 4.6 Reseller and multi-store

`[IMPL]`

- **Application:** `ResellerApplication` statuses `pending | awaiting_details | approved | rejected | cancelled`; partial unique indexes prevent two pending applications for the same user+store, domain or bot key. Automatic approval and continuous re-verification of the approved store exist (`auto_approve`, `auto_verify`, `recheck` jobs).
- **Store and profile:** `Store` (kind `reseller`, owner), `ResellerProfile` (`sales_enabled`, `debt_limit`), `BotStoreBinding`, `StoreMembership`, `StorePaymentConfiguration` (per-store payment destinations), API credentials (hashed keys), store profile/branding, panel profile and per-store panel admin.
- **Debt limit:** the owner's Main Store wallet may dip to `-debt_limit`; a sale is allowed only if `balance − cost ≥ −debt_limit`; states `ok | near | reached` (`near` at `debt.near_ratio`, default 0.8); reaching the limit refuses the sale with `409 RESELLER_DEBT_LIMIT` and notifies the owner at most once per hour.
- **Hosting:** Core supervises reseller Telegram bots dynamically; adding/disabling a store does not require restarting the runner.
- **Suspension policy:** suspending a store blocks new sales; a configurable policy decides whether panel accounts are also touched.

### 4.7 Administration and governance

`[IMPL]`

- **212 admin operations** (OpenAPI tag `admin`) across overview, directory, products/bundles/targets/templates, coupons, panels (admins, monitoring, live events, operations, orphans, reconciliation, capacity), payments review, orders, tickets, broadcasts, reseller applications, identity persons/reviews/auto-link, bot bindings, store VPN notices, settings, integrations (Google login, Telegram login/diagnostics, SMTP, S3 backup, receipt OCR, admin access) and an operations center with manual tasks.
- **Feature flags** (`core/flags.py`): keys `system, purchase, payment, provisioning, reseller_sales, api, bot, test_account, registration`; scopes `global`, `store`, `channel`; `system` disables everything it covers; a disabled flag answers `503 FEATURE_DISABLED` predictably.
- **Panel operations** (`panelops`): governance, bulk operations with items, backups, metrics, notices, probes, settings-drift detection, per-store usage, sub-branding, subscription check, recreate and reconciliation actions.
- **Audit:** `AuditEvent` and `SecurityEvent` record privileged and security-relevant actions without secrets; financial and audit tables are excluded from retention purges.

### 4.8 Engagement, support and integrations

`[IMPL]`

- **Loyalty club (one per store):** points = `floor(net_paid / earn_unit) × points_per_unit × tier_multiplier`, capped by `max_points_per_order`; tier is decided by **lifetime earned** points (defaults: bronze 0 → ×1.0, silver 500 → ×1.1, gold 2 000 → ×1.25, diamond 5 000 → ×1.5; at most 10 tiers, multiplier ≤ ×5); optional first-order and referral bonus; rewards are wallet credits that cost points (stock and per-user limits); a refund takes the order's points back and any spent portion becomes a **points debt** recovered from future earnings (a balance never goes negative).
- **Referral (Main Store only):** first-touch attribution; per-plan models `fixed` or `percent` (basis points, max 100 %); kinds `signup_reward` and `commission`; commission never exceeds the order's net paid or `max_amount`; a refund always records a reversal — what the referrer's wallet can cover is taken now, the rest becomes a **clawback** offset from future commissions, so the referrer wallet never goes negative because of a reversal.
- **One written rule for combining coupon, referral and loyalty** (`domain/order_rewards.py`): the coupon is a *sale discount* already inside `order.total`; referral and loyalty compute from `order.total` (after the coupon); settlement order is **referral first, loyalty second**, refund reversal order is **loyalty first, referral second**; only revenue orders with `total > 0` earn; each grant has its own idempotency key; a cash reward never exceeds its base; rewards vest at order completion (no time hold).
- **Notifications and Event Center:** deduplicated notifications and Telegram forum topics `payments, orders, debt, tickets, errors, panels, admin, daily, affiliate, tests, backup`; platform-only topics (`backup, affiliate, panels, admin`) exist only for the admin; the admin also receives a prefixed copy of `debt` and `errors` from reseller stores.
- **Broadcasts** by admin and by reseller to their own audience; **support tickets** with messages for customers, resellers and admin.
- **Outbound webhooks** (reseller-configured endpoints): HMAC-SHA256 signature header `X-Melorin-Signature`, `X-Melorin-Event-Id`, `X-Melorin-Event`, `X-Melorin-Timestamp`, 300 s replay tolerance, SSRF guard, backoff 30 s … 12 h with 9 attempts; events `order.completed, order.refunded, order.provisioning_failed, payment.succeeded, payment.failed, wallet.changed, vpn_account.expired, vpn_account.near_expiry, reseller.debt`.
- **Reports and analytics:** operational and business metrics, time series, daily report, store digest, CSV counters; only revenue order kinds count as sales.

### 4.9 Background processing and scheduling

`[IMPL]` — ARQ/Redis worker with a database-backed transactional **outbox** (at-least-once; handlers MUST be idempotent). Scheduled families include: polling tick (every 2 s), daily report (20:30), ledger audit (20:50), store digest (17:00), panel health (every 2 min), settings drift, panel admin sync, panel events, bulk operations, store governance, expiry (every 5 min) and near-expiry (every 15 min), reconciliation, privacy retention (03:00), Telegram login GC, identity auto-link, reseller auto-verify/recheck, bank-SMS reconcile, receipt grace, refund recovery and payment inquiry reconcile. Only *finished* outbox/webhook rows are purged by retention.

## 5. Business rules

| ID | Rule | Status |
|---|---|---|
| MEL-BR-PROD-001 | **Store isolation:** a customer accesses only their own records inside the store of their session; another store's or customer's object behaves as *not found*, not as *forbidden*. | `[IMPL]` (`core/scope.py`, `StoreScope`) |
| MEL-BR-PROD-002 | **Channel-bound sessions:** every session is bound to `(channel, store)`; the binding is derived by Core, never chosen by the client. | `[IMPL]` |
| MEL-BR-PROD-003 | **Wallet-first checkout:** orders are paid only from the wallet of the same store and currency; gateways and manual transfers fund the wallet. | `[IMPL]` |
| MEL-BR-PROD-004 | **Idempotency:** same key + same request identity returns the existing result; same key + different request is `409 IDEMPOTENCY_KEY_REUSE`. | `[IMPL]` for orders; top-ups and refunds use lease/idempotency keys |
| MEL-BR-PROD-005 | **Financial atomicity:** order, wallet debit, reseller-cost debit, ledger postings, coupon redemption and the `ORDER_PAID` outbox event commit in one transaction. | `[IMPL]` |
| MEL-BR-PROD-006 | **Outbox delivery:** side effects are at-least-once; handlers/consumers are idempotent. | `[IMPL]` |
| MEL-BR-PROD-007 | **Panel uncertainty:** an unknown remote outcome is reconciled before any retry that could duplicate an account or a charge. | `[IMPL]`/`[PART]` — to be verified per adapter |
| MEL-BR-PROD-008 | **No silent currency conversion:** price, wallet, coupon and payment-destination currencies must agree (platform-funded coupon on a reseller of another currency → `CURRENCY_MISMATCH`). | `[IMPL]` |
| MEL-BR-PROD-009 | **Reseller isolation and credit:** a reseller owner is limited to their store; their wholesale debt is bounded by `debt_limit`; a sale at the limit is refused. | `[IMPL]` |
| MEL-BR-PROD-010 | **Auditability:** financial, security-sensitive and privileged operations are traceable without logging secrets or unnecessary personal data. | `[IMPL]`/`[PART]` |
| MEL-BR-PROD-011 | **Feature control:** global/store/channel flags may disable workflows; `system` overrides; failures are predictable (`503 FEATURE_DISABLED`). | `[IMPL]` |
| MEL-BR-PROD-012 | **No client-side authority:** the server decides price, ownership, permissions, payment status, provisioning status, reward eligibility, and which panel/bundle serves an order. | `[IMPL]` |
| MEL-BR-PROD-013 | **Revenue vs non-revenue orders:** `test` and `manual` orders never count as sales and never earn commission, referral or loyalty, and cannot be refunded. | `[IMPL]` |
| MEL-BR-PROD-014 | **Renewal window:** a renewal must use the same package and is possible until 10 days after expiry; afterwards a new account is required. | `[IMPL]` |
| MEL-BR-PROD-015 | **Return window:** volume accounts only, ≤ 3 days, ≤ 5 % usage, ≤ 3 returns/24 h, unrenewed, fail-closed on unreadable usage. | `[IMPL]` |
| MEL-BR-PROD-016 | **Reward combination:** coupon is a discount, never a reward; referral then loyalty on settlement; loyalty then referral on reversal; rewards never exceed what the customer paid. | `[IMPL]` |
| MEL-BR-PROD-017 | **Admin authority is role-bound and fail-closed:** unknown route → owner only; empty role list → no access. | `[IMPL]` |
| MEL-BR-PROD-018 | **Platform identity never joins a reseller store.** | `[IMPL]` |
| MEL-BR-PROD-019 | **Provisional credit is a capped loan of trust** and never granted to suspicious receipts. | `[IMPL]` |
| MEL-BR-PROD-020 | **Referral exists only in the Main Store;** Event Center platform topics exist only for the admin destination. | `[IMPL]` |

## 6. Product-level functional requirements

Rows `001–012` keep their original identifiers; their wording is tightened and each now has an evidence status. Rows `013+` are new.

| ID | Requirement | Acceptance evidence | Status |
|---|---|---|---|
| MEL-FR-PROD-001 | A visitor MUST be able to retrieve a public store catalog without receiving privileged data (no costs, no other stores' data, no secrets). | Anonymous HTTP tests; response-schema contract | `[IMPL]` |
| MEL-FR-PROD-002 | A customer MUST authenticate through an enabled identity method (email code, Google, Telegram) and receive a session bound to `(channel, store)`. | Identity flow tests; token-claim tests | `[IMPL]` |
| MEL-FR-PROD-003 | A customer MUST see only their own records within the active store; foreign ids read as not found. | Cross-user and cross-store negative tests | `[IMPL]` |
| MEL-FR-PROD-004 | A customer MUST be able to obtain a quote and submit a purchase or renewal for a valid sellable package, and the quote MUST equal the order's price. | Quote/checkout service tests | `[IMPL]` |
| MEL-FR-PROD-005 | A purchase MUST be idempotent and financially atomic (one transaction for order, debits, ledger, coupon, outbox event). | Concurrent checkout and ledger contract tests | `[IMPL]` |
| MEL-FR-PROD-006 | A paid order MUST enter a durable provisioning workflow that survives restarts. | Outbox + worker integration tests | `[IMPL]` |
| MEL-FR-PROD-007 | The platform MUST reconcile ambiguous external outcomes (panel, gateway, refund) before retrying a non-idempotent operation. | Adapter failure simulation and recovery tests | `[PART]` |
| MEL-FR-PROD-008 | A reseller MUST administer only their own store and its permitted resources. | Owner-scope tests | `[IMPL]` |
| MEL-FR-PROD-009 | Platform administrators MUST have separately authenticated privileged access (admin channel + TOTP) limited by role/area. | Admin 2FA/channel tests; role-matrix tests | `[IMPL]` |
| MEL-FR-PROD-010 | Financial records MUST be balanced, append-only and auditable. | Ledger invariants; daily ledger audit | `[IMPL]` |
| MEL-FR-PROD-011 | Background work MUST survive process restart and worker concurrency. | Outbox lease/retry/concurrency tests | `[IMPL]` |
| MEL-FR-PROD-012 | Customer and admin clients MUST use the same server contracts and error semantics (generated OpenAPI client). | OpenAPI/client compatibility tests | `[IMPL]` |
| MEL-FR-PROD-013 | A customer MUST be able to top up the store wallet through an enabled destination; a top-up credits the wallet exactly once even under callback replay, duplicate SMS or concurrent review. | Callback replay, ledger-key and concurrency tests | `[IMPL]` |
| MEL-FR-PROD-014 | A manual receipt MUST be reviewable, fingerprint-checked against re-use, optionally OCR-assisted and optionally credited provisionally under store caps. | Receipt/OCR/provisional tests | `[IMPL]` |
| MEL-FR-PROD-015 | A bank deposit SMS MUST auto-confirm only an unambiguous matching receipt; ambiguity stays in manual review. | Bank-SMS matching tests | `[IMPL]` |
| MEL-FR-PROD-016 | A customer MUST be able to renew an eligible account (`replace` or `queue` mode) within the 10-day grace window with the same package. | Renewal policy tests | `[IMPL]` |
| MEL-FR-PROD-017 | A customer MUST be able to return an eligible volume account under the return rules and receive the wallet refund. | Return service tests | `[IMPL]` |
| MEL-FR-PROD-018 | A customer MUST be able to claim a free test account within the per-store quota and cooldown. | Test-account tests | `[IMPL]` |
| MEL-FR-PROD-019 | A reseller sale MUST debit the reseller cost from the owner's Main Store wallet within `debt_limit` and refuse the sale beyond it. | Debt-limit tests | `[IMPL]` |
| MEL-FR-PROD-020 | A reseller MUST be onboarded through an application with approval (manual or automatic) and continuous re-verification. | Application/auto-verify tests | `[IMPL]` |
| MEL-FR-PROD-021 | Reseller Telegram bots MUST be hosted and supervised dynamically by Core. | Bot hosting/supervisor tests | `[IMPL]` |
| MEL-FR-PROD-022 | A reseller MUST be able to integrate programmatically through a store-bound API key and signed outbound webhooks. | Reseller API and webhook tests | `[IMPL]` |
| MEL-FR-PROD-023 | Referral and loyalty rewards MUST settle at order completion and reverse at refund in the fixed order, idempotently, never above the amount paid. | Reward settlement/reversal tests | `[IMPL]` |
| MEL-FR-PROD-024 | Administrators MUST be able to switch critical workflows off by global/store/channel flag and see the state. | Feature-flag tests | `[IMPL]` |
| MEL-FR-PROD-025 | Operators MUST be notified of payments, orders, debt, tickets, errors, panel health and backups through deduplicated Event Center topics. | Notification dedup/topic tests | `[IMPL]` |
| MEL-FR-PROD-026 | The platform MUST detect and surface panel drift, orphans and reconciliation issues for operator action. | Panel reconciliation/orphan tests | `[IMPL]` |
| MEL-FR-PROD-027 | Customers and resellers MUST be able to open and follow support tickets. | Ticket tests | `[IMPL]` |
| MEL-FR-PROD-028 | Automatic payment adapters beyond `zarinpal` (`external_gateway`, `crypto`, `telegram_stars`) are declared destinations; before they are offered to customers each MUST have an adapter, callback contract and reconciliation. | Adapter contract tests | `[TARGET]` |
| MEL-FR-PROD-029 | Persian-first UI/messages MUST be complete and consistent across web and bots; locale and accessibility scope MUST be decided. | UI copy and a11y review | `[PART]`/`[OPEN]` |
| MEL-FR-PROD-030 | The product MUST publish explicit service levels (support SLA, uptime, latency) and data-retention/deletion periods. | Policy documents; monitoring | `[OPEN]` |

## 7. Worked examples (derived from the real formulas)

All amounts are integers in the store currency (here `IRT`). Sample values are fictitious.

### 7.1 Reseller sale with a store-funded coupon

Inputs: reseller (wholesale) price `80 000`, customer price `100 000`, coupon `10 %` funded by the store.

```
discount      = 100 000 × 10 // 100                  = 10 000
total         = unit − discount = 100 000 − 10 000   = 90 000
reseller_cost = 80 000          (store-funded: unchanged)
reseller margin = total − reseller_cost              = 10 000
```

Ledger postings (one transaction, idempotent keys):

| Key | Kind | Lines |
|---|---|---|
| `order:<id>:payment` | `purchase` | customer wallet `−90 000` · store revenue `+90 000` |
| `order:<id>:reseller_cost` | `reseller_cost` | owner's Main Store wallet `−80 000` · main revenue `+80 000` |

If the coupon is **platform-funded** and the reseller currency equals the order currency: `reseller_cost = max(0, 80 000 − 10 000) = 70 000`. With different currencies the quote is refused (`CURRENCY_MISMATCH`).

### 7.2 Reseller debt limit (`debt_limit = 200 000`, `near_ratio = 0.8`)

| Owner's Main wallet before | Cost | After | Allowed? | State |
|---|---|---|---|---|
| `+50 000` | `80 000` | `−30 000` | yes | `ok` |
| `−100 000` | `80 000` | `−180 000` | yes | `near` (180 000 ≥ 160 000) → `reseller.debt` event |
| `−180 000` | `80 000` | would be `−260 000` | **no** (`balance − cost < −limit`) | refused with `409 RESELLER_DEBT_LIMIT`, owner alerted at most once per hour |

### 7.3 Idempotent checkout

```http
POST /api/v1/stores/{store_id}/orders
Idempotency-Key: 6f1c2a9e-order-0001
Content-Type: application/json

{ "product_id": "<package-uuid>", "coupon_code": " save10 ", "kind": "purchase", "payment_method": "wallet" }
```

- Retry with the same key and same body (coupon is normalized to `SAVE10`) → the **same order**, no second debit.
- Same key but another `product_id` → `409 IDEMPOTENCY_KEY_REUSE`.
- `payment_method` other than `wallet` → `400 WALLET_ONLY`; insufficient balance → `402 INSUFFICIENT_FUNDS` with `{ "balance": …, "required": … }` details.

### 7.4 Loyalty points (`earn_unit = 1 000`, `points_per_unit = 1`)

`total = 90 000` → base `90` points. Silver (×1.10) → `90 × 11 000 // 10 000 = 99`. Gold (×1.25) → `90 × 12 500 // 10 000 = 112` (112.5 floored). Tier follows lifetime *earned* points, never spending.

### 7.5 Referral commission and clawback

Plan `percent`, value `500` basis points (5 %), `net_paid = 90 000` → `90 000 × 500 // 10 000 = 4 500` (capped by `net_paid` and by `max_amount`). If that order is later refunded while the referrer's wallet holds only `1 000`: `take_now = 1 000`, `outstanding clawback = 3 500`, offset from the referrer's next commissions; the wallet never goes negative.

### 7.6 Account return eligibility

| Purchased | Volume used | Returns in last 24 h | Result |
|---|---|---|---|
| 2 days ago | 3 % | 1 | eligible |
| 2 days ago | 6 % | 0 | refused (usage > 5 %) |
| 4 days ago | 1 % | 0 | refused (> 3 days) |
| 1 day ago | usage unreadable from panel | 0 | refused (fail closed) |
| 1 day ago | 0 % | 3 | refused (daily limit) |

## 8. Known gaps and target direction

| Gap | Evidence | Target |
|---|---|---|
| Only `manual_card` and `zarinpal` have payment adapters | `payments/adapters/` | Add adapters or remove undeclared destinations before release (`MEL-FR-PROD-028`) |
| A single baseline Alembic migration | `alembic/versions` | Establish migration governance and a release baseline (see `03`, `10`) |
| Reseller identity/sale rules are spread across several modules | `reseller/*`, `orders/service/payment.py` | Consolidate into the target bounded context (`09`) |
| Locale/accessibility scope is undefined | UI copy is Persian | Decide supported locales and a11y level (`MEL-FR-PROD-029`) |
| Panel uncertainty handling differs by adapter | `panel_integrations/adapters/*` | One adapter-conformance suite (`MEL-FR-PROD-007`) |

## 9. Non-functional product requirements

- **Security** `[IMPL]/[PART]`: default-deny authorization (admin fail-closed), tenant isolation by channel binding and `StoreScope`, secret encryption (`core/crypto.py`), hashed refresh tokens and API keys, SSRF protection for panel URLs and webhooks, upload validation, rate limiting, redacted logs.
- **Consistency** `[IMPL]`: atomic financial transitions, explicit transaction boundaries (unit of work), append-only ledger with idempotency keys, durable outbox.
- **Reliability** `[IMPL]/[PART]`: bounded retries with backoff, lease recovery, health/readiness probes, graceful shutdown, backup job (S3-compatible) and retention; restore verification `[TARGET]`.
- **Performance** `[PART]`: pagination and query limits, background processing for OCR/provider calls, bounded worker concurrency (`max_jobs = 20`); latency budgets `[OPEN]`.
- **Maintainability** `[IMPL]`: enforced layer dependencies (Import Linter contracts in `apps/api/pyproject.toml`), typed client schemas (449 operations, 226 schemas in `packages/api-client/openapi.json`).
- **Operability** `[IMPL]/[PART]`: health, metrics, logs, tracing/correlation IDs, audit trails, reconciliation tools and alerts through Event Center.
- **Accessibility/localization** `[OPEN]`: Persian-facing messages are present; the full language/locale/accessibility policy is a product decision.

## 10. Product decisions still required `[OPEN]`

1. Supported countries, currencies and which destinations are sold to customers at launch.
2. Refund policy beyond the coded return window and the order refund states.
3. Data retention/deletion periods for personal data, receipts and audit logs.
4. Support SLAs, uptime and latency targets, expected tenant/customer volume and data residency.
5. Payment-provider contracts and whether card-to-card remains a permanent channel.
6. Account-linking trust policy (what evidence may merge two identities).
7. Whether multi-region or independent multi-tenant deployment is a future goal.
8. Legal/compliance obligations of selling VPN services in the target markets.

## 11. Traceability

| Topic | Detailed document |
|---|---|
| Architecture and layers | `01-system-architecture.md`, `09-target-architecture-and-module-contracts.md` |
| Cross-cutting rules | `02-cross-cutting-requirements.md` |
| Data, ledger, migrations | `03`, `13`, `14`, `17`, `18`, `23`, `24` |
| Modules | `modules/*.md`, `04-module-inventory-and-trace-map.md` |
| API contracts | `05`, `12`, `16`, `19`–`22` |
| Workflows | `07-critical-workflows.md` |
| Identity and tenancy | `08-identity-tenancy-and-access.md` |
| Roadmap and release gates | `10-redesign-migration-roadmap.md` |
| Verification | `11-verification-inventory-and-traceability.md`, `quality/verification-and-traceability.md` |
| Persian complete module documents | `srs/` |
