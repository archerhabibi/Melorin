# Module Specification — Workers, Outbox and Scheduling

## 1. Responsibility

Worker is the asynchronous execution plane. It consumes durable outbox events, sends notifications/webhooks, provisions accounts, handles refunds and performs periodic reconciliation, reporting, expiry, identity maintenance, backup and panel operations.

Primary areas: `melorin.worker`, `core.events`, `kernel.models.system.OutboxEvent`, ARQ, Redis and PostgreSQL.

## 2. Scheduling model

ARQ cron schedules poll the outbox frequently and periodic jobs for daily reports, ledger audit, store digest, panel health/metrics/settings drift/admin sync, panel events, bulk operations, governance, event purge, VPN expiry/near-expiry, reconciliation, privacy retention, payment reconciliation and identity maintenance.

The database outbox remains the durable source of truth; ARQ supplies scheduling, retry isolation and horizontal worker execution.

## 3. Functional requirements

- **MEL-FR-WRK-001:** Every durable asynchronous business side effect MUST originate from an outbox event committed with its triggering transaction.
- **MEL-FR-WRK-002:** Claiming MUST use concurrency-safe row locks/leases so multiple workers do not process the same event simultaneously.
- **MEL-FR-WRK-003:** Expired processing leases MUST be recoverable after worker crash.
- **MEL-FR-WRK-004:** Event handlers MUST be idempotent and safe under duplicate execution.
- **MEL-FR-WRK-005:** Retry policy MUST distinguish transient, permanent and unknown outcomes and use bounded backoff.
- **MEL-FR-WRK-006:** Poison events MUST become visible for manual recovery; they MUST not retry forever without alert.
- **MEL-FR-WRK-007:** Job locks MUST use a shared distributed backend for cross-process exclusion.
- **MEL-FR-WRK-008:** Each job MUST have bounded concurrency, timeout, batch size and memory usage.
- **MEL-FR-WRK-009:** Cron schedule MUST declare timezone and daylight-saving semantics; UTC schedules translating to Tehran business day must be tested.
- **MEL-FR-WRK-010:** Worker heartbeat MUST represent actual scheduler/poll health, not merely process existence.
- **MEL-FR-WRK-011:** Job outcomes MUST expose counts, duration, failures, retries and last-success timestamps.
- **MEL-FR-WRK-012:** Graceful shutdown MUST stop new claims and allow in-flight operations to complete or release leases safely.

## 4. Event processing contract

Outbox event fields include topic, payload, status, attempts, available_at, locked_at, processed_at, last_error, dedup_key and correlation_id. Claiming is committed before execution. This creates at-least-once semantics: a worker may crash after a side effect but before marking the event processed. Each handler must therefore use an idempotency key or reconcile the remote outcome.

## 5. Acceptance scenarios

- Kill worker after claim; event returns to pending after lease expiry.
- Run two workers concurrently; a row is claimed by at most one worker at a time.
- Kill worker after provider success but before completion mark; retry detects the prior side effect.
- Redis unavailable in hosted environment; distributed-lock-dependent jobs fail closed and alert.
- A malformed event payload is rejected by CI schema tests and is visible in runtime metrics.
- A long-running provider call cannot starve the poll heartbeat or exhaust all worker slots.

## 6. Open decisions

Define per-topic retry policy, maximum attempts, dead-letter UI, event retention, queue lag SLO, ordering guarantees, job ownership and maintenance windows.
