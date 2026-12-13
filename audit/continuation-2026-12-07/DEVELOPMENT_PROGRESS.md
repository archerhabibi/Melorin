# DEVELOPMENT_PROGRESS (as of 2026-12-10)

| Area | Implemented (per code) | Static-tested / read by me | Runtime-tested by me | Production-evidenced |
|---|---|---|---|---|
| Auth, sessions, admin 2FA, channel binding, per-admin IP allowlist | yes; access tokens now die with their login, credential changes need proof | read | test suite green (SQLite on my host; PostgreSQL by CI); allowlist, session-revocation and re-auth tests added | no |
| Payments (Zarinpal, manual card, destinations), refunds, reconciliation | yes | callback/adapter/reconcile read | suite green; 3 new callback tests; **fakes only, no real gateway** | no |
| Wallet and ledger (DB triggers/constraints) | yes | constraints read | PostgreSQL lane green | no |
| VPN panels (Sanaei, PasarGuard), webhook intake | yes | PasarGuard webhook read | suite green with fakes | no |
| Compose stack, Caddy, installer | yes | read; compose files validate | real Caddy probed; compose smoke (see evidence); deploy/restore shell tests green | docs claim a real host run (not reproduced) |
| CI/CD | yes | read | guards green | deploy job fails at SSH pre-check (previous report) |
| Backup/restore | yes; S3 endpoint passes the outbound policy | scripts read | restore-drill and retention shell tests green; policy tests added; no S3 drill | no |
| Frontends | yes | grep for XSS/token storage | lint, typecheck, format, 709 tests (admin-web 519, store-web 190) green; build and npm audit green on the earlier head (not re-run) | no |
| Migrations | single baseline | read | `upgrade head` + `alembic check` on PostgreSQL 16 | no |

Development in these sessions: the fixes listed in `AUDIT_FINDINGS.md` (branch `audit/pre-release-fixes-2026-12-07`).
