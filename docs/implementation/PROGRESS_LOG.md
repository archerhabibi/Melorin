# Progress Log — Melorin Store Finance & Purchase Redesign

## 2026-12-28 — Server baseline and specification
- MCP server endpoint responded successfully; working directory /opt/melorin.
- Docker Compose application/infrastructure services were reported running and healthy at inspection.
- Remote: https://github.com/archerhabibi/Melorin.git.
- Initial checkout detached at v0.6.0. Local branch feat/complete-store-finance-purchase-refund-redesign existed at the same commit; switched to it.
- Added Master Skill, six focused modules, canonical return policy and implementation tracking docs.
- Existing architecture docs confirm Core-first modular monolith, store-scoped wallets and ledger-based idempotent money changes.
- Existing customer return differs from the new approved policy: hard-coded 3 days, 5%, 3 returns per rolling 24 hours and full refund; no partial deduction or manager-pending workflow.
- Current return code: apps/api/melorin/modules/vpn_accounts/returns.py; apps/api/melorin/modules/orders/service/account_return.py; apps/api/melorin/modules/orders/service/refund.py; model in apps/api/melorin/kernel/models/vpn.py; tests in apps/api/tests/service/test_account_return.py.
- Main Store manual wallet adjustment was not found in admin routes/UI. Reseller customer adjustment already exists in apps/api/melorin/modules/reseller/routes/customers.py and is reused by reseller API; it uses ledger postings, wallet locking, idempotency and audit. Reuse its safe primitives, but do not expose reseller cash-account semantics in Main Store.
- Renewal grace is hard-coded as GRACE_DAYS=10 in apps/api/melorin/domain/renewal_policy.py and consumed by vpn_accounts/renewal.py and panelops/settings_drift.py. Dynamic policy must reach both customer eligibility and panel cleanup/drift calculations.
- Telegram /start currently sends welcome then calls cmd_home, producing a second dashboard message/inline menu. send_welcome already attaches the persistent reply keyboard; target is one welcome message only, preserving that keyboard.
- Telegram top-up sets FSM state to only receipt_payment via _set_state, replacing and losing existing purchase flow/coupon/username selection. Purchase quote currently shows package/destination/name and price/discount/total/wallet, but ordinary purchase invoice omits quota and duration. Top-up approval continuation needs a durable server-side intent, not only in-memory FSM.
- Website insufficient-balance action currently closes the modal and navigates to dashboard wallet, losing the active order dialog; preserve a server-side purchase intent and restore checkout after funding.
- Commit b956365a created: docs(redesign): add master skill and return policy. git diff --check passed before commit.
- Push attempt failed because the server has no GitHub HTTPS credentials and gh CLI is not installed. No remote branch was confirmed. Do not claim push success; configure a secure deploy key/credential helper or authenticated remote before push.
- No application code or schema changed; no migration run; no DB backup required in this docs/recon step. Tests not run.
- Next: inspect precise admin route composition and API permission model; design Main Store wallet adjustment using shared wallet service; trace payment approval notification path; then implement and test the first code slice. Before any migration, create and verify secure DB backup.


## 2026-12-28 — Main Store manual wallet adjustment vertical slice
- Added `modules/wallet/manual_adjustment.py` as the shared Core write path for manual customer wallet credit/debit. It enforces active membership in the exact store, uses wallet row locking and the immutable double-entry ledger, prevents overdraft, checks idempotency-key reuse, and records an audit event.
- Main Store uses its own `store:{id}:manual_wallet_adjustment` contra account; reseller adjustments continue using the reseller cash account.
- Refactored the existing reseller customer adjustment endpoint to delegate to the shared command while preserving its historical idempotency prefix, manual adjustment cap, actor type and audit action.
- Added admin GET/POST endpoints at `/api/v1/admin/users/{customer_id}/wallet`; write access maps to the `payments` permission area (Finance/Manager/Owner can write per existing role matrix; Support/Viewer read only).
- Added Main Store wallet balance and permission-gated manual credit/debit actions to the admin Users detail drawer. Amount, reason and explicit confirmation are required.
- Added service tests for credit, debit, overdraft refusal, store isolation, idempotent replay, key-reuse conflict, reseller contra-account compatibility and audit trail.
- Validation: 134 focused API/service/reseller HTTP/admin-access tests passed; another 116 route-binding/router-guard/admin-access/manual-wallet tests passed; admin web 20 tests passed; admin web lint, production build and TypeScript typecheck passed; Ruff passed; import-linter reports 9 contracts kept, 0 broken.
- Python test tools and Node tooling were installed only in disposable containers; the running API service was not modified. No database schema or migration changed. No live service was rebuilt/restarted.
- GitHub push remains blocked by absent HTTPS credentials; branch is local only until an approved credential is configured.

- Feature commit created: `ca678a6f feat(wallet): add main store manual customer adjustments`; worktree was clean after commit.
- Push retried after commit and failed with `could not read Username for 'https://github.com'`; GitHub connector is installed in ChatGPT but no GitHub action/tool is exposed to this server execution session. Remote branch is not confirmed.


## 2026-12-28 — Purchase continuity and Telegram UX
- Payment top-ups now accept typed `PurchaseIntentIn` and persist selection-only data in existing `Payment.meta`; no schema migration. Exact intent is part of idempotency replay comparison.
- Added owner/store-scoped `GET /stores/{store_id}/payments/{payment_id}/purchase-intent`; it only returns after success and expires after seven days.
- Payment success notification includes a Telegram `ادامه خرید` inline button when a purchase intent exists; outbox worker forwards reply_markup to Telegram.
- Main Telegram bot preserves FSM purchase selection/coupon/name during receipt upload; resume callback restores and re-quotes.
- Customer website persists the account/store-scoped intent in localStorage and payment attempt in IndexedDB; Wallet restores/polls after refresh/browser restart and offers Continue after approval. Requote and customer confirmation are mandatory; no automatic order/debit.
- Quote API now returns product name, traffic GB and duration days; bot invoice displays quota/duration from Core.
- Bare `/start` now sends only the welcome message; existing persistent bottom reply keyboard is retained; second `cmd_home` message removed.
- Purchase continuity tests cover payment intent persistence, changed-intent idempotency conflict, owner/success gate, worker inline button, Telegram FSM/resume/receipt and website top-up/resume/browser restoration.

## 2026-12-28 — Configurable renewal grace
- Changed default from 10 to 30 days. Added global `renewal.grace_days` SystemSetting (default 30; allowed 1..3650) and dedicated Admin Settings → Advanced control.
- Core renewal eligibility, offers, quote/order, account cards and PanelOps cleanup/drift now consume the same configured value. Panel retention floor is max(panel-specific retention, configured grace).
- No migration required; existing SystemSetting table stores the key.
- Tests cover default/custom 15-day behavior, boundaries, invalid settings, panel retention and drift.

## 2026-12-28 — Validation summary
- Backend focused suite: 224 passed. Main Telegram receipt-state suite: 4 passed.
- Admin web: ESLint and TypeScript passed; 624 tests passed; production build passed.
- Customer store web: ESLint and TypeScript passed; 220 tests passed; production build passed.
- Ruff passed; import-linter: 9 contracts kept, 0 broken. OpenAPI snapshot/API client regenerated and checked.
- PostgreSQL concurrency lane: 3 passed (wallet slice).
- No migration, DB mutation, live container rebuild/restart or deployment performed.
- GitHub push remains blocked by absent HTTPS credentials (`could not read Username`); branch/commits remain local and are not represented as remotely published.
