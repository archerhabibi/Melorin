# System Architecture — Code-Derived

## 1. Architectural style

The backend is a **modular monolith with asynchronous workers and separate channel/client processes**. The API and worker share one Python application package and persistence model. Business logic is divided into domain rules, feature modules, provider adapters and transport-facing routers. Web and Telegram applications are separate deployable clients. External systems are accessed through adapters or explicit integration boundaries.

This is not currently a collection of independently deployable domain microservices. The database is shared by the API and worker. The reseller bot supervisor is a separate process that obtains bot configurations from Core.

## 2. Runtime topology

Logical topology:

```text
Customer Browser ─────┐
Admin Browser ────────┼── HTTPS / Core API ── PostgreSQL
Main Telegram Bot ────┤         │                 │
Reseller Bot Fleet ───┘         ├── Redis          └── transactional outbox
                                │                         │
                                ├── Payment Providers     ▼
                                ├── VPN Panels          ARQ Worker
                                ├── Telegram API          ├── provisioning
                                ├── Google OIDC           ├── notifications
                                ├── SMTP / OCR            ├── reconciliation
                                └── S3-compatible         ├── webhooks
                                                          └── scheduled jobs
```

The exact network exposure and service set are deployment-profile dependent. Docker Compose defines PostgreSQL, Redis, one-shot migration, API, worker, Telegram runners, web frontends and operational services. Verify actual compose profiles and service definitions before treating this diagram as a complete deployment inventory.

## 3. Backend layers and dependency rules

### 3.1 Domain — `melorin.domain`
Pure business rules and value transformations: pricing, ledger balancing, order state, renewal policy, account/person linking policy, webhook URL policy, messaging policy, time helpers and other deterministic rules.

**Requirement:** domain code MUST remain independent of database, framework, transport, worker and integration modules. It SHOULD accept simple values and return decisions/results. Side effects belong in application services.

### 3.2 Kernel — `melorin.kernel`
SQLAlchemy declarative base, mixins and ORM models grouped by persistence concern (identity, person, stores, catalog, orders, payments, wallet, VPN, notifications, loyalty, referrals, tickets, webhooks, system and bundles).

**Requirement:** kernel MUST be the bottom persistence layer and MUST NOT import feature modules or application services. ORM models describe persistence; they MUST NOT become the only location for business policy.

### 3.3 Core — `melorin.core`
Shared runtime infrastructure: settings, DB/session, UoW, dependencies/auth, channel context, store scope, crypto/security, HTTP clients, Redis, rate limiting, middleware, errors, audit, events/outbox, storage, health, logging, metrics, tracing, flags, settings and integration configuration.

**Requirement:** core MUST provide reusable infrastructure primitives and cross-cutting enforcement, not accumulate feature-specific business workflows.

### 3.4 Feature modules — `melorin.modules.*`
Application/domain orchestration grouped by capability: identity, catalog, orders, payments, wallet, VPN accounts, panel integrations, panel operations, reseller, admin, loyalty, referral, notifications, tickets, broadcast, Event Center, reports, webhooks and channel gate.

**Requirement:** modules own use cases, authorization-aware queries, schemas and route composition. Cross-module calls MUST use documented public services/ports rather than reaching into arbitrary internals. Import Linter's layer contract is an executable architectural guard and MUST be maintained as the module graph evolves.

### 3.5 Channels and clients
`melorin.channels.telegram` contains Telegram-facing auth/web/OIDC adapters. Separate Telegram runner applications handle update polling and UI composition. Web clients consume Core API through the generated/shared API client.

**Requirement:** channel clients MUST NOT duplicate authoritative business rules, permission checks, pricing, ledger operations or provisioning decisions.

### 3.6 Worker
ARQ/Redis schedules and runs jobs. PostgreSQL outbox rows remain the durable source of truth for asynchronous business events; worker claims leased rows and dispatches idempotent handlers.

