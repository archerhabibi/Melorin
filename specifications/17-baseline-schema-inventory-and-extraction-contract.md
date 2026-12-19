# Baseline Schema Inventory and Metadata Extraction Contract

## 1. Verified migration baseline

The current API Alembic directory contains one revision file:
- `apps/api/alembic/versions/0001_initial_baseline.py`
- revision: `0001_initial_baseline`
- `down_revision = None`

The migration source declares **82 tables** and, by static count of migration calls, **193 index creation calls**, **62 UniqueConstraint declarations** and **6 CheckConstraint declarations**. These are counts of explicit constructs in this migration source, not a substitute for inspecting the resulting PostgreSQL catalog (some constraints are represented by indexes, triggers or column-level declarations).

The baseline migration also creates PostgreSQL sequences `order_number_seq` and `ticket_number_seq`, append-only triggers for account-link audits and ledger records, and a deferred PostgreSQL constraint trigger that enforces balanced ledger postings at commit. SQLite test mode does not implement the deferred ledger trigger; the domain validator is used there.

## 2. Table inventory

The 82 tables declared by the baseline, grouped by domain:

### Illustrative domain grouping (not exhaustive)

### Platform, identity and access
- audit_events
- security_events
- feature_flags
- system_settings
- users
- persons
- identities
- store_memberships
- refresh_tokens
- verification_codes
- trusted_devices
- terms_acceptances
- admin_invites
- account_link_operations
- account_link_evidence
- account_link_audits
- account_consolidation_operations

### Stores, catalog and allocation
- stores
- products
- product_templates
- bundles
- bundle_products
- bundle_members
- store_products
- store_bundles
- store_bundle_prices
- servers
- panels
- panel_nodes
- panel_orphans
- file_objects

### Commerce, payments and finance
- orders
- order_state_transitions
- payments
- payment_attempts
- refund_operations
- payment_receipt_fingerprints
- wallets
- ledger_transactions
- ledger_entries
- wallet_transfers
- coupons
- coupon_redemptions
- bank_sms_sources
- bank_sms_messages
- account_returns
- test_account_grants

### VPN and panel operations
- vpn_accounts
- provisioning_attempts
- panel_events
- bulk_operations
- bulk_operation_items
- reconciliation_issues
- backup_runs

### Reseller and communications
- reseller_profiles
- reseller_applications
- api_credentials
- store_payment_configurations
- bot_store_bindings
- broadcasts
- webhook_endpoints
- webhook_deliveries
- notifications
- telegram_login_sessions
- telegram_event_destinations

### Loyalty, referral and support
- loyalty_accounts
- loyalty_programs
- loyalty_rewards
- loyalty_tiers
- loyalty_redemptions
- loyalty_transactions
- referral_relationships
- commission_rules
- commissions
- commission_clawbacks
- tickets
- ticket_messages
- admin_tasks
- panel_admins
- panel_admin_change_requests

**Important correction requirement:** this grouped list is a readable domain grouping, not a complete exact enumeration. The exact canonical set is the ordered 82-name list in the migration. In particular, do not add a table name based on a similar ORM class (for example `account_link_reviews`) unless it is present in the migration.

## 3. Exact ordered table set

```text
audit_events
backup_runs
bundles
feature_flags
outbox_events
panels
persons
security_events
system_settings
account_link_audits
bundle_members
panel_nodes
panel_orphans
products
servers
users
account_consolidation_operations
admin_invites
bundle_products
identities
identity_link_reviews
product_templates
stores
terms_acceptances
account_link_operations
api_credentials
bank_sms_sources
bot_store_bindings
broadcasts
bulk_operations
commission_clawbacks
commission_rules
coupons
file_objects
ledger_transactions
loyalty_accounts
loyalty_programs
loyalty_rewards
loyalty_tiers
notifications
orders
panel_admin_change_requests
panel_admins
referral_relationships
refresh_tokens
reseller_applications
reseller_profiles
store_bundle_prices
store_bundles
store_memberships
store_payment_configurations
store_products
telegram_event_destinations
telegram_login_sessions
tickets
trusted_devices
verification_codes
wallets
webhook_endpoints
account_link_evidence
admin_tasks
commissions
coupon_redemptions
ledger_entries
loyalty_redemptions
loyalty_transactions
order_state_transitions
payments
test_account_grants
ticket_messages
vpn_accounts
wallet_transfers
webhook_deliveries
account_returns
bank_sms_messages
bulk_operation_items
panel_events
payment_attempts
refund_operations
payment_receipt_fingerprints
provisioning_attempts
reconciliation_issues
```

## 4. Migration/model parity

The baseline migration's module docstring states that it was generated from current ORM metadata and verified by `tests/integration/test_migration_baseline.py`, which diffs the migrated database against models. The existence of that test and migration implementation is evidence of an intended parity guard; this documentation pass did **not** execute the test or create a fresh database.

Required CI checks:
1. Run migration from an empty PostgreSQL database.
2. Compare database catalog with SQLAlchemy metadata, including indexes, partial predicates, FK actions and constraints.
3. Run downgrade only in disposable test DB and verify all objects created by the baseline are removed.
4. Verify deferred ledger balance trigger at COMMIT and append-only triggers.
5. Check every model table maps to exactly one migration table and vice versa.

## 5. Required metadata export format

Generate a machine-readable artifact (JSON) from `Base.metadata` for every table with:
- table/schema name;
- column name, SQL type, nullable, primary-key position, Python default, server default, autoincrement;
- FK target, ondelete/onupdate, deferrable/initially, use_alter;
- unique/check constraints and partial/expression indexes;
- relationship target, cascade, passive_deletes, lazy mode;
- model class and bounded-context owner;
- migration revision and migration object name;
- tests that exercise the invariant.

The exporter must run in the same pinned dependency environment as the application and must not import optional provider SDKs or start external services. Its JSON output should be deterministic (stable sort order) and committed or published as a CI artifact.

## 6. Current limitations

This document does not claim that every column and relationship has been extracted. The 82 table names and migration-level counts are statically read from the baseline source. Complete nullability/default/FK/index/relationship extraction remains **PENDING**. The domain grouping above is editorial; the ordered list is authoritative for the migration source.
