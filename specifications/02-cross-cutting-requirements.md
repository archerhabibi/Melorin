# Cross-Cutting Requirements

## 1. Security and identity context

- **MEL-SEC-CORE-001:** Every protected request MUST resolve the actor from a verified token/session; client-provided user or role identifiers MUST be ignored for authorization.
- **MEL-SEC-CORE-002:** Access and refresh sessions MUST be bound to channel and store context. A token without a valid channel binding MUST be rejected.
- **MEL-SEC-CORE-003:** Admin privileges MUST require both a privileged account and an admin-channel session; admin access MUST require TOTP and honor account/global IP restrictions when configured.
- **MEL-SEC-CORE-004:** Secrets MUST be encrypted at rest using managed key rotation; secret-bearing values MUST never be returned by generic settings endpoints or written to logs/audit payloads.
- **MEL-SEC-CORE-005:** Password verification MUST use a memory-hard password hash with bounded concurrency, safe legacy upgrade and timing-resistant handling for unknown accounts.
- **MEL-SEC-CORE-006:** Rate limits for authentication and sensitive operations MUST be coordinated across API processes. Hosted environments MUST fail closed if the configured Redis coordination service is unavailable.
- **MEL-SEC-CORE-007:** Outbound HTTP and webhook URLs MUST be validated against SSRF, unsafe schemes, private/reserved IPs, DNS changes and redirect-based bypasses.
- **MEL-SEC-CORE-008:** Uploads MUST enforce size/type/purpose checks, ownership and storage lifecycle; uncommitted/rejected files MUST be cleaned up.
- **MEL-SEC-CORE-009:** Logs MUST redact tokens, passwords, bot credentials, gateway secrets, receipt content and sensitive request data.
- **MEL-SEC-CORE-010:** Security-sensitive and privileged actions MUST produce structured audit/security events.

## 2. Multi-tenant isolation

- **MEL-DATA-TEN-001:** Every customer-owned resource MUST be scoped by both `user_id` and `store_id` when both dimensions exist.
- **MEL-DATA-TEN-002:** StoreScope MUST be the standard mechanism for customer list, get, update and row-lock queries. Cross-tenant IDs MUST return the same not-found behavior as missing IDs.
- **MEL-DATA-TEN-003:** Reseller owner operations MUST be scoped to the owner's store; owner privileges MUST NOT imply platform-admin privileges.
- **MEL-DATA-TEN-004:** Admin cross-store operations MUST use explicit admin authorization and must not reuse customer/owner scope implicitly.
- **MEL-DATA-TEN-005:** Background jobs MUST carry explicit store/resource identifiers and revalidate ownership/state before mutation.
- **MEL-DATA-TEN-006:** Every new tenant-owned table MUST document tenant key(s), owner, retention and query-scope policy.

## 3. Financial correctness

- **MEL-DATA-FIN-001:** Financial postings MUST balance per currency and transaction.
- **MEL-DATA-FIN-002:** Ledger entries MUST be append-only; corrections MUST be represented by reversal/compensating postings, not destructive edits.
- **MEL-DATA-FIN-003:** Wallet balance MUST be treated as a projection of ledger state and reconciled periodically.
- **MEL-DATA-FIN-004:** All balance mutations MUST lock wallet rows in a deterministic order and enforce minimum-balance/credit rules within the transaction.
- **MEL-DATA-FIN-005:** Idempotency keys MUST be unique in the relevant business scope and bound to a normalized request fingerprint.
- **MEL-DATA-FIN-006:** Payment callbacks, bank-SMS matches, receipt approvals, refunds and reward settlements MUST be replay-safe.
- **MEL-DATA-FIN-007:** Currency, amount units, rounding and provider destination compatibility MUST be explicit at API and persistence boundaries.
- **MEL-DATA-FIN-008:** Unknown remote payment outcomes MUST enter reconciliation/manual review and MUST NOT be retried as if definitively failed.

## 4. Consistency and event processing

- **MEL-INT-EVT-001:** A business event that follows a committed transaction MUST be written to the transactional outbox in that same transaction.
- **MEL-INT-EVT-002:** Event topic and payload schemas MUST be versioned and validated in CI; malformed payloads MUST fail the relevant test/quality gate.
- **MEL-INT-EVT-003:** Consumers MUST be idempotent and tolerate duplicate delivery, worker restart and lease expiry.
- **MEL-INT-EVT-004:** Retry policies MUST distinguish transient, permanent and unknown outcomes, with backoff, max-attempt policy and dead-letter/manual recovery.
- **MEL-INT-EVT-005:** Events MUST include correlation/causation identifiers where useful and MUST avoid secrets/PII unless explicitly required.
- **MEL-INT-EVT-006:** Event ordering guarantees MUST be explicit per aggregate; global ordering MUST NOT be assumed from a polling worker.

## 5. API and error semantics

- All API inputs MUST be bounded and validated; list endpoints MUST paginate and cap page sizes.
- APIs MUST use stable error codes and predictable HTTP status mapping. Validation, authorization, dependency outage, conflict and unknown external outcome must remain distinguishable.
- Responses MUST not disclose whether a foreign user's or store's object exists.
- Mutating operations with external side effects MUST expose idempotency semantics.
- OpenAPI MUST be generated from the same API implementation used at runtime; generated clients MUST be checked for drift.
- Public, customer, reseller, internal-service and admin routes MUST be separately classified and tested for authentication/authorization requirements.

## 6. Reliability and observability

- Liveness MUST indicate process health; readiness MUST include critical dependencies and worker health as appropriate.
- Every request/job should have correlation ID; logs, traces, metrics and audit events should share it when feasible.
- Metrics MUST have bounded-cardinality labels; never use raw user IDs, tokens, arbitrary URLs or account names as labels.
- Alerts MUST map to actionable runbooks and severity/owner.
- Worker jobs MUST have bounded execution time, concurrency and external-call timeout.
- Deployments MUST use graceful shutdown and readiness gates; migrations MUST complete before dependent services accept traffic.
- Backup MUST be encrypted, off-host copy SHOULD be supported, retention MUST be bounded, and restore drills MUST verify usable recovery rather than file existence alone.

## 7. Performance and capacity

- Database connection pools, worker concurrency, KDF concurrency, upload size, page size, provider timeouts and bulk-operation batch size MUST have explicit limits.
- Expensive OCR, provider synchronization, reporting aggregation and bulk actions SHOULD run asynchronously.
- High-volume list and search paths MUST have indexes aligned with tenant filters and ordering.
- Performance objectives (p95 latency, throughput, queue lag, reconciliation age, restore time) remain open decisions and MUST be set before production release.

## 8. Localization, privacy and accessibility

- User-facing errors and operational labels should be localized consistently; domain errors should be stable codes with localized presentation.
- Personal data collection, account linking, receipt storage, support attachments, audit retention and privacy deletion need a documented lifecycle.
- Accessibility requirements for keyboard navigation, contrast, screen readers and responsive behavior must be defined and tested for both web applications.
