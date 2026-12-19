# Domain Data Dictionary and Persistence Ownership

> Extracted from SQLAlchemy model declarations under `melorin/kernel/models`. This is a domain-level dictionary, not yet a column-by-column SQL catalog: nullability, server defaults, indexes, unique constraints, relationship loading, delete behavior and migration provenance must be exported from SQLAlchemy metadata and PostgreSQL in a follow-up.

## 1. Persistence design requirements

- **MEL-DATA-001:** Every table MUST have one owning bounded context and one approved write API.
- **MEL-DATA-002:** A module may read another module's published query/read model, but MUST NOT mutate another module's tables directly.
- **MEL-DATA-003:** Every tenant-owned row MUST have an explicit tenant/store ownership rule or a documented global scope.
- **MEL-DATA-004:** Currency MUST be part of every monetary balance, transaction, order, payment and commission invariant.
- **MEL-DATA-005:** Financial source-of-truth rows MUST be append-only; projections may be rebuilt from the ledger.
- **MEL-DATA-006:** Mutable JSON fields MUST have versioned schemas, validation and migration rules.
- **MEL-DATA-007:** PII, authentication artifacts and secrets MUST have retention, encryption, masking and access policies.
- **MEL-DATA-008:** Foreign-key delete semantics MUST be deliberate; financial/audit/history rows MUST not disappear through cascade.
- **MEL-DATA-009:** All business uniqueness constraints MUST be enforced by PostgreSQL, not only preflight application queries.
- **MEL-DATA-010:** Schema evolution MUST support clean install, upgrade, rollback/forward-repair and restore validation.

## 2. Model inventory and ownership proposal

| Model file | Model classes | Proposed owner |
|---|---|---|
| `identity.py` | User, Identity, RefreshToken, VerificationCode, AdminInvite, TermsAcceptance, IdentityLinkReview, TelegramLoginSession, TrustedDevice | Identity & Access |
| `person.py` | Person, AccountLinkOperation, AccountLinkEvidence, AccountConsolidationOperation, WalletTransfer, AccountLinkAudit | Person & Identity Graph |
| `stores.py` | Store, BotStoreBinding, StoreMembership, ResellerProfile, ResellerApplication, ApiCredential, StorePaymentConfiguration, AdminTask | Store & Tenant Management (AdminTask may move to Governance) |
| `catalog.py` | Product, StoreProduct, StoreBundlePrice, Coupon, CouponRedemption | Catalog & Pricing |
| `bundles.py` | Bundle, BundleMember, BundleProduct, StoreBundle | Catalog & Offer Composition |
| `orders.py` | Order, OrderStateTransition | Order Management |
| `payments.py` | Payment, PaymentAttempt, RefundOperation, PaymentReceiptFingerprint, BankSmsSource, BankSmsMessage | Payments & Reconciliation |
| `wallet.py` | Wallet, LedgerTransaction, LedgerEntry | Finance & Ledger |
| `vpn.py` | Panel, Server, VpnAccount, AccountReturn, ProvisioningAttempt, ReconciliationIssue, PanelNode, PanelOrphan, PanelEvent, PanelAdmin, PanelAdminChangeRequest, ProductTemplate, BulkOperation, BulkOperationItem | Provisioning & Panel Operations (split into two contexts) |
| `loyalty.py` | LoyaltyProgram, LoyaltyTier, LoyaltyAccount, LoyaltyTransaction, LoyaltyReward, LoyaltyRedemption | Loyalty |
| `referral.py` | ReferralRelationship, Commission, CommissionRule, CommissionClawback | Referral & Commission |
| `notifications.py` | Notification, TelegramEventDestination, Broadcast | Messaging & Delivery |
| `tickets.py` | Ticket, TicketMessage | Support |
| `webhooks.py` | WebhookEndpoint, WebhookDelivery | Webhook Delivery |
| `system.py` | AuditEvent, SecurityEvent, OutboxEvent, FeatureFlag, SystemSetting, FileObject, TestAccountGrant, BackupRun | Platform Infrastructure (split audit, eventing, configuration, file, backup contexts) |

## 3. Key aggregate fields

### Identity

- `User`: display_name, unique email, password_hash, is_super_admin, admin_roles, is_active, is_guest, locale, referral_code, encrypted TOTP secret and status, allowed IPs, archived_at, person_id.
- `Identity`: provider + provider subject, user_id, optional person_id, verification timestamp and provider data.
- `RefreshToken`: token_hash, family_id, expiry, revoked_at, channel, store_id.
- `VerificationCode`: purpose, target, code_hash, attempts, expiry, used_at.
- `TrustedDevice`: user/store/Telegram binding, key_hash, expiry, revocation and last-seen fields.

### Person graph

- `Person`: public_id, lifecycle status, central_user_id and merged_into_id.
- `AccountLinkOperation`: person/user, provider, operation type, status, token hash, provider subject, conflict person, store, expiry and completion.
- `AccountLinkEvidence`: evidence type, subject reference, pass/fail result, verification timestamp.
- `AccountConsolidationOperation`: target person, central user, source user IDs, status, idempotency key, initiator/approver, preflight, failure reason.
- `WalletTransfer`: source/target wallet, amount, currency, ledger transaction and status.

### Store / reseller

- `Store`: kind, name, slug, owner, parent, status, currency, branding, bot messages, encrypted bot token, bot/site enablement and status, domain, suspension policy.
- `StoreMembership`: store_id, user_id, role, status.
- `ResellerProfile`: store_id, user_id, debt_limit, API enablement and sales enablement.
- `ResellerApplication`: applicant, requested store name, status, reviewer, target store, domain/bot verification, approved debt limit and verification state.
- `ApiCredential`: store, name, key prefix/hash, scopes, status, rate limit, IP allowlist, expiry/revocation and last use.
- `StorePaymentConfiguration`: store, provider, enablement, public config and encrypted secret config.

