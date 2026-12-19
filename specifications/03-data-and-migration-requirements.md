# Data Model and Migration Requirements

## 1. Persistence architecture

The API uses SQLAlchemy async ORM. Declarative base, naming conventions and common ID/timestamp mixins live in `melorin.kernel.base`; models are grouped by business/persistence concern in `melorin.kernel.models`. `melorin.models` imports the model modules so Alembic and worker processes register complete metadata. PostgreSQL is the hosted database; SQLite is configured for development/tests.

### Requirements
- **MEL-DATA-DB-001:** Every persisted entity MUST have a documented owner module and lifecycle.
- **MEL-DATA-DB-002:** UUID primary keys and UTC-aware timestamps MUST be used consistently unless a justified external identifier requires otherwise.
- **MEL-DATA-DB-003:** Foreign keys, unique constraints, check constraints and indexes MUST encode invariants that can be enforced by the database.
- **MEL-DATA-DB-004:** JSON columns MUST have a documented schema/version and bounded payload size where they store structured contracts.
- **MEL-DATA-DB-005:** Sensitive data MUST be encrypted or irreversibly hashed according to its purpose; encryption-key rotation MUST be testable and recoverable.
- **MEL-DATA-DB-006:** Tenant-owned rows MUST define their store/user ownership columns and indexes supporting scope predicates.
- **MEL-DATA-DB-007:** Database writes MUST have explicit transaction ownership; a request must not accidentally commit work performed by a prior use case.

## 2. Identified persistence domains

| Model family | Main entities evidenced | Ownership concern |
|---|---|---|
| identity | User, VerificationCode, RefreshToken, TermsAcceptance, IdentityLinkReview | identity and session lifecycle |
| person | Person and identity consolidation relationships | canonical person and account mapping |
| stores | Store, StoreMembership, store-specific configuration | tenant boundary and reseller lifecycle |
| catalog/bundles | Product, StoreProduct, StoreBundlePrice, Coupon, CouponRedemption, bundles | sellability and pricing snapshot |
| orders | Order, OrderStateTransition | checkout and fulfillment lifecycle |
| payments | Payment, PaymentAttempt, RefundOperation, StorePaymentConfiguration | external payment intent and settlement |
| wallet | Wallet, LedgerTransaction, LedgerEntry | financial source of truth |
| VPN | Panel, VpnAccount and panel/account operational records | local projection of remote infrastructure |
| system | AuditEvent, SecurityEvent, OutboxEvent, FeatureFlag, SystemSetting, FileObject, TestAccountGrant, BackupRun | platform control plane |
| notifications/tickets | Notification, ticket and message records | customer communication |
| loyalty/referral | program, points/ledger, rewards, referral/commission records | earned value and reversal |

This list is a domain map, not a complete ERD. Each table's fields, constraints and relationship cardinalities must be extracted into a generated data dictionary in a follow-up pass.

## 3. Financial model requirements

Wallet service describes an append-only, double-entry ledger. Wallet balance is a locked projection. Posting accounts include wallet accounts and store-level revenue/expense/clearing accounts. Customer wallet routing may change after person consolidation; funds must never disappear or be silently reassigned.

- **MEL-DATA-FIN-010:** Each ledger transaction MUST have balanced debit/credit totals within one currency.
- **MEL-DATA-FIN-011:** Ledger transaction idempotency key MUST prevent duplicate financial posting.
- **MEL-DATA-FIN-012:** Wallet balance projection MUST update atomically with ledger postings.
- **MEL-DATA-FIN-013:** Wallet locks MUST be acquired in a deterministic global order.
- **MEL-DATA-FIN-014:** Consolidation MUST preserve audit trail and total balances; source wallets must retain explicit consolidated status and target reference.
- **MEL-DATA-FIN-015:** Every financial account code MUST have a documented meaning and permitted posting direction.
- **MEL-DATA-FIN-016:** Reconciliation MUST detect projection-vs-ledger drift and surface differences without rewriting history.

Example: a 100,000 IRT wallet top-up may post a debit to the store's top-up clearing account and a credit to the customer's wallet account (the exact sign convention must follow the ledger implementation). Both lines belong to one ledger transaction. Retrying the same callback must return/recognize the existing transaction rather than posting a second credit.

## 4. Order and payment snapshots

Order creation records request identity, pricing snapshot and product snapshot to preserve the commercial facts used at checkout. Payment intent creation stores external operation state and may mark outcome unknown after timeout.

- **MEL-DATA-ORD-001:** An order MUST preserve product name/attributes, currency, unit price, discount, total, selected bundle/panel and request identity as of checkout.
- **MEL-DATA-PAY-001:** A payment MUST preserve provider, store, amount/currency, purpose, idempotency key and external reference/attempt history.
- **MEL-DATA-PAY-002:** Provider callback payloads MUST be minimized and bounded; raw secrets and unbounded provider payloads MUST NOT be stored.
- **MEL-DATA-PAY-003:** Refund operations MUST be separately identifiable and replay-safe.
- **MEL-DATA-ORD-002:** State transitions MUST be recorded or otherwise reconstructable for operationally significant order lifecycle changes.

## 5. Outbox and delivery persistence

OutboxEvent includes topic, JSON payload, status, attempts, availability, lock/processing timestamps, last error, unique dedup key and correlation ID. Worker uses leases and `FOR UPDATE SKIP LOCKED`.

- **MEL-DATA-EVT-001:** Outbox row and originating business mutation MUST commit atomically.
- **MEL-DATA-EVT-002:** Dedup keys MUST be unique and semantically stable.
- **MEL-DATA-EVT-003:** Expired processing leases MUST become eligible for recovery.
- **MEL-DATA-EVT-004:** Poison events MUST be bounded by retry/dead-letter/manual recovery policy.
- **MEL-DATA-EVT-005:** Payload schemas MUST be versioned and validated before delivery.

## 6. Migration governance

The inspected Alembic tree currently exposes a single baseline migration file. Before first public release:
1. Establish the baseline against a clean PostgreSQL database.
2. Generate incremental migrations for every subsequent schema change.
3. Prohibit runtime `create_all` in hosted environments.
4. Require migration review for data backfills, destructive changes, lock duration and compatibility.
5. Test upgrade from the prior supported schema on PostgreSQL, not only SQLite.
6. Test backup/restore across the migration boundary.
7. Document forward-fix policy; production schema downgrade should not be assumed safe.
8. Keep migration ownership and schema version visible in readiness/operations tooling.

**MEL-OPS-MIG-001:** CI MUST create an empty PostgreSQL database, apply all migrations, run schema checks and verify that the application starts against the resulting schema.

**MEL-OPS-MIG-002:** Every migration MUST include a documented rollback/forward-recovery strategy, even if the operational strategy is forward-only.

## 7. Data lifecycle and privacy

Retention periods for verification codes, refresh tokens, receipts, tickets, audit/security events, webhook delivery bodies, backups and deleted users must be specified. Existing privacy retention jobs are evidence of lifecycle automation, but code alone cannot establish that the retention durations meet legal/business requirements.

- **MEL-DATA-LIFE-001:** Each data class MUST declare purpose, sensitivity, owner, retention, deletion/anonymization rule and backup treatment.
- **MEL-DATA-LIFE-002:** Deletion requests MUST account for financial/audit retention obligations and identity consolidation.
- **MEL-DATA-LIFE-003:** Backups MUST have retention and cryptographic key lifecycle aligned with the data they contain.
- **MEL-DATA-LIFE-004:** File objects MUST be deleted or retained according to payment/ticket/legal policy, not orphaned indefinitely.
