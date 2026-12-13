# AUDIT_FINDINGS — Melorin pre-release audit (2026-12-07/08)

Base: `main` @ `2acf283`. Fixes are on branch `audit/pre-release-fixes-2026-12-07` (not merged, no tag, no release).
Method: static reading, then a real runtime baseline on a disposable Linux host (venv, PostgreSQL 16, Redis 7, real Caddy image).
"Verified" below says how: *test* = an automated test that I ran, *real Caddy* = probed with the pinned image, *reading* = code reading only.

Priority scale: P0 critical security/data-loss/financial integrity, P1 production blocker, P2 important, P3 minor, P4 optional.

## Status overview
| ID | Prio | Title | Status | Verified by |
|---|---|---|---|---|
| R-01 | P2 | Gateway-paid payment that is already FAILED/CANCELLED ended silently | **Mitigated** (visibility); business rule unchanged | test (SQLite + PostgreSQL) |
| R-02 | P2 | Owner/production identifiers in public docs | **Fixed in tree**; values stay in git history | grep (0 left in tracked files) |
| R-03 | P3 | Access tokens cannot be revoked before expiry (<= 15 min) | **Fixed** (second pass, breaking changes allowed): the access token names its login and dies with it | tests (SQLite): 7 of 8 fail without the check |
| R-04 | P3 | Gateway timeout/non-JSON during the callback became HTTP 500 | **Fixed** | test (SQLite + PostgreSQL) |
| R-05 | P3 | Admin API reachable on store and reseller hostnames | **Fixed** (Caddy) | real Caddy |
| R-06 | P4 | `/api/v1/tls/ask` publicly reachable | **Fixed** (Caddy) | real Caddy |
| R-07 | P4 | Per-admin `allowed_ips` exact-match only | **Fixed** (CIDR, malformed entries ignored) | test |
| R-08 | P3 | Test helper `web_file` depended on the checkout directory name | **Fixed** | test |
| R-09 | P3 | Caddy `respond @blocked_ops 404` never executed (dead directive) | **Fixed** | real Caddy |
| R-10 | P4 | Admin-set S3 backup endpoint is not checked by the outbound policy | **Fixed** (second pass): https + public address, operator switch for a private MinIO | tests (SQLite): 8 fail without the policy |
| R-11 | P4 | A revoked reseller API key could be re-activated through the API | **Fixed** | test (SQLite) |
| R-12 | P3 | The `support` role can repoint or delete the admin Event Center (the sink of all admin alerts) | **Fixed** (moved to the `infrastructure` area) | test (SQLite) + admin-web tests + route map of the live app |
| R-13 | P3 | Password and 2FA can be replaced with the access token alone (no proof of the current password or code) | **Fixed** (2FA: current code; password: current password or a mailed code; admin accounts only through `/auth/admin/password`) | tests (SQLite): fail before / pass after |
| R-14 | P4 | Two parallel creations of the same admin coupon code: the loser got a 500 from the unique key instead of the 409 the duplicate check gives | **Fixed** | test (SQLite) fails before / passes after |
| R-15 | P3 | store-web: several requests that fail with 401 together each refreshed the token; the second refresh looks like token theft and ended the whole login | **Fixed** (one shared refresh) | test (vitest): fails before (3 refreshes) / passes after |
| X-01 | unconfirmed | Authentication-less MCP connector on a host | **Open, downgraded**; owner must confirm | — |

## Fixed or mitigated

### R-01 · P2 · Late gateway success for a closed payment was silent
- Where: `apps/api/melorin/modules/payments/service.py` (`handle_callback`, new `_flag_paid_but_not_credited`), `domain/messaging_policy.py`.
- Problem: a FAILED/CANCELLED payment whose authority is later paid is verified by the gateway, then `mark_succeeded` refuses it (HTTP 409, no credit).
  Nothing told anybody, and the reconciliation sweep only looks at PENDING.
