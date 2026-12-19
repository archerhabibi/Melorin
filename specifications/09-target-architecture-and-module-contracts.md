# Target Architecture and Bounded Context Contracts

## 1. Architectural decision

Retain a Modular Monolith for the next major version. Current code already has strong module boundaries, shared infrastructure, adapters and worker separation. Splitting into microservices now would add distributed transaction, deployment and operational complexity before the domain contracts are stable.

The target is a **modular core with explicit application use cases, owned persistence, contract-based integrations and independent runtime processes**. API, worker and channel clients are delivery mechanisms over the same application layer.

## 2. Target dependency direction

```text
Delivery: HTTP API | Admin Web | Store Web | Telegram | Public API
                         |
                  Application Layer
             Use Cases | Commands | Queries
                         |
        Domain Policies | Aggregates | State Machines
                         |
             Owned Persistence Ports
                         |
            PostgreSQL | Redis | Object Store

External adapters: Payment Providers | VPN Panels | Telegram | Email | OCR
Async: Transactional Outbox -> Event Registry -> Workers -> Retry/DLQ
Cross-cutting: Identity | Authorization | Tenant Context | Audit | Telemetry
```

Dependency rule: outer layers depend inward. Domain policies do not import FastAPI, SQLAlchemy, Redis, ARQ, Telegram SDKs or provider SDKs.

## 3. Proposed bounded contexts

| Context | Owns | Public contract |
|---|---|---|
| Identity & Access | User, credentials, sessions, provider identities, admin grants | authenticate, refresh, revoke, link identity |
| Person Graph | Person, evidence, account linking/consolidation, wallet transfer orchestration | link, unlink, preflight, consolidate |
| Store Management | Store lifecycle, membership, reseller onboarding, bot binding | resolve store, manage membership, approve reseller |
| Catalog & Pricing | Products, bundles, coupons, price snapshots | browse, quote, validate coupon |
| Order Management | Order aggregate, state transitions, cancellation/return intent | create order, pay, cancel, complete |
| Finance | Wallet, double-entry ledger, financial posting, reconciliation | post transaction, transfer, reverse |
| Payments | Payment intents, provider attempts, receipts, bank SMS, refund orchestration | initiate, verify, review, refund |
| Allocation & Provisioning | Capacity reservation, server allocation, panel account creation | reserve, provision, reconcile outcome |
| VPN Account Lifecycle | Account state, renewal, expiry, usage, return eligibility | query, renew, suspend, return |
| Panel Registry & Adapters | Panel credentials, capabilities, provider normalization | execute capability, health check |
| Panel Operations | Panel admins, events, orphans, reconciliation, bulk ops, backup | operate, reconcile, bulk command |
| Loyalty | Points account/ledger, tiers, rewards | earn, reverse, redeem |
| Referral | Attribution, commission rules/ledger/clawback | attribute, accrue, reverse |
| Messaging | Notifications, Event Center, broadcasts, Telegram message policy | enqueue notification/broadcast |
| Support | Tickets, messages, attachments, SLA | open, reply, assign, close |
| Webhook Delivery | Endpoints, signatures, deliveries, retry | register, dispatch, redeliver |
| Reporting | Read models and exports | report query/export |
| Platform Governance | Admin console orchestration, audit, flags, settings | govern and inspect platform |
| Runtime & Operations | Outbox, schedules, backup, health, telemetry | run jobs, recover, report health |

## 4. Contract rules

- A module exposes application commands/queries; routers must not call another module's private service.
- Cross-context writes happen through a public command or domain event, never direct ORM mutation.
- A command returns a typed result with stable error codes.
- Domain events are facts; integration events are versioned public contracts.
- Event payloads contain identifiers and minimal facts, not serialized ORM objects or secrets.
- Cross-context orchestration uses a process manager/saga when more than one context has durable state.
- Queries can use optimized read models, but read models are not authoritative write stores.
- Provider adapters normalize provider-specific errors and outcomes into common result types.
- Every external call has timeout, retry classification, correlation ID and explicit unknown-outcome behavior.

## 5. Example application contract

```python
@dataclass(frozen=True)
class CreateOrder:
    store_id: UUID
    customer_id: UUID
    quote_id: UUID
    idempotency_key: str
    channel: SalesChannel

@dataclass(frozen=True)
class OrderCreated:
    order_id: UUID
    status: OrderStatus
    payment_action: PaymentAction
    correlation_id: str

class CreateOrderHandler:
    async def handle(self, command: CreateOrder) -> OrderCreated:
        # authorize, validate quote, reserve capacity/coupon,
        # persist order + outbox in one transaction
        ...
```

The example is illustrative target design, not an existing repository symbol.

## 6. Application and Unit of Work

- One application command owns one transaction boundary.
- Repositories never commit.
- Routers never commit.
- Domain policies are pure and deterministic.
- External calls are never held inside a database transaction.
- Outbox rows are committed in the same transaction as aggregate changes.
- Nested use cases share the caller's Unit of Work; they do not open hidden independent transactions.
- Transaction retries are allowed only for explicitly retry-safe operations.
- Read-only queries use explicit read sessions and cannot accidentally flush writes.

## 7. Persistence ownership and kernel

Replace the current global ORM model namespace gradually:
- Context owns its model definitions and migrations.
- Shared kernel is limited to IDs, clock, money/currency value objects, domain event metadata and common result/error types.
- No module may import another context's ORM model for writes.
- Cross-context references use IDs and ports; relational FK use is retained only where operationally beneficial and ownership is explicit.
- A generated schema catalog enforces table ownership and FK direction.

## 8. Event registry

Each event definition has:
`event_name, version, schema, owner, producer, consumers, retry_policy, ordering_key, retention, PII_classification`.

Required capabilities:
- schema validation at emit and consume;
- transactional outbox;
- leases and reclaim;
- bounded retries/backoff;
- dead-letter/quarantine;
- operator replay with permission and audit;
- event history and correlation;
- per-consumer idempotency;
- schema compatibility tests.

## 9. Runtime process boundaries

Deploy separately:
- HTTP API process;
- worker process (partitioned queues for critical finance/provisioning and low-priority notifications);
- Telegram main runner;
- reseller bot supervisor/fleet;
- scheduler/maintenance runner if ARQ lifecycle warrants separation;
- web applications/static delivery.

These are deployment boundaries, not independent microservices: they share application packages and PostgreSQL transactional ownership.

## 10. Architecture fitness functions

CI MUST enforce:
1. Domain import purity.
2. Router has no direct ORM writes.
3. Repository has no commit/rollback ownership.
4. Only finance context writes ledger tables.
5. Only identity/person contexts write identity graph tables.
6. Every tenant-owned table has a tenant policy declaration.
7. Every event has schema + consumer registry + idempotency test.
8. Every adapter passes common contract tests.
9. Every external side effect has timeout and unknown-outcome strategy.
10. API operations have permission metadata.
11. ORM table ownership is unique.
12. OpenAPI and client generation are reproducible.
