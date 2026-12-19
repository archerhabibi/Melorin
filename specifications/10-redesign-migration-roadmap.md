# Redesign and Migration Roadmap

The product is unreleased and has no production users. Breaking changes, schema replacement and full architectural redesign are permitted. Preserve only validated business capabilities and valuable provider integrations; do not preserve accidental complexity for compatibility's sake.

## 1. Guiding decisions

- Keep Modular Monolith; do not introduce microservices as the first redesign step.
- Define target domain model and workflows before changing persistence.
- Replace legacy schema with a clean target schema if the model proves materially better; do not carry unnecessary compatibility columns.
- Use one transaction convention and one authorization/tenant policy framework.
- Make all financial and external side effects idempotent and reconcilable.
- Treat UI and Telegram as clients of application use cases.
- Build a complete automated acceptance suite before the first large refactor.

## 2. Priority order

| Priority | Workstream | Deliverable | Exit condition |
|---|---|---|---|
| P0 | Domain discovery | context map, glossary, state machines, decision log | every critical aggregate has an owner |
| P0 | Finance integrity | ledger contract, payment/refund state machines | duplicate/concurrent settlement tests pass |
| P0 | Tenant/access | policy model, scoped repositories, route permission metadata | cross-tenant matrix passes |
| P0 | Application/UoW | command/query handlers, single transaction owner | no router/service direct commit |
| P0 | Provisioning reliability | adapter contract, unknown outcome reconciliation | timeout cannot create duplicate panel account |
| P1 | Eventing | typed registry, outbox, lease, retry, DLQ, replay | all topics schema-tested and recoverable |
| P1 | Persistence ownership | context-owned tables/models/migrations | no unauthorized cross-context writes |
| P1 | Identity graph | user/identity/person semantics and merge workflow | merge/link idempotent and auditable |
| P1 | Store/reseller | tenant lifecycle and API key contract | store boundaries enforced consistently |
| P1 | API contract | OpenAPI operation catalog and generated clients | no untyped undocumented operation |
| P2 | Admin/worker decomposition | move orchestration to application contexts | admin is presentation/governance only |
| P2 | Read models | reporting projections and freshness policy | heavy reports do not load transactional path |
| P2 | Web/Telegram parity | flow matrix and channel adapters | same business rules across clients |
| P3 | Operations hardening | SLO, backup/restore, observability and deployment evidence | restore and failure drills pass |

## 3. Recommended implementation increments

### Increment A — Foundation
- Establish package boundaries and import rules.
- Add Money/Currency, Clock, ActorContext, TenantContext and typed Result/Error.
- Define UnitOfWork and repository protocols.
- Create transaction test harness with PostgreSQL.
- Add a baseline architecture test suite.

### Increment B — Finance and checkout vertical slice
- Implement quote -> order -> payment intent -> ledger settlement.
- Implement payment adapter contracts and callback verification.
- Implement idempotency storage and concurrent request tests.
- Implement refund as compensating ledger operation.
- Prove all failure modes with provider fakes and PostgreSQL concurrency tests.

### Increment C — Provisioning vertical slice
- Implement allocation reservation and provider adapter capability contracts.
- Implement provisioning attempt state machine and unknown outcome reconciler.
- Add outbox worker leases, retry and dead-letter.
- Prove panel timeout/crash recovery.

### Increment D — Identity and store access
- Implement authentication/session rotation.
- Implement authorization policy engine and tenant-aware repository layer.
- Implement store membership/reseller ownership.
- Implement identity link and person consolidation separately.
- Prove cross-store isolation.

### Increment E — Remaining contexts
- Catalog/coupons, VPN lifecycle, reseller settings, support, messaging, loyalty/referral, webhooks, reports and governance.
- Migrate one context at a time behind stable application contracts.

### Increment F — Clients and operations
- Generate API clients from OpenAPI.
- Rebuild Admin Web, Store Web and Telegram around use cases.
- Establish deployment/backup/restore/observability gates.

## 4. Clean-slate migration strategy

Because no user data must be preserved, prefer:
1. Freeze current source branch and tag a reference snapshot.
2. Create target architecture branch.
3. Build target schema and first migration from scratch.
4. Import only necessary seed/reference data (e.g., product templates) after review.
5. Use current code as behavioral reference and adapter implementation source, not as the target architecture.
6. Retire obsolete modules after feature parity and acceptance evidence.
7. Do not copy production secrets, sample tokens or real PII into fixtures.

If future test or demo data must be retained, define an explicit export/import contract and scrub secrets/PII.

## 5. Release gates

Release blocked until:
- PostgreSQL clean install and migration tests pass.
- Ledger invariant and reconciliation tests pass.
- Payment callback/refund replay and unknown-outcome tests pass.
- Tenant authorization matrix passes for all resource families.
- Provisioning adapter contract and timeout recovery pass.
- Outbox/DLQ/replay recovery drills pass.
- Backup restore includes DB, file storage and encryption keys.
- Security tests cover auth/session/TOTP/CSRF/SSRF/upload/secrets.
- Web and Telegram critical workflows pass E2E.
- OpenAPI and generated client artifacts are in sync.
- SLO, RPO/RTO, incident and support ownership are approved.

## 6. Decision log required

Create a decision record for:
- currency exponent and canonical amount units;
- wallet debt/negative balance policy;
- order/payment/refund state machines;
- quote validity and price lock;
- coupon reservation/release semantics;
- allocation reservation and capacity model;
- provider unknown outcome reconciliation windows;
- reseller credit/debt and commission model;
- Person vs User semantics and merge authority;
- tenant hierarchy and multi-store ownership;
- Telegram as first-class channel vs optional channel;
- data retention, audit retention and privacy deletion;
- report revenue recognition and business timezone;
- RPO/RTO and production topology.

## 7. Work not yet verified

This roadmap is design guidance, not evidence that the current code passes these gates. No runtime tests, load tests, PostgreSQL migration execution, provider sandbox tests or deployment/restore drills were run as part of this documentation pass.
