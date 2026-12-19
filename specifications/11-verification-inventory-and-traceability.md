# Verification Inventory and Requirement-to-Test Map

## 1. Repository test inventory

At the inspected branch tree:
- 320 Python files under `apps/api/tests/`.
- API test groups: unit 90, service 52, HTTP 39, PostgreSQL 18, adapter 19, contract 95, plus 7 root fixtures/helpers.
- A broader repository-wide `test*.py` path filter returned 339 files; this includes test files outside `apps/api/tests`. Counts refer to files, not individual test cases.
- Tests have been inventoried from the tree; they were not executed during this documentation pass.

## 2. Critical requirement trace map

| Requirement area | Existing high-value test references | Verification still required |
|---|---|---|
| Finance ledger | `contracts/test_finance_ledger_contract.py`, `contracts/test_domain_pricing_wallet.py`, `postgres/test_ledger_db_constraints.py`, `service/test_wallet_ledger_db.py` | Confirm all ledger invariants, currency and reversal properties under concurrent transactions |
| Payment callbacks | `contracts/test_payment_callback_origin.py`, `contracts/test_payment_currency_contract.py`, `http/test_wallet_payments_http.py`, `postgres/test_receipt_payment_race.py` | Duplicate callback, callback authenticity, unknown provider outcome and callback concurrency |
| Order idempotency | `contracts/test_order_idempotency_contract.py`, `postgres/test_order_idempotency_postgres.py`, `postgres/test_order_coupon_race_postgres.py` | Same-key/different-payload behavior and concurrent order creation |
| Refunds | `postgres/test_refund_concurrency_postgres.py`, `postgres/test_referral_offset_refund_postgres.py`, `postgres/test_reward_refund_race_postgres.py`, `service/test_wallet_reversal_once.py` | Unknown gateway refund outcome, partial refund and repeated refund reconciliation |
| Authorization | `http/test_authz_matrix.py`, `contracts/test_operational_endpoints_auth.py`, `contracts/test_admin_2fa_security.py` | Resource-family completeness and role/permission mutation during active session |
| Tenant isolation | `contracts/test_reseller_store_scope.py`, `http/test_store_scoped_coupons.py`, `http/test_store_scoped_referral_program.py`, `http/test_reseller_routes_http.py` | Enumerate every tenant-owned table/query and test guessed identifiers across stores |
| Identity graph | `http/test_identity_linking_http.py`, `http/test_identity_consolidation_http.py`, `http/test_identity_reauth_strong_http.py`, `postgres/test_identity_password_races_postgres.py` | Merge crash recovery, concurrent identity uniqueness and wallet transfer completeness |
| Provisioning | `service/test_provisioning_db.py`, `unit/test_order_delivery_post.py`, `unit/test_order_rewards_and_vpn_states.py`, `adapters/test_provider_adapters.py` | Provider timeout after remote success and remote reconciliation before retry |
| Panel adapters | `adapters/test_pasarguard_adapter_contract.py`, `adapters/test_sanaei_adapter_contract.py`, `adapters/test_provider_adapters.py` | Same contract suite across every provider and every declared optional capability |
| Outbox/events | `contracts/test_event_payload_schema.py`, `service/test_event_center.py`, `service/test_event_center_extra_topics.py` | Lease expiry, DLQ, replay authorization, per-consumer idempotency and event version compatibility |
| Webhooks | `unit/test_webhook_delivery_url_policy.py`, `unit/test_webhook_signing_backoff_ssrf.py`, `unit/test_webhook_event_id_and_payment_id_hardening.py`, `service/test_webhooks_service_db.py` | DNS rebinding at connection time, delivery crash after receiver acceptance and redelivery policy |
| Reseller lifecycle | `contracts/test_reseller_applications.py`, `contracts/test_reseller_supervisor.py`, `contracts/test_reseller_multistore_bot.py`, `service/test_identify_reseller_lifecycle.py` | Stale configuration behavior, bot-token rotation, suspended store and runner isolation |
| Schema/migrations | `postgres/test_migration_baseline.py`, `contracts/test_lint_gate_and_pg_migration.py`, `contracts/test_install_and_migration_regressions.py` | Clean database install, migration upgrade from supported prior release and schema downgrade/forward repair |
| Backups/operations | `contracts/test_backup_runtime_boundary.py`, `contracts/test_restore_observability_auth_regressions.py`, `contracts/test_offsite_backup_optional_install.py` | Actual restore drill with files and encryption keys; record measured RPO/RTO |
| Security/uploads | `unit/test_auth_hardening.py`, `unit/test_upload_and_webhook_signature_hardening.py`, `contracts/test_log_redaction.py` | Fuzzing, secret scanning and abuse-rate testing |

## 3. Test quality requirements

- Every requirement must link to one or more tests by stable test node ID, not merely a filename.
- Tests must identify whether they prove a unit rule, integration contract, persistence invariant or end-to-end business outcome.
- PostgreSQL concurrency behavior must be tested against real PostgreSQL, not SQLite substitutes.
- Redis rate limits, locks and ARQ behavior must be tested against real Redis in integration CI.
- External provider tests must use deterministic fakes for failure modes and sandbox tests for contract compatibility.
- Critical financial/provisioning tests should use property-based and fault-injection strategies where appropriate.
- CI must publish test node IDs, environment, commit SHA, duration, retries and failure artifacts.
- A flaky test cannot be treated as passed merely because a retry succeeded; flakiness is a quality defect with an owner.

## 4. Missing traceability artifacts

Create a generated matrix:
`requirement_id, source_path, source_symbol, operation_id, aggregate, table, test_node_id, test_level, CI_job, last_verified_commit, evidence_uri, owner`.

A requirement's status may move to `verified` only when its referenced test runs successfully in the intended environment. A test existing in the repository is not proof that the requirement is implemented or verified.