- Change: the refusal and the zero credit are **unchanged** (an existing test pins "no credit + 409"; I did not change a business rule).
  Added: `meta.reconciliation.needs_review` with reason `paid_at_gateway_while_<status>`, an audit row `payment.paid_at_gateway_not_credited`, and exactly one admin notice
  (`payment_paid_not_credited`, dedup key per payment). A repeat callback adds nothing. A REFUNDED payment is a plain replay and is not flagged. An admin can still credit it with `mark_succeeded(actor_type="admin")`.
- Bug found in my own first version by the existing test: a `session.rollback()` expired the caller's objects (`MissingGreenlet`). Removed; the helper re-locks inside the same transaction.
- Tests: 3 new tests in `tests/service/test_payments_service_db.py`; the existing pinning test is untouched and passes.
- Left open: extending reconciliation to FAILED/CANCELLED payments is a product decision, and Zarinpal's post-verify semantics were not checked against its live docs.

### R-02 · P2 · Identifiers committed in public docs
- `docs/18-OPERATIONS-DEPLOYMENT-DR.md`: production domains, owner e-mail and Telegram ID replaced by placeholders (`example.com`, `owner@example.com`, `<ADMIN_TELEGRAM_ID>`).
- Git history still contains the old values. Rewriting history was not done (not authorized, and it would break forks and PR links). Decision for the owner.

### R-04 · P3 · Callback verification error -> HTTP 500
- `handle_callback` now catches non-`AppError` exceptions from `adapter.verify_callback`, logs the exception type only, stores a `PaymentAttempt(result="error")`,
  leaves the payment PENDING (the reconciliation sweep checks it later) and returns normally so the customer still lands on the status page.
- Test: `test_gateway_error_during_callback_verification_keeps_the_payment_pending` (a retry then succeeds exactly once).

### R-05 / R-06 / R-09 · Caddy
- Root cause (R-09): Caddy runs `handle` before `respond`; the catch-all `handle` always matches, so a top-level `respond @blocked_ops 404` never ran. Observed against the pinned image: `/metrics`, `/docs`, `/api/v1/internal/*`, `/api/v1/tls/ask` reached the upstream.
- Real exposure was limited by app-level checks (`/metrics` needs the bearer token outside dev, docs are disabled outside dev, `/internal/*` needs a shared secret and rejects forwarded requests), so this was lost defense in depth, not an open door.
- Fix: `handle @blocked_ops { respond 404 }` as the first handle in all three site blocks; `/api/v1/admin` and `/api/v1/admin/*` also return 404 on the store and reseller blocks (R-05); `/api/v1/tls/ask` is blocked for visitors (R-06).
  Caddy's own `on_demand_tls ask` and the reseller `forward_auth` call `api:8000` directly and are not affected (by config reading).
- Verification with real Caddy v2.11 and a stub upstream: main block 404 for the 8 blocked paths, 200 for `/`, `/health/live`, `/api/v1/health`; admin block 404 for the ops paths but 200 for `/api/v1/admin/auth/login`;
  reseller block (test copy that differs only in the site address, because on-demand TLS needs public DNS/ACME) behaves like the main block.
  The pinning contract tests still pass.

### R-07 · P4 · Per-admin `allowed_ips`
- `core/deps.py::ip_allowed` accepts exact IPs and CIDR (IPv4/IPv6); malformed entries are skipped (allow nobody) instead of raising a 500. Parametrised tests added in `tests/unit/test_admin_ip_allowlist.py`.

### R-11 · P4 · Revoked reseller API key could come back
- `modules/reseller/api_keys.py::set_status`: `POST .../api-credentials/{id}/activate` flipped a `revoked` key to `active` (with the old `revoked_at` still set). `rotate` already treats revocation as final and the store UI hides every action for a revoked key; only the API allowed it.
  Impact: a leaked key that the owner revoked could be re-enabled by one call (owner session required, so low severity).
- Change: `activate` and `disable` on a revoked key answer 409 `API_KEY_REVOKED`; `revoke` on a revoked key is an idempotent no-op that keeps the first `revoked_at`. This tightens an inconsistency; the one existing test of the actions (`activate` only after `disable`) is unchanged and passes.
- Test: `test_a_revoked_api_key_stays_revoked` (also checks the key still gets 401).

