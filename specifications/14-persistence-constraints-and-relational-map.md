# Persistence Constraints and Relational Map

> This is a focused, source-verified subset for finance and order aggregates. It is not a complete data dictionary. FK delete actions, server defaults, nullable metadata and indexes for every table still require full metadata extraction.

## 1. Order aggregate

### orders
- Primary identity: inherited UUID `id`.
- Unique: `number`; composite unique (`user_id`, `store_id`, `idempotency_key`).
- Foreign keys: user_id -> users.id; store_id -> stores.id; product_id -> products.id; vpn_account_id -> vpn_accounts.id (use_alter); bundle_id -> bundles.id; selected_panel_id -> panels.id; allocated_server_id -> servers.id.
- Indexed columns: user_id, store_id, product_id, vpn_account_id, status.
- Monetary fields: unit_price, discount, total, reseller_cost as integer/BigInteger.
- Snapshot fields: pricing_snapshot JSON; product_snapshot JSON.
- Lifecycle fields: provisioning_attempts, needs_review, last_error, paid_at, completed_at.
- Idempotency key is nullable at the ORM level; API creation requires a header. Database behavior for NULL keys follows PostgreSQL unique semantics (multiple NULLs allowed).

### order_state_transitions
- FK order_id -> orders.id; index on order_id.
- Captures from_status, to_status, reason and actor_id.
- actor_id is not declared as a foreign key in the inspected model.

## 2. Payment aggregate

### payments
- Unique: (provider, external_ref); (user_id, store_id, idempotency_key).
- Checks: amount > 0; status in pending/awaiting_review/succeeded/failed/cancelled/refunded.
- FKs: user_id -> users.id; store_id -> stores.id; order_id -> orders.id; receipt_file_id -> file_objects.id.
- Indexed: user_id, store_id, order_id, status, receipt_file_id.
- provider, purpose, currency, external_ref, idempotency_key and metadata are persisted as strings/JSON.
- Nullable behavior and all server defaults should be confirmed from generated SQLAlchemy metadata.

### payment_attempts
- FK payment_id -> payments.id; index payment_id.
- action, result, data JSON; CreatedMixin timestamp.

### refund_operations
- Unique idempotency_key and unique payment_id; FK payment_id -> payments.id; FK store_id -> stores.id.
- Indexes: payment_id, store_id, composite status+lease_expires_at.
- Durable state: status, amount, currency, external_ref, attempts, lease owner/expiry, started/finished timestamps, last_error, requested_by, reason.

### payment_receipt_fingerprints
- FK payment_id -> payments.id with ondelete CASCADE; FK store_id -> stores.id.
- Index payment_id, SHA-256 and Telegram file_unique_id.
- SHA-256 and file_unique_id may each be null, but a row with both null is never written by application behavior.

### bank_sms_sources
- Unique store_id; FK store_id -> stores.id; index store_id.
- Stores bank, enabled/auto_verify flags, token_hash/token_hint, sender allow-list, settings JSON, last_received_at, updated_by.

### bank_sms_messages
- Unique (store_id, fingerprint); unique payment_id.
- FK store_id -> stores.id; source_id -> bank_sms_sources.id; payment_id -> payments.id.
- Indexes store_id, occurred_at, status.
- Captures direction, amount_rial, balance_rial, serial, sender, raw_text, status, match provenance and balance_gap.

## 3. Wallet and ledger

### wallets
- Unique (user_id, store_id, kind, currency).
- Check status in active/consolidated.
- FKs: user_id -> users.id; store_id -> stores.id; consolidated_into_id -> wallets.id.
- Indexed user_id and store_id.
- balance is a projection; source of truth is ledger_entries.

### ledger_transactions
- Unique idempotency_key.
- Partial unique index on reverses_id WHERE reverses_id IS NOT NULL.
- Check reverses_id IS NULL OR reverses_id <> id.
- FKs: store_id -> stores.id; reverses_id -> ledger_transactions.id.
- order_id and payment_id are indexed UUIDs in the inspected model but are not declared as FKs.
- actor_id is not declared as FK.
- kind, currency, memo and references identify the posting's purpose.

### ledger_entries
- FK transaction_id -> ledger_transactions.id; FK wallet_id -> wallets.id.
- Indexes transaction_id, account and wallet_id.
- Check amount <> 0.
- amount is signed BigInteger; balance_after nullable.
- A deferred PostgreSQL trigger is referenced in the model comment as the transaction-balance enforcement mechanism. Verify exact migration SQL and trigger timing.

## 4. Relationship overview

```mermaid
erDiagram
    USERS ||--o{ ORDERS : places
    STORES ||--o{ ORDERS : scopes
    PRODUCTS ||--o{ ORDERS : prices
    ORDERS ||--o{ ORDER_STATE_TRANSITIONS : transitions
    USERS ||--o{ PAYMENTS : initiates
    STORES ||--o{ PAYMENTS : scopes
    ORDERS o|--o{ PAYMENTS : may_fund
    PAYMENTS ||--o{ PAYMENT_ATTEMPTS : attempts
    PAYMENTS ||--o| REFUND_OPERATIONS : refund
    PAYMENTS ||--o{ PAYMENT_RECEIPT_FINGERPRINTS : fingerprints
    STORES ||--o{ BANK_SMS_MESSAGES : receives
    PAYMENTS o|--o| BANK_SMS_MESSAGES : matched_to
    USERS ||--o{ WALLETS : owns
    STORES ||--o{ WALLETS : scopes
    WALLETS ||--o{ LEDGER_ENTRIES : receives
    LEDGER_TRANSACTIONS ||--|{ LEDGER_ENTRIES : posts
    LEDGER_TRANSACTIONS o|--o| LEDGER_TRANSACTIONS : reverses
```

Diagram cardinalities are conceptual; where database uniqueness differs from conceptual cardinality, the explicit constraints above govern.

## 5. Required full extraction

For every mapped SQLAlchemy model, generate from `Base.metadata`:
- schema/table name and primary key;
- every column's SQL type, nullable, Python default and server default;
- every FK target, ondelete/onupdate, deferrability and use_alter;
- unique/check/exclusion constraints and partial indexes;
- relationship() target, cascade, passive_deletes, lazy strategy;
- migration revision that introduced/changed the object;
- test references and owning bounded context.

Do not hand-maintain this inventory when a reproducible metadata exporter can generate it in CI.
