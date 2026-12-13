# AGENT_HANDOFF — Melorin (sessions of 2026-12-07 to 2026-12-10)

## Inherited
Public repo `archerhabibi/melorin-py`, `main` @ `2acf283`, unreleased. An earlier audit program (`audit/`, `BUG-REGISTRY.md`) and `TODO.md` claim most findings are fixed.

## What was done
1. Static audit (first session), then a real runtime baseline on a disposable host: full CI lanes, migrations, guards, frontends (`AUDIT_TEST_EVIDENCE.md`).
2. Fixes on the new branch `audit/pre-release-fixes-2026-12-07` (never `main`): R-01 (visibility), R-02, R-04, R-05, R-06, R-07, R-08, R-09, R-11, R-12, R-14; R-13 (2FA re-key needs the current code; the password needs the current password or a mailed code), R-03 (the access token dies with its login), R-10 (S3 endpoint outbound policy), R-15 (store-web refresh race), all in the second pass after the owner allowed breaking changes (`AUDIT_FINDINGS.md`). A second review pass (2026-12-09) over wallet, orders, tickets, Google login and bank-SMS found nothing else.
3. Changed files: `modules/payments/service.py`, `domain/messaging_policy.py`, `core/deps.py`, `modules/reseller/api_keys.py`, `modules/admin/coupons.py`, `modules/identity/routes/account.py`, `modules/identity/schemas.py`, `domain/admin_access.py`, `apps/admin-web/src/app/adminAccess.ts`, `core/security.py`, `core/channel.py`, `core/integrations.py`, `core/config.py`, `domain/backup_endpoint.py` (new), `modules/identity/logins.py` (new), `modules/identity/service.py`, `modules/identity/admin_team.py`, `modules/identity/account_linking/{linking,router}.py`, `modules/admin/integrations/backup_s3.py`, `worker/jobs_backup.py`, `apps/store-web/src/{Dashboard.tsx,useCoreFetch.ts}`, `infra/Caddyfile`, `docs/12-…`, `docs/18-…`, and tests (`tests/service/test_payments_service_db.py`, `tests/unit/test_admin_ip_allowlist.py`,
   `tests/unit/test_source_helper_paths.py` (new), `tests/unit/test_messaging_policy.py`, `tests/http/test_admin_ops_http.py`, `tests/http/test_identity_account_http.py`, `tests/http/test_admin_customer_session_sealed.py`, `tests/_source.py`; generated: `packages/api-client/openapi.json`, `packages/api-client/src/schema.d.ts`, `docs/STATUS.md`). No test was deleted; one pinned set was extended with the new notice kind; two pinned tests were replaced on purpose by the second pass and say so in their docstrings (`test_the_admin_panel_session_can_still_change_its_own_credentials`, the last assertion of `test_suspending_an_admin_kills_the_session_at_once_...`).
4. Not done on purpose: merge, tag, release, deploy, history rewrite, business-rule or schema change.

## Constraints that still apply
- Do not force-push or rewrite history; do not touch `main`; no tag or release without the owner's explicit go.
- A GitHub token was pasted in chat. It was **not used** (the session's own push credentials were) and not written anywhere. The owner should revoke it.
- The runtime host was a disposable test server. Disposable resources I created: containers `melorin-audit-pg`, `melorin-audit-redis`, compose project `melorinaudit`, directory `/opt/melorin-audit/`. Remove only those.

## Pitfalls found
- `session.rollback()` aside: a 4 GB host runs out of memory when pytest (-n 4) runs next to two docker npm builds; run one heavy job at a time.
- `tests/postgres` replaces production functions with doubles of a fixed signature (`monkeypatch.setattr(linking, "unlink_identity", ...)`); after changing a signature run `grep -rn monkeypatch.setattr tests/postgres` (my host does not run that lane, CI does).
- `service.py` imports `account_linking`, so code in `account_linking` cannot import `service` (use the leaf module `identity/logins.py`).
- `session.rollback()` expires every object the caller holds even with `expire_on_commit=False` (it caused `MissingGreenlet` in the first R-01 patch).
- Caddy runs `handle` before `respond`; a bare `respond @matcher` next to a catch-all `handle` never executes.
- A test that pins an exact set (`test_messaging_policy`) must be extended when a new kind is added; run it with the notice tests.
- Launching a background process from the MCP `run_command` can hang the call until its timeout; use `systemd-run --no-block` and poll the logs.

## Exact next task
1. Review and merge the branch (owner), then staging on a clean host per `RELEASE_READINESS.md` conditions 2-3.
2. Read the modules listed under "Review coverage still missing" in `REMAINING_TASKS.md`.
3. Decide the R-01 follow-up (re-check FAILED payments).

## Key locations
Payments callback `apps/api/melorin/modules/payments/service.py` (`handle_callback`, `_flag_paid_but_not_credited`); auth `core/deps.py`; tokens `core/security.py`; proxy `infra/Caddyfile`; notice routing `domain/messaging_policy.py`.
