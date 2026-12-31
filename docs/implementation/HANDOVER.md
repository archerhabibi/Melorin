# Handover — Melorin Store Finance & Purchase Redesign

## Start here
1. Read skills/melorin-complete-redesign/SKILL.md.
2. Read the relevant module file under skills/melorin-complete-redesign/modules/.
3. Read docs/designs/account-return-policy.md and docs/implementation/IMPLEMENTATION_PLAN.md.
4. Inspect Git status, branch and remote before edits.
5. Work in /opt/melorin; verify paths from current checkout.

## Current state
- Local branch: feat/complete-store-finance-purchase-refund-redesign.
- Latest local commit: b956365a (Master Skill and approved return policy docs).
- Push to origin failed: no GitHub HTTPS credential; no gh CLI. Remote publication remains pending.
- Core-first modular monolith must be preserved.
- Main Store manual wallet adjustment is absent from admin routes/UI search. Reseller adjustment exists in modules/reseller/routes/customers.py and reseller API reuses it.
- Renewal window is a hard-coded 10 days in domain/renewal_policy.py; panelops settings drift also consumes the constant.
- Main Telegram /start sends welcome plus cmd_home dashboard (two messages); send_welcome already attaches persistent reply keyboard.
- Telegram top-up replaces bot FSM state with receipt_payment and loses current purchase selections. Ordinary purchase quote omits traffic quota and duration. Website insufficient-funds action closes the order modal and navigates away.
- Existing customer return code has 3-day/5%-usage/3-per-24-hour rules and full refund. New approved partial-return policy is docs/designs/account-return-policy.md.
- No application code/schema changed and no migration run. Docker services were reported healthy at baseline inspection.

## Immediate next actions
1. Resolve GitHub push authentication securely; do not put a token in source or logs.
2. Inspect admin route composition/permissions and existing wallet ledger APIs.
3. Trace top-up approval notification and design durable checkout intent in Core.
4. Implement small tested slices in plan order.
5. Before first migration, create and verify secure DB backup and record evidence.

Do not claim features are implemented until code, tests and runtime verification prove it.


## Continuation update — 2026-12-28 (supersedes earlier implementation status above)

### Completed vertical slice: Main Store manual wallet adjustment
- Shared Core service: `apps/api/melorin/modules/wallet/manual_adjustment.py`.
- Main Store admin endpoints: `GET/POST /api/v1/admin/users/{customer_id}/wallet` in `apps/api/melorin/modules/admin/wallet_adjustments.py`.
- Admin Users drawer now displays Main Store wallet and offers manual credit/debit for admins with `payments:rw`; reason and explicit confirmation are required.
- Main Store uses its own balancing account `store:{store_id}:manual_wallet_adjustment`. Reseller uses its existing cash account and existing idempotency prefix, cap and audit action; reseller route now delegates to the same shared command.
- Permission mapping for this wallet path is `payments`: Finance/Manager/Owner can write under current role grants; Support/Viewer can read only.
- No migration/schema change; no live app container rebuild/restart.

### Verification evidence
- Focused API/service/reseller/admin-access/route-guard suite: 164 passed.
- Disposable PostgreSQL concurrency test: 3 passed, including concurrent Main Store debits preserving non-negative balance.
- Admin frontend: 20 tests passed; ESLint, TypeScript typecheck and production build passed.
- Ruff check/format passed; import-linter 9 contracts kept, 0 broken.
- Test/build dependencies were installed only inside disposable containers.

### Git and deployment state
- Work is on local branch `feat/complete-store-finance-purchase-refund-redesign`.
- Feature implementation commit: `ca678a6f` (`feat(wallet): add main store manual customer adjustments`).
- GitHub HTTPS push was retried after commit and is still blocked because this MCP server session has no Git credential (`could not read Username`) and `gh` CLI is unavailable. No remote push is claimed; local branch is ahead of its base and needs secure publication.
- No DB migration has been run, so no backup was required for this code-only slice. Before the first migration, use the repository's encrypted backup tooling (`melorin backup now` / documented backup workflow), verify the archive and restore drill, and record evidence.
- Do not deploy yet; continue with next planned slice only after a coherent commit is created and remote push credentials are resolved.

