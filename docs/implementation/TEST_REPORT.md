# Test Report — Melorin Store Finance & Purchase Redesign

## 2026-12-28 — Documentation/specification step
- Application code changed: no.
- Database schema changed: no.
- Migration run: no.
- Focused application tests: not run; documentation-only change.
- Docker Compose inspection: all listed application and infrastructure services reported running/healthy.
- This is not a feature test pass; implementation remains pending.


## 2026-12-28 — Main Store manual wallet adjustment
- Application code changed: yes; wallet service, admin API router/permission mapping, reseller shared-path refactor, admin Users UI.
- Database schema/migration: unchanged; no migration run.
- Final focused API/service/reseller/admin-access/route-guard suite: 164 passed.
- Disposable PostgreSQL concurrency lane: 3 passed (Main Store concurrent debit cannot overdraw; existing reseller concurrency regressions preserved).
- Admin web `tests/data-screens.test.jsx`: 20 passed.
- Admin web ESLint: passed (zero warnings).
- Admin web production build: passed.
- Admin web TypeScript typecheck: passed.
- Ruff on changed Python files: passed.
- Import-linter: 9 contracts kept, 0 broken.
- Disposable containers used for Python test tooling and Node build; running app containers were not changed.
- Not yet run: PostgreSQL-specific Main Store concurrency race test, complete monorepo suites, E2E purchase/renewal/refund/Telegram tests, deployment/runtime verification.


## 2026-12-28 — Purchase continuity, renewal and Telegram UX
- Backend focused renewal/payment/panel/admin/Telegram suite: 224 passed.
- Main Telegram receipt/state-preservation tests: 4 passed.
- Admin web: ESLint passed; TypeScript typecheck passed; 624 tests passed; production build passed.
- Customer store web: ESLint passed; TypeScript typecheck passed; 220 tests passed; production build passed.
- Ruff check passed on changed Python files. Import-linter: 9 contracts kept, 0 broken.
- OpenAPI snapshot refreshed; generated API client rebuilt; `scripts/gen_api_client.py --check` passed.
- Disposable PostgreSQL wallet concurrency lane: 3 passed (including no Main Store overdraft under concurrent debit).
- Database migration: none. DB backup not required for these code-only/no-migration slices.
- Deployment: none; running application containers were not rebuilt or restarted.
