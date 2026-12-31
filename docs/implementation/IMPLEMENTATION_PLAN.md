# Melorin Store Finance & Purchase Redesign — Implementation Plan

Branch: `feat/complete-store-finance-purchase-refund-redesign` (local only; remote push blocked by missing GitHub credentials)
Repository: https://github.com/archerhabibi/melorin
Working tree: `/opt/melorin`
Last update: 2026-12-28

## Goals
- Main Store manual wallet credit/debit for customers via admin UI and API.
- Preserve purchase intent across top-up and resume in website and main Telegram bot.
- Configurable expired-account renewal window; 30-day default, 1..3650 days.
- Customer partial return and separate full admin refund, using the approved policy in `docs/designs/account-return-policy.md`.
- Telegram `/start`: one welcome message only; persistent bottom reply keyboard remains.
- Telegram invoice shows package, option, quota and duration from Core.
- Preserve Core-first modular monolith; Core owns all commercial and financial decisions.

## 0. Baseline and safety
- [x] Inspect MCP connectivity, `/opt/melorin`, Git and running Docker services.
- [x] Fetch `origin/main` and create local branch `feat/complete-store-finance-purchase-refund-redesign` from current `origin/main` (`af11ceb2`).
- [x] Inspect Core-first architecture, admin permission mapping, wallet ledger and payment outbox.
- [x] Inspect return and renewal current behavior and identify hard-coded rules.
- [ ] Configure secure GitHub authentication and publish branch; HTTPS push currently fails with `could not read Username`; do not store PATs in repo or chat.
- [x] Confirm no DB migration was required by the completed wallet, purchase-continuity and renewal slices; no migration has run.
- [ ] Before the first migration, create a timestamped encrypted backup using repository tooling, verify it and record restore evidence.

## 1. Main Store wallet — complete
- [x] Shared Core wallet credit/debit command with StoreScope, wallet row lock, immutable double-entry ledger, store-specific contra account, reason, idempotency and audit.
- [x] Main Store admin GET/POST wallet API and permission-gated user-detail UI.
- [x] Refactor reseller adjustment endpoint to delegate to shared Core command while preserving reseller cash account, caps, idempotency prefix and audit action.
- [x] Service tests for credit/debit, overdraft, store isolation, replay, key reuse and audit.
- [x] Disposable PostgreSQL concurrency lane: concurrent Main Store debits cannot overdraw.

## 2. Purchase continuity — implemented and tested
- [x] Persist validated selection intent in existing `Payment.meta`; no migration.
- [x] Bind idempotency replay to exact purchase intent; changed intent under same key conflicts.
- [x] Add owner/store-scoped resume endpoint, only after top-up success, with 7-day intent TTL.
- [x] Payment success notification carries Telegram Continue button when intent exists.
- [x] Telegram preserves FSM selection through top-up/receipt and restores/re-quotes on callback.
- [x] Website preserves intent in account/store-scoped localStorage, stores payment ID in IndexedDB, restores after refresh/restart, polls approval and offers Continue.
- [x] Always re-quote in Core and ask customer to confirm; never auto-order after top-up.
- [x] API/worker/Telegram/web tests for ownership, success gate, idempotency, callback, receipt state and browser restoration.

## 3. Renewal — implemented and tested
- [x] Default grace period changed from 10 to 30 days.
- [x] Add global `SystemSetting` key `renewal.grace_days`, editable from Admin Settings → Advanced, integer 1..3650.
- [x] Core eligibility, renewal quote/order, account cards and panel cleanup/drift use the configured value.
- [x] Panel retention floor is max(panel-specific retention, platform grace) to prevent early deletion.
- [x] Tests cover default 30, custom 15, boundaries, invalid settings and panel drift.

## 4. Return and admin refund — pending implementation
- [x] Approved policy recorded in `docs/designs/account-return-policy.md` and dedicated Skill module.
- [x] Existing customer-return eligibility and execution paths located; legacy behavior in `vpn_accounts/returns.py` is 3 days/5%/3 per rolling 24 hours/full refund. Full financial/panel integration audit remains pending.
- [ ] Audit current panel disable/delete behavior, admin full refund, reseller commission, referral reward, loyalty points, coupon release and sales reporting.
- [ ] Implement configurable customer-return rules: 3 days, 5%, 200 MiB free, 2 automatic returns per rolling 30 days; third and later wait for admin.
- [ ] Preview partial refund, collect reason and explicit confirmation.
- [ ] Implement disable → final usage read → eligibility recheck → pending/admin approval → exactly-once partial refund → panel cleanup.
- [ ] Restore exact prior account state/expiry/usage snapshot on abort or manager rejection.
- [ ] Block renewal and duplicate return while pending.
- [ ] Reverse reseller cost proportionally; reverse referral/loyalty fully; release coupon; keep deducted amount in sales revenue.
- [ ] Keep admin full refund separate and block renewed-account refund cases as specified.
- [ ] Add admin queue/settings and bot/site UX; add concurrency/failure-injection/accounting tests.

## 5. Telegram UX — implemented and tested
- [x] `/start` sends exactly one welcome message; `send_welcome` retains the existing persistent reply keyboard; no second `cmd_home`.
- [x] Core quote includes product name, traffic GB and duration days.
- [x] Purchase invoice shows volume and duration from Core quote.
- [x] Top-up approval includes Continue action and restores selection.

## 6. Integration and deployment
- [x] Backend focused suite: 224 passed; Main Telegram tests: 4 passed.
- [x] Admin web: lint, typecheck, 624 tests and production build passed.
- [x] Store web: lint, typecheck, 220 tests and production build passed.
- [x] Ruff and import-linter: 9 contracts kept, 0 broken.
- [x] OpenAPI snapshot and generated API client refreshed and checked.
- [x] PostgreSQL concurrency lane: 3 passed.
- [ ] Run full monorepo API suite and E2E for purchase/renewal/refund before deployment.
- [ ] Test migrations on empty DB and backup-restored DB.
- [ ] Verify backup before live experimental migration.
- [ ] Build/restart only affected services after review; verify health/logs/smoke flows.
- [ ] Push all commits when secure GitHub authentication is configured.

No deployment or live service restart has been performed for these code slices.