### Next steps
1. Publish local feature branch and commit `ca678a6f` through a secure GitHub credential/deploy-key mechanism.
2. Implement purchase-intent persistence/resumption across top-up in Telegram and website.
3. Implement configurable renewal grace period (existing hard-coded 10-day constant is in `apps/api/melorin/domain/renewal_policy.py`; both renewal eligibility and panelops settings drift consume it).
4. Implement the approved customer-return saga from `docs/designs/account-return-policy.md`; preserve exact account state/expiry on manager rejection.
5. Fix Telegram `/start` and invoice display, then run full integration/E2E and controlled deployment.


## Continuation update — 2026-12-28 (wallet, purchase continuity, renewal, Telegram UX)

### Branch and commits
- Working branch: `feat/complete-store-finance-purchase-refund-redesign`.
- Branch was created locally from the fetched `origin/main` at `af11ceb2`; it is not confirmed on GitHub.
- Main Store wallet implementation commit: `ca678a6f`.
- Documentation handover commit immediately after it: `9a4b7299`.
- Purchase continuity and Telegram UX commit: `47317270` (`feat(purchase): preserve checkout across wallet top-ups`).
- Configurable renewal commit: `420a860c` (`feat(renewal): configure post-expiry grace period`).
- Documentation/Skill updates are the remaining uncommitted files and will be committed separately.
- GitHub push remains blocked (`could not read Username for https://github.com`); no remote push is claimed. Configure a secure deploy key/credential helper before publication. Do not paste credentials into chat or commit them.

### Completed since previous handover
- Main Store manual wallet credit/debit via shared Core ledger command, admin API and Users drawer; reseller endpoint delegates to the same command with reseller-specific contra account and existing caps.
- Purchase intent is persisted in existing `Payment.meta` (no migration), idempotency-bound, owner/store-scoped and retrievable only after successful top-up for seven days. Telegram approval notification has a Continue button.
- Telegram preserves flow/coupon/name across receipt upload and reconstructs/re-quotes after Continue.
- Website persists purchase intent in localStorage, payment ID/idempotency state in IndexedDB, restores/polls after refresh/restart and offers Continue after approval. All resumed orders are re-quoted by Core and require explicit customer confirmation.
- Quote response includes product name, traffic GB and duration; Telegram invoice displays volume/duration. Bare `/start` sends one welcome message and preserves the existing bottom keyboard.
- Renewal grace default is 30 days and is configurable globally via `renewal.grace_days` in Admin Settings → Advanced (1..3650). Core and PanelOps use the same setting; panel retention cannot undercut the grace period.

### Validation evidence
- Backend focused suite: 224 passed; Main Telegram receipt-state suite: 4 passed.
- Admin web: 624 tests, lint, typecheck and production build passed.
- Store web: 220 tests, lint, typecheck and production build passed.
- Ruff passed; import-linter 9 contracts kept, 0 broken. OpenAPI/API client regenerated and checked.
- Disposable PostgreSQL concurrency lane: 3 passed.
- No migration, DB backup, live service rebuild/restart or deployment occurred.

### Remaining work
1. Review and commit the current purchase/renewal/Telegram working tree in small coherent commits; publish when secure GitHub auth exists.
2. Implement the approved Customer Return/Admin Refund policy from `docs/designs/account-return-policy.md`, including exact-state restore on abort/rejection, panel saga, partial ledger refund, reseller/referral/loyalty/coupon/reporting reversals, admin queue/settings and tests.
3. Run full monorepo API suite and E2E/failure-injection tests; then inspect backup tooling and take/verify a secure DB backup before any migration.
4. Only after review and backup evidence, build/restart affected experimental services and verify health, logs and end-to-end purchase/renewal/return flows.

### Important implementation caveat
- Purchase intent is currently stored in `Payment.meta` with a seven-day TTL, not in a separate PurchaseIntent table. If future requirements need multiple independent drafts, longer retention, admin reporting or lifecycle cancellation, reassess with an ADR before extending metadata further.
- Renewal grace is currently platform-wide, not per-store. Do not add per-store overrides without a product decision.