### R-08 · P3 · Path-dependent test helper
- `tests/_source.py::web_file` located the repo root by the first `src` path component, so a checkout under a directory named `src` made 3 contract tests fail in the A and E lanes (found because my first server clone was named `src`). It now anchors on `admin-web`. Tests added in `tests/unit/test_source_helper_paths.py`.

## More detail (findings R-03, R-10 to R-14)
### R-03 · P3 · Access tokens are valid until expiry (fixed in the second pass)
- Problem: `jti` was minted but never checked, so after logout, refresh-token theft detection, an admin's «sign out everywhere» or a password change an already-issued access token kept working for up to `jwt_access_ttl_seconds` (900 s).
- Design: the access token now carries `fam`, the id of its refresh-token family (the login). `core/deps.py::auth_session` refuses the token when that family has no live (unrevoked) refresh token (`_login_is_alive`, one indexed lookup per authenticated request). No schema change: the family id already existed on `refresh_tokens`.
  Rotation revokes the old row and inserts the new one in one transaction, so a live login always has exactly one unrevoked row. `identity.service.issue_tokens` is the only minting site and always passes the family.
- What ends a login now, access token included, at once: logout (the whole login, not only the presented token row), refresh-token reuse / client-mismatch detection, `admin_team.revoke_sessions` (sign out everywhere, suspend, remove, re-invite, reset access), unlinking an identity, account merge, Telegram web device revoke, and a password change.
- Password change (`POST /me/password`, `POST /auth/admin/password`) ends every OTHER login and keeps the one that made the change (`logins.revoke_all(..., keep_family=...)`); unlinking an identity does the same, so the owner who just proved who they are is not thrown out of their own session.
  The helper is a leaf module `modules/identity/logins.py` (`service` already imports `account_linking`).
- Not changed: a token minted without `fam` (only by code that holds the signing key; tests mint such tokens directly) is not tied to a login. Frontends need no change: a 401 already triggers one refresh, which fails for an ended login and sends the person to the sign-in screen.
  The store-web `useCoreFetch` does not de-duplicate concurrent refreshes (the admin client does); that was already true before and matters only when a refresh token is rotated twice at the same time.
- Tests (`tests/http/test_session_revocation_http.py`, 9): the token names its login and rotation keeps it; logout ends the token at once; logout of one device leaves the others; theft detection kills the newest token of that login; a token naming a login that does not exist is refused; a password change ends other logins but not this one (customer and admin panel); admin «sign out everywhere» ends the token at once; unlink keeps the caller's login. 7 of the 8 first tests fail with the check disabled (the eighth only checks the claim).
- **Deliberately changed pinned test:** `test_suspending_an_admin_kills_the_session_at_once_and_reactivating_restores_it` (`tests/http/test_admin_team_http.py`) ended with "reactivating restores the session", which held only because suspension left the access token alive although every refresh token was revoked (the same test pins that). It is renamed `..._ends_the_login_at_once_and_reactivating_needs_a_fresh_sign_in`; the docstring explains the change and everything else it checked is unchanged; it now also signs in again after reactivation.
- Behaviour changes to know about: after a password change, logout or suspension nothing of the old login works any more (before: up to 15 minutes); a reactivated admin must sign in again.

### R-10 · P4 · S3 backup endpoint is not validated (fixed in the second pass)
- Problem: `modules/admin/integrations/backup_s3.py` + `core/integrations.py::rclone_env` passed the admin-entered `endpoint` straight to `rclone`, and `POST /backup-s3/test` returns the last 300 characters of rclone's stderr.
  The OCR base URL goes through the outbound policy (V-021); this one did not. Only an admin can set it, so the impact was a compromised or malicious admin probing internal addresses (SSRF-like). Arguments are a list (no shell) and the remote is addressed as `melorins3:`, so there is no command or option injection.
