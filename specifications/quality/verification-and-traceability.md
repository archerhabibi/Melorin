# Verification, Acceptance and Traceability

## 1. Existing test shape

The inspected API test tree contains 321 test files across unit, service, HTTP, adapter, contract and PostgreSQL groups. Contract tests cover security, API, architecture, outbox payloads, wallet/ledger, idempotency, migrations, deployment, backup/restore, worker behavior, panel adapters and UI integration. Separate store-web tests and Playwright E2E tests cover customer/admin journeys.

A test count is not a quality score. Coverage, assertion quality, fixture realism, nondeterminism, mutation resistance and CI execution profile must be evaluated separately.

## 2. Verification levels

| Level | Purpose | Required evidence |
|---|---|---|
| Unit | Pure domain policy, formatting, validators | deterministic tests without external services |
| Service | Use-case orchestration and persistence | isolated DB/session fixtures |
| HTTP/API | auth, schemas, status codes, tenant scope | FastAPI client + contract assertions |
| Adapter contract | normalized provider semantics | shared contract suite per provider |
| PostgreSQL integration | locks, constraints, transactions, migrations | real PostgreSQL |
| Redis integration | rate limit, distributed lock, ARQ | real Redis |
| E2E | complete customer/admin/bot workflows | deployed-like environment |
| Operations | install, deploy, backup, restore, alerting | disposable host/staging evidence |

## 3. Mandatory test scenarios

- Cross-store and cross-user access denial for every tenant-owned resource family.
- Admin-channel and TOTP enforcement for all privileged route families.
- Idempotency under concurrent duplicate checkout, top-up, callback, refund and Telegram update.
- Ledger balance, deterministic wallet lock order and projection reconciliation.
- Outbox claim concurrency, lease expiry, duplicate handler execution and poison event behavior.
- Provider timeout/unknown outcome and remote reconciliation before retry.
- Migration from empty database and previous supported schema.
- Webhook SSRF/DNS rebinding and signature verification.
- Upload size/type/ownership and orphan cleanup.
- Bot supervisor isolation, token rotation and stale Core behavior.
- Backup restore with database, files and encryption keys.
- Frontend API schema drift, accessibility and browser error states.

## 4. Architecture fitness functions

CI MUST continuously enforce:
1. Import Linter contracts for domain/kernel/core/module layers.
2. No unapproved cross-module private imports.
3. No direct SQL writes from routers where application services own mutations.
4. No unbounded list endpoints or missing tenant filters.
5. No direct wallet balance mutation outside ledger service.
6. No payment/provider secret returned by API schema.
7. Every outbox topic has a payload schema and tests.
8. Every adapter implements shared contract tests.
9. Every migration applies on PostgreSQL.
10. Generated OpenAPI/client schema is current.
11. All critical workflows have idempotency and concurrency tests.
12. Coverage/type-check ratchets cannot silently weaken.

## 5. Requirement traceability

Maintain a machine-readable trace matrix with columns:
`requirement_id, requirement_text, status, source_paths, symbols, api_operation, data_models, test_paths, risk, owner, acceptance_evidence`.

Statuses: `implemented`, `partial`, `missing`, `target`, `open_decision`, `verified`. A requirement becomes `verified` only when its acceptance test runs in the intended environment and evidence is recorded.

## 6. Release readiness gate

A release candidate is blocked if:
- any P0/P1 security or financial invariant is violated;
- migration/restore evidence is absent;
- payment or provisioning unknown outcomes can duplicate external side effects;
- cross-tenant authorization tests fail;
- critical outbox topics have no handler or retry/recovery policy;
- critical admin operations lack audit evidence;
- production secrets/configuration are invalid;
- CI quality/contract tests are skipped without approved exception.

## 7. Known verification gaps from code inspection

- Only one baseline Alembic migration file appears in the current tree; confirm whether the schema is intentionally squashed and establish a clean upgrade test.
- UoW comments describe a gradual migration while many call sites still commit explicitly; finish and enforce one transaction convention.
- Outbox payload schema validation currently logs/counts runtime mismatches rather than rejecting emission; strengthen CI and decide runtime strictness.
- Existing import rules constrain dependencies but do not yet establish table ownership or prohibit all cross-module writes.
- Operational objectives (RPO/RTO, SLO, queue lag, restore time) are not set in source.
- Requirement-level traceability to exact API operations and individual test functions remains to be completed in a second mapping pass.