### Catalog / bundles

- `Product`: code, name, category, duration, traffic, devices, specs, main/reseller price, currency, active/test/archive flags and default bundle.
- `StoreProduct`: store/product relation, enabled flag and optional customer price/listing.
- `Bundle`: name, selection/balancing/naming modes, kind label, enablement, sales limit/count and config.
- `BundleMember`: bundle/panel, enablement, capacity and sort.
- `BundleProduct`: bundle/product, main/reseller price, listing and sort.
- `StoreBundlePrice`: store/bundle/product and customer price.
- `Coupon`: owner/scope, allowed stores/kinds/products, creator/funder, percentage/fixed discount, cap, minimum, currency, validity, redemption limits and status.
- `CouponRedemption`: coupon/order/user/store, amount/currency and applied/reversed status.

### Orders

- `Order`: number, user/store/product, kind, renewal mode, VPN account, bundle, selected panel/server, requested account name, status, payment method/channel, currency, unit price/discount/total/reseller cost, coupon, immutable pricing/product snapshots, idempotency key, provisioning attempts, review flag, error and paid/completed timestamps.
- `OrderStateTransition`: order, from/to status, reason and actor.

### Payments / finance

- `Payment`: user/store, purpose, optional order, provider, amount/currency, status, external reference, receipt file, reviewer and idempotency metadata.
- `PaymentAttempt`: payment, action/result and provider data.
- `RefundOperation`: payment/store, status, amount/currency, idempotency, external ref, attempts, lease owner/expiry, start/end and error.
- `PaymentReceiptFingerprint`: payment/store/file identity and SHA-256 fingerprint.
- `BankSmsSource`: store/bank, enabled/auto-verify, token hash/hint, sender allowlist and matching settings.
- `BankSmsMessage`: store/source, fingerprint, serial, direction, amount/balance in rial, timestamp, sender, raw text, status, payment link and match evidence.
- `Wallet`: user/store, kind, currency, balance projection and consolidation state.
- `LedgerTransaction`: kind, idempotency key, store/order/payment, reversal relation, actor, currency and memo.
- `LedgerEntry`: transaction, account, optional wallet, signed amount and optional balance-after projection.

### Provisioning / panel operations

- `Panel`: provider kind, base URL, encrypted credentials, config, enablement, health, capabilities, webhook secret, metrics, lifecycle and settings drift.
- `Server`: panel, capacity, test policy, enablement, target and capacity/sellability state.
- `VpnAccount`: user/store/order/product, panel/server refs, status, test flag, expiry, traffic, delivery snapshot, sync and queued-plan state.
- `ProvisioningAttempt`: order/account, attempt number, create/extend action, running/succeeded/failed, transient/permanent/unknown classification and error.
- `ReconciliationIssue`: account, issue kind/details/status/occurrences and resolution.
- `PanelOrphan`: panel, remote username/id, owner, snapshot, status and observation timestamps.
- `BulkOperation` / `BulkOperationItem`: operation state and per-target execution evidence.
- `AccountReturn`: order/account, used/limit bytes, refund amount and status.

### Engagement and communication

- Loyalty classes: program, tiers, account balances/lifetime-earned/debt, append-only transactions with idempotency, reward inventory and redemption links to wallet/points ledger.
- Referral classes: relationship, commission per order/referrer/referred user, rule model/value/cap and clawback outstanding.
- Notification: user/store, type/payload/read state and dedup identity (confirm exact columns from full model).
- Ticket: user/store, number, subject, status, priority, department. TicketMessage: ticket, author, staff/internal flags, body, edit timestamp and attachment.
- WebhookEndpoint: store, URL, event subscriptions, encrypted current/previous secret, rotation window, status and failure count. WebhookDelivery: endpoint/store, stable event ID/type/payload, status, attempts, next attempt, response and delivery timestamp.

## 4. Ownership changes recommended

1. Move ORM definitions out of the global `kernel.models` namespace into owner modules or a dedicated persistence package with explicit owner imports.
2. Keep shared identity primitives in a small kernel; move Person graph and account consolidation to a dedicated Identity Graph context.
3. Split `vpn.py` into Panel Registry, Provisioning, VPN Account Lifecycle, Reconciliation and Bulk Operations persistence ownership.
4. Split `system.py` into Audit, Security, Outbox, Configuration, File Storage and Backup.
5. Remove generic JSON payloads from core domain facts where fields have stable meaning; use typed versioned JSON only for provider-specific snapshots.
6. Make wallet balance a rebuildable projection; ledger entries and transaction headers are authoritative.

## 5. Example invariants

- A `LedgerTransaction` MUST balance to zero across its entries for each currency.
- A `Wallet` projection MUST equal the sum of its ledger entries for its currency and wallet account.
- An `Order` pricing snapshot MUST remain immutable after quote finalization; a later catalog price change cannot rewrite an existing order.
- A `Payment` callback replay MUST not create a second credit or second paid order transition.
- A `VpnAccount` must reference one store/user/order context consistent with the originating order.
- A `StoreMembership` must be active and scoped to the same store for every owner/customer action.
- A person merge must be an explicit, approved, idempotent operation with preflight and audit evidence.
- A webhook delivery event ID must be stable across retries.

## 6. Required automated export

Create a script that introspects SQLAlchemy metadata and emits: table name, owning module, columns, SQL types, nullable/default/server_default, PK/FK/unique/index/check constraints, relationship targets, ondelete behavior and migration introduction. Diff this export in CI to make schema changes reviewable.