- Change: new pure policy `domain/backup_endpoint.py` (on top of `domain/netpolicy.py`): https only, no credentials/query/fragment, no internal names (`localhost`, single-label names, `.local`, `.internal`, ...), numeric spellings (`127.1`, `0x7f.1`, decimal) judged, and the name must resolve only to public addresses.
  It is applied when the config is saved (static check always, DNS check when enabling; a disabled config may name a host that does not resolve yet), before `POST /backup-s3/test` (answers `{"ok": false, "error": ...}` without starting rclone) and before every backup in the worker (a refused endpoint gives a `partial` run: local backup kept, "S3 copy skipped" with the reason, no remote or key handed to the script).
  Saving a refused endpoint answers 400 `S3_ENDPOINT_FORBIDDEN`.
- Self-hosted MinIO on a private network or plain http: the operator setting `MELORIN_BACKUP_S3_ALLOW_PRIVATE_ENDPOINT=true` (`Settings.backup_s3_allow_private_endpoint`, `.env.example`, `docs/12`, `docs/01`). It is deliberately **not** a field of the admin form, so a panel account cannot switch on its own access to the internal network.
- Residual: rclone resolves the name again when it connects, so a DNS answer that changes between our check and its connection (rebinding) is not caught; the per-use check narrows the window to seconds.
- Tests: `tests/unit/test_backup_endpoint.py` (accepted / refused / resolved / operator switch), `tests/http/test_backup_s3_endpoint_http.py` (save, refuse, nothing stored, re-pointed name at test time, operator switch), `tests/service/test_worker_jobs_db.py::test_backup_job_does_not_send_the_backup_to_an_s3_endpoint_the_outbound_policy_refuses`. With the policy short-circuited 8 of them fail.
- Behaviour change: an existing config with a private or plain-http endpoint stops working until the operator sets the switch (nothing is released yet, so no installed base is affected).

### R-12 · P3 · Event Center settings are writable by the `support` role
- Where: `domain/admin_access.py::PATH_RULES` puts `admin/event-center` into the `customers` area (mirrored in `apps/admin-web/src/app/adminAccess.ts`: «مرکز رویداد» -> `customers`). The matrix in `docs/09` gives `support` read+write on `customers`.
- Effect: `PUT /api/v1/admin/event-center` sets the Telegram group that receives **every admin notice** (payment, ledger, backup, node, reseller application, security-relevant events, the new R-01 notice); `DELETE` removes it; `POST .../provision` and `.../test` make the bot post there.
  A support agent (customer-care role, no access to payments, infrastructure or settings) could therefore redirect those notices to a chat they control or silence them. Needs a malicious or compromised support account, so P3.
- I mapped all 245 admin operations of the live app (from its OpenAPI) to areas and read the write operations of `customers`, `support`, `orders` and `resellers`: this is the only one among them that changes where sensitive operational data flows.
  `/vpn-accounts/{id}/tools/adjust`, `/change-plan` and `/broadcasts` are also `customers` writes, but they are ordinary customer-care actions. `identity/link-conflicts/{id}/review` (approve) is a `customers` write too: it links two persons, while moving wallet money (consolidation) is correctly a `payments`-level write.
- Change (the owner delegated the decision to me): `event-center` moved from `customers` to `infrastructure` in `domain/admin_access.py`, mirrored in `apps/admin-web/src/app/adminAccess.ts` and noted in `docs/09`.
  Owner and manager keep read+write (the existing menu test "owner and manager see the whole communications group" is unchanged and passes); `support` and `finance` lose the screen; `viewer` can still read it. `broadcasts` stay a customer-care action. `system` (owner only) was the stricter option; I did not choose it because managers run the alerts today.
- Tests: `test_the_event_center_is_an_operator_screen_support_can_neither_read_nor_redirect_it` and three new rows in the area table (`tests/unit/test_admin_access.py`); a new case in `apps/admin-web/tests/nav-role-matrix.test.js`.
  Behaviour change to be aware of: a support agent who used the Event Center screen now gets 403 / no menu entry.

