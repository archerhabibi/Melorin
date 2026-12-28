---
name: melorin-complete-redesign
description: Continue the pre-release Melorin store-finance, purchase-continuity, renewal, refund and Telegram UX redesign from the live server checkout at /opt/melorin while preserving the Core-first architecture.
---

# Melorin Complete Redesign — Master Skill

## Mission
Continue the pre-release Melorin redesign from the actual server checkout at /opt/melorin and repository https://github.com/archerhabibi/melorin. Deliver production-grade behavior across Core, API, admin web, customer web, main Telegram bot and reseller surfaces. The project is unreleased and has no customers: breaking changes and full redesign are allowed when they improve correctness, security, maintainability or UX.

## Mandatory operating rules
- Work in /opt/melorin. Inspect actual Git state, code, deployment and database before assumptions.
- Preserve Melorin's Core-first modular-monolith architecture. Core owns business rules, authorization, transactions and database writes. API, admin/customer web and Telegram are adapters; never duplicate business rules in channels.
- The current repo uses apps/api/melorin; older notes may cite obsolete paths. Rediscover real paths before editing.
- Use branch feat/complete-store-finance-purchase-refund-redesign. Inspect local/remote state first; never overwrite unrelated work. Push every coherent small step. If HTTPS push fails for missing credentials, keep the work committed locally, record the exact blocker and ask for secure server-side GitHub authentication; never put a PAT in source, shell history or chat and never claim a local commit was pushed.
- Never commit .env, secrets, runtime data, backups or sensitive generated artifacts.
- Before any DB migration, create a timestamped secure backup with repository tooling, verify it, and record evidence. Do not migrate if verification fails.
- This is a live experimental installation. Inspect Docker Compose state before restart/build/deploy. Avoid destructive volume/database operations.
- Financial changes must use immutable ledger entries, DB transactions, row locks, constraints and idempotency. Redis locks alone are insufficient.
- External panel/network calls must not run inside long DB transactions. Use durable state machines, outbox/jobs, retries, reconciliation and compensating actions.
- Do not claim completion based on code edits alone. Run focused tests, quality gates, integration/E2E checks where practical, and record exact results.

## Architecture invariants
1. Core is the single source of business truth.
2. All customer operations are store-scoped; Main Store and reseller wallets/currencies remain isolated.
3. No duplicate debit, credit, refund, commission, reward reversal or panel action under retries, concurrent requests or double clicks.
4. Sensitive admin actions require server-side authorization and audit.
5. Preserve Core; refactor it when needed, but do not bypass or remove it.

## Focused modules
Read the matching file before implementing:
- modules/wallet.md — Main Store manual wallet credit/debit.
- modules/purchase-continuity.md — durable purchase intent and resume after top-up.
- modules/renewal.md — configurable expired-account renewal grace.
- modules/refund-and-returns.md — customer partial return and separate full admin refund.
- modules/telegram-ux.md — /start, persistent bottom keyboard and invoice details.
- modules/integration-testing.md — cross-channel acceptance and release gates.

## Canonical records
Maintain docs/implementation/IMPLEMENTATION_PLAN.md, ARCHITECTURE_DECISIONS.md, PROGRESS_LOG.md, TEST_REPORT.md and HANDOVER.md. Canonical refund policy: docs/designs/account-return-policy.md. Keep all records aligned.

## Current execution state (2026-12-28)
- [x] Actual `/opt/melorin` checkout, Docker services, Git remotes and Core-first code paths inspected.
- [x] Local branch `feat/complete-store-finance-purchase-refund-redesign` created from fetched `origin/main` at `af11ceb2`.
- [x] Main Store manual wallet credit/debit implemented and committed locally (`ca678a6f`).
- [x] Purchase continuity implemented across API, worker, Telegram and website; server-side intent is durable and resume re-quotes (`47317270`).
- [x] Renewal grace changed to configurable global 30-day default and admin UI control (`420a860c`).
- [x] Telegram bare `/start` one-message behavior and invoice volume/duration implemented in the purchase/UX commit (`47317270`).
- [ ] Customer partial returns/admin full-refund redesign remains the next major implementation.
- [ ] Branch push is blocked by missing HTTPS credentials (`could not read Username`); no remote publication is confirmed.
- [ ] No migrations or deployment/restarts have been performed.

## Execution phases
### 0 — Establish facts
- [x] Inspect Git status, branch, commits, remotes and CI context.
- [x] Read architecture docs, ADRs, OpenAPI, migration head and relevant tests.
- [x] Inspect running services and health.
- [x] Map current code paths and baseline tests for wallet, purchase, renewal and Telegram modules.
### 1 — Plan and branch
- [x] Create dedicated local branch from current origin/main.
- [x] Record decisions and dependencies in canonical docs.
- [x] Split wallet, purchase, renewal and Telegram work into separate coherent commit-sized slices.
- [ ] Configure secure GitHub authentication and publish the branch/commits.
### 2 — Implement
Completed: (1) Main Store wallet adjustment, (2) purchase continuity, (3) configurable renewal, (5) Telegram UX. Remaining: (4) customer returns/admin refunds, then (6) full integration and failure-recovery tests. Reorder only with documented repository evidence.
### 3 — Validate and deploy
- [x] Focused unit/service tests and PostgreSQL concurrency/idempotency tests for completed slices.
- [x] API/OpenAPI validation, frontend tests/builds and Telegram tests for completed slices.
- [ ] Run full monorepo API suite and cross-channel E2E/failure-injection tests after refund implementation.
- [ ] Test migrations on empty DB and backup-restored DB.
- [ ] Verify secure backup before any live experimental migration.
- [ ] Build/restart only affected services after review; verify health, logs and end-to-end flows.
### 4 — Handover
- [ ] Push all commits when secure credentials are available and update progress/test/handover records.
- [x] Keep exact branch, commit, test, deployment state and remaining tasks in `docs/implementation/HANDOVER.md`.

A module is complete only when Core behavior, authorization, persistence, API contract, all applicable UIs, failure recovery, tests and docs agree.