**Requirement:** a worker restart or duplicate delivery MUST NOT lose a committed business event or repeat a non-idempotent side effect.

## 4. Main dependency direction

Expected dependency direction:

```text
Transport / Routers
        ↓
Application Feature Modules
        ↓
Domain Rules + Kernel Models + Core Ports
        ↓
Framework / Database / External Provider Implementations
```

The current Import Linter configuration includes forbidden-import contracts for domain, kernel and core, a layered module graph, one-way catalog allocation layering, panelops-to-vpn lifecycle access restrictions, and admin-to-provider restrictions. Those contracts are part of the architecture specification and should be expanded where necessary, not bypassed.

## 5. Transaction and asynchronous boundaries

- Request-scoped SQLAlchemy sessions are provided by `core.db.get_session`; uncommitted work is rolled back at request completion.
- `core.uow.unit_of_work` is the intended transaction boundary, but comments in source indicate legacy explicit commits remain in many call sites. This is a migration-in-progress and should be tracked.
- `core.events.emit` writes an OutboxEvent in the caller's transaction.
- Worker claims rows with row locks/leases, commits claims, then processes them.
- Outbox delivery is at-least-once; event handlers and outbound receivers need idempotency keys and bounded retry policy.
- Provider calls must not hold database transactions/locks longer than required. Use explicit intent/claim state, remote call, and result-finalization transactions.
- Financial state and outbox event creation must be atomic.

## 6. Integration boundaries

### Payment adapters
A payment adapter creates intents, verifies callbacks, queries status, refunds and normalizes provider statuses. Provider-specific errors must distinguish permanent, transient and unknown outcomes. An unknown intent-creation result is not safe for blind retry.

### VPN panel adapters
A panel adapter exposes normalized account operations and capability flags. Provider capabilities are opt-in. Adapters must classify errors as transient/permanent/unknown and must not pretend unsupported operations exist.

### Webhooks
Outbound webhooks are store-owned endpoints, event-filtered, signed, retried and protected against SSRF/DNS rebinding. Delivery state is durable and observable.

### Other integrations
Google/Telegram identity, SMTP, OCR and S3 backup configuration is stored in protected integration settings. Secrets must be encrypted and write-only in admin APIs.

## 7. Architecture quality attributes

- **Isolation:** store and user scope enforced in Core, independent of client.
- **Durability:** database transaction plus outbox for side effects.
- **Extensibility:** adapters and capability contracts for external providers.
- **Resilience:** retries only when safe; unknown outcomes go to reconciliation.
- **Security:** secret handling, TLS/egress policy, rate limiting, admin 2FA, audit and redaction.
- **Testability:** pure domain rules, fake/mock adapters in development, contract and PostgreSQL tests.
- **Operability:** metrics, health/readiness, heartbeat, alerts, backup/restore drills and deploy verification.

## 8. Architecture risks / decisions to resolve

1. **Modular monolith boundaries:** import rules are valuable but do not by themselves guarantee runtime transaction boundaries, data ownership or service API stability.
2. **Shared database:** all modules and workers can reach the same tables; define module ownership and prohibit uncontrolled cross-module writes.
3. **Outbox event schema:** payload validation currently logs/counts schema problems rather than rejecting emission. Decide whether unknown/malformed topics should fail in tests, staging and production.
4. **Session/UoW migration:** establish one transaction convention and remove ambiguous manual commits incrementally.
5. **Provider network policy:** current panel egress policy requires HTTPS/public DNS in hosted environments; decide whether private-network panel deployments are a supported product requirement.
6. **Schema evolution:** the current migration tree has one baseline migration file. Adopt forward-only, reviewed incremental migrations and documented recovery/rollback strategy before release.
7. **API composition:** `app.py` directly assembles many routers. Consider a versioned API composition registry or route manifest with automated collision and authorization checks.
8. **Module ownership:** define an explicit owner for each table, event topic, public service and API route to prevent circular dependencies and hidden coupling.