### R-13 · P3 · Credential changes need no re-authentication (fixed: 2FA first, password in the second pass)
- Where: `modules/identity/routes/account.py`: `POST /me/password` (`set_password`), `POST /me/2fa/setup` and `/me/2fa/enable`. Their only guard is `CredentialUser`, which refuses an admin account's *customer* session but lets the **admin panel session** through.
- Effect (before): anyone holding a valid access token of an admin panel session (<= 15 min, kept in memory by the panel) could set a new password without the current one **and** replace the TOTP secret (`/2fa/setup` disabled the old factor), then log in later with credentials they chose.
  That made a short-lived stolen token a permanent account takeover, and `POST /auth/admin/password` (which does require the current password, rechecks the IP allowlist and locks the row) was bypassed by `/me/password`. With R-03 (no revocation) the token could not be killed in the meantime.
  Prerequisite is a stolen access token (the panel keeps tokens out of `localStorage`, CSP is strict), hence P3.
- Fix (2FA half): `POST /me/2fa/setup` on an account whose second factor is already armed now needs the **current** authenticator code in an optional JSON body `{"code": "..."}` (`TotpSetupIn`). A missing, wrong or already-used code gives 401 `REAUTH_REQUIRED` (`{"method": "totp"}`, the same shape the account-linking re-auth uses) and leaves the account untouched; wrong attempts are logged as `totp_failed` (`via: 2fa_setup`) and capped at 5 per 15 minutes per account (429 after that). First enrolment (nothing armed yet) is unchanged, and so is `/2fa/enable`.
  Effect: a stolen token can no longer swap the authenticator, and every sign-in of an admin still needs the real one, so the takeover is no longer lasting. The shipped store-web dashboard only offers set-up while 2FA is off, so no screen changes.
  API change, additive: optional request body on one endpoint; the OpenAPI snapshot, `schema.d.ts` and `docs/STATUS.md` are regenerated (guards `gen_api_client --check`, `gen_docs --check`, `check_frontend_contracts` pass).
- Tests: `test_replacing_an_armed_second_factor_needs_a_fresh_current_code`, `test_guessing_the_current_code_to_replace_the_second_factor_is_throttled` (customer), `test_the_admin_panel_session_cannot_swap_the_authenticator_with_the_token_alone` (admin panel session). All three fail without the fix (setup answered 200) and pass with it. The pinned test `test_the_admin_panel_session_can_still_change_its_own_credentials` is untouched and still passes.
- Fix (password half, second pass; the owner confirmed nothing is released, so the API may change): `POST /me/password` now needs proof of who is asking, chosen by the account (`identity/account_linking/reauth.py`, the same helper unlink uses): `current_password` for an account that has a password, or `reauth_code` (the code mailed to its verified e-mail, `POST /identity/reauth/email/start`) for an account that has none yet (Google / Telegram sign-up). Missing or wrong proof gives 401 `REAUTH_REQUIRED`; at most 5 attempts per 15 minutes per account (429); a new password equal to the current one is 400 `PASSWORD_UNCHANGED`; an admin account's password has one door, `POST /auth/admin/password` (`/me/password` answers 403 `ADMIN_PASSWORD_ELSEWHERE` for every admin account).
  `SetPassword` gains `current_password` and `reauth_code` (breaking for clients that sent the password alone). The store-web profile now asks for the current password, or sends/asks the e-mail code (`apps/store-web/src/Dashboard.tsx`, test `tests/password-reauth.test.jsx`, 3 tests). OpenAPI snapshot, `schema.d.ts` and `docs/STATUS.md` are regenerated.
- Tests: `test_a_token_alone_cannot_change_an_existing_password`, `test_guessing_the_current_password_to_change_it_is_throttled`, `test_the_first_password_of_a_google_or_telegram_account_needs_an_emailed_code_used_once` (`test_identity_account_http.py`); the existing set-password test now sends `current_password`; the 4 new or changed tests fail against the old route (it answered 200).
- **Deliberately replaced pinned test:** `test_the_admin_panel_session_can_still_change_its_own_credentials` (it pinned "the panel session sets a new password with the bearer token alone") is replaced by `test_the_admin_panel_session_changes_its_own_password_only_through_the_admin_route` (403 on `/me/password`, `/auth/admin/password` works with the current password, signing in with the new password + a fresh code works). The docstring says so. Together with R-03 a stolen token can no longer re-key an account at all.

### R-14 · P4 · Coupon creation race answers 500
- Where: `modules/admin/coupons.py::create_admin_coupon`. The duplicate check (`COUPON_EXISTS`, 409) and the insert are two steps; the unique key `(owner_key, code)` closes the gap but its `IntegrityError` reached the generic handler as `INTERNAL_ERROR` (500).
- Fix: the commit is wrapped; on `IntegrityError` the session is rolled back and the same 409 `COUPON_EXISTS` is raised (nothing of the new row is read after the rollback, the R-01 lesson).
- Test: `test_a_lost_race_on_the_same_coupon_code_is_a_409_not_a_500` (blinds the check to play the losing request). Verified to fail without the fix (500) and pass with it.

### R-15 · P3 · store-web refreshed once per failed request (customer logged out under load)
- Where: `apps/store-web/src/useCoreFetch.ts`. On a 401 each request called `POST /auth/refresh` itself. A refresh rotates the refresh token, so when a page fires several calls after the 15-minute access token expired (the dashboard loads many things at once) the later refreshes present an already-rotated token. `identity.service.rotate_refresh` treats that as theft and revokes the whole login, so the customer is signed out for no reason. (admin-web already shared one refresh; store-web did not.) Found while checking how R-03 interacts with the frontends.
- Fix: one module-level in-flight refresh (`refreshPair`) that every concurrent 401 awaits; a later 401 starts a new one.
- Tests: `tests/core-fetch-refresh.test.jsx` (3): three parallel 401s -> exactly one refresh and three 200s; a later 401 refreshes again; a refused refresh hands the 401 back. The first test fails against the old code (3 refreshes) and passes now.

## Breaking changes made in the second pass (the owner said nothing is released and breaking changes are allowed)
| Change | Who notices |
|---|---|
| `POST /me/password` needs `current_password` or `reauth_code`; `SetPassword` schema changed | any client that sent the password alone (store-web updated) |
| `/me/password` answers 403 `ADMIN_PASSWORD_ELSEWHERE` for admin accounts | admin panel sessions must use `POST /auth/admin/password` |
| A password change (customer or admin) ends every other login of the account | other devices must sign in again |
| Logout ends the whole login and its access token immediately; suspension / sign-out-everywhere / unlink / merge end access tokens immediately too | a reactivated admin signs in again; unlink keeps the caller's own login |
| Access tokens carry `fam` (the login id) | none for clients; tokens issued before this change are not tied to a login |
| S3 backup endpoint must be https on a public address; private / plain-http MinIO needs `MELORIN_BACKUP_S3_ALLOW_PRIVATE_ENDPOINT=true` | operators of a self-hosted MinIO |
Two pinned tests were replaced on purpose and say so in their docstrings: `test_the_admin_panel_session_can_still_change_its_own_credentials` (R-13) and the last assertion of `test_suspending_an_admin_kills_the_session_at_once_and_reactivating_restores_it` (R-03). No test was deleted. No migration or schema change.

## Open items outside the code
### X-01 · unconfirmed · Authentication-less MCP connector
- Earlier wording overstated this. Facts: `ListConnectors` reported the connector as authless; the process listening on `0.0.0.0:8000` on that host is PasarGuard, not the MCP service;
  the MCP service listens on `127.0.0.1:8008` and its tool text mentions an MCP token. So it is probably fronted by an authenticated tunnel, but that was **not verified**.
- Action for the owner: confirm that the public endpoint requires a secret or an IP restriction.

### Release blockers carried over (not re-verified)
- Deploy workflow fails at the SSH pre-check (no production target/secrets).
- No run against real Zarinpal, Sanaei, PasarGuard, Telegram, S3 or Google; all integration tests use fakes.
- S3/off-site restore drill has no evidence.
- `postgres-lane` and `web-e2e` are not required checks (only `quality`).
- About 30 open Dependabot PRs (including majors); GitHub reports 2 low alerts on the default branch.
- No release tag; installs track moving `main`.

## Reviewed and found sound
Auth/session/2FA/channel binding, scrypt + JWT claims + TOTP replay, rate limiting and proxy trust, PasarGuard webhook, `/internal/*`, Zarinpal adapter checks, ledger triggers/constraints,
compose hardening, pinned CI actions, uninstall guards, no `dangerouslySetInnerHTML` or token in `localStorage`. Details unchanged from the first pass.
Alembic: `upgrade head` and `alembic check` pass (models match the single baseline migration).

Read in a second pass (2026-12-09), no defect found: wallet service and router (append-only ledger, row-locked posting, idempotency keys), order creation, wallet payment and refund
(single transaction, savepoint-guarded idempotency, request-identity check against key reuse, reseller debt limit under row lock, compensating reversals),
tickets router (customer reaches only own tickets of the session's store), Google login/link (signature, issuer, audience, exp/iat, nonce cookie, `email_verified`, conflicts become reviews instead of merges),
bank-SMS auto-verification (hashed token with constant-time compare and one generic error, sender/account filters, fingerprint dedup, locked SMS+payment link, unique-candidate rule),
subprocess use (`rclone`, `tesseract`: argument lists, no shell), reseller API-key creation/rotation/authentication (hashed keys, scopes, IP allowlist, expiry, store binding; one defect, R-11) reseller auto-approval guard rails, and the admin RBAC (`require_admin`, `admin_area_guard`, `admin_access` rule table: fail-closed for unknown paths and roles, customer-channel sessions refused on `/admin/*`, credential changes refused outside the panel session). Also read in the third pass (2026-12-09), no defect found: password and refresh-token sign-in (per-email and per-IP throttle, TOTP counter replay protection, refresh rotation with row lock, family revocation on reuse and on a changed client class), bot-runner secrets (`identify_bot`: constant-time, per-runner secrets, forwarded host trusted only from a trusted proxy), webhook and callback secret comparisons (`hmac.compare_digest` everywhere), panel adapters' egress (https only, every resolved address public, TLS verification required, redirects off in staging and production; the 60 s DNS-verdict cache is a known rebinding window), the Telegram bot's id handling (ids are decoded strictly and ownership is enforced by the API, not by the bot), the admin coupon router (definition rules shared by create and patch; one defect, R-14), the pending-payment reconcile sweep and the payments worker jobs (per-payment backoff stamped before the gateway call, locked rows, bounded batches), the admin team flow (`admin_team.py`: invite tokens stored as SHA-256, 72 h, one live invite, enrolment attempts capped, credentials wiped and sessions ended on reset, roles and `is_active` read live on every request), the Google redirect login (single-use hand-off, sealed flow and confirmation cookies, state compared in constant time, admins refused, one confirmation tap before a first link), automatic identity merging (`auto_link.py`: only after proof, exactly one candidate, empty non-admin shell decided from the schema's foreign keys), the account-expiry jobs and data retention in the worker, and identity linking and wallet consolidation (an identity must be proven first; a person merge needs the signed-in user's confirmation and moves no identity between accounts; consolidation is a balanced, idempotent ledger transfer, refuses admin accounts, in-flight orders and payments, and reseller accounts). One design-level finding came out of it: R-13. Pattern greps over `melorin/` for `verify=False`, `shell=True`, `pickle`, `yaml.load`, `eval`, f-string SQL, `float` money and non-`secrets` randomness found nothing outside a mock adapter.

Two theoretical races were noticed and left alone (rare, admin-side or self-healing, no data loss): two owners suspending each other in the same instant could leave no active owner (`_ensure_not_last_owner` reads without a lock; `python -m melorin.cli bootstrap` restores one), and an empty shell that receives a payment in the instant it is auto-merged would keep that balance on its archived account (the wallet-consolidation request can move it afterwards).

## Coverage limits
Review agents died twice on the account's usage limit (coverage zero). Still not fully read: admin routers (except backup S3, the access rules and coupons), reseller, identity (read: sign-in, account, refresh, linking, consolidation, auto-merge, admin team, Google redirect), panel adapters beyond their egress rules, worker jobs other than payments, accounts and retention (panels, identity, backup, reports, runner), Telegram bot handlers beyond id handling, frontends beyond grep.
The test suite covers many of them (see `AUDIT_TEST_EVIDENCE.md`), but passing tests are not a review.
