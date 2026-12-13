# REMAINING_TASKS (as of 2026-12-10)

Order: blockers first. `[x]` done on the audit branch, `[ ]` open.

## Evidence and release (blockers)
- [x] Backend suite on SQLite and PostgreSQL, integration lane, Telegram bots, migrations, mypy, guards, deploy/restore/backup shell tests, both frontends (see `AUDIT_TEST_EVIDENCE.md`).
- [ ] Clean-host staging: installer, TLS, Playwright E2E, one real Zarinpal sandbox payment, one panel provisioning, one backup + restore (+ S3 if used).
- [ ] Deploy workflow: configure the target/secrets so the SSH pre-check passes; make `postgres-lane` and `web-e2e` required checks.
- [ ] Merge the audit branch after review; create the first release tag (installs track `main` until then).
- [ ] Owner: delete the leftover branch `audit/wip-scratch` (a throw-away copy of an earlier head of the audit branch; the session's git proxy cannot delete branches); confirm X-01; **revoke the GitHub token pasted in chat**; decide about rewriting git history (R-02); triage Dependabot (about 30 PRs, 2 low alerts) and stale branches.

## Code and config
- [x] R-01 flag + audit + admin notice for a gateway-paid but closed payment (rule unchanged).
- [ ] R-01 follow-up (product decision): re-check FAILED/CANCELLED payments younger than the authority lifetime in reconciliation; verify Zarinpal's post-verify semantics against its live docs.
- [x] R-02 placeholders in `docs/18`.
- [x] R-03 the access token names its login (`fam`) and `auth_session` refuses it when the login is revoked (no schema change); logout, theft detection, sign-out-everywhere, password change, unlink end it at once.
- [x] R-04 callback verification errors keep the payment pending.
- [x] R-05, R-06, R-09 Caddy blocks (`handle @blocked_ops`, admin API only on the admin domain).
- [x] R-07 per-admin allowlist accepts CIDR.
- [x] R-08 `web_file` no longer depends on the checkout directory name.
- [ ] Consider a CI check that probes the rendered Caddyfile (real Caddy + stub upstream) so a dead directive cannot come back; today only text-pinning contract tests exist and they passed while the directive was dead.

- [x] R-11 revoked reseller API keys stay revoked.
- [x] R-13 (2FA half): replacing an armed second factor needs the current code (`/me/2fa/setup`, optional body), throttled, with tests; OpenAPI snapshot, api-client types and `docs/STATUS.md` regenerated.
- [x] R-13 (password half): `/me/password` needs the current password (or an e-mailed code for an account without one) and is refused for admin accounts; store-web updated; the pinned admin test was replaced on purpose (see `AUDIT_FINDINGS.md`).
- [x] R-14 admin coupon create: a lost unique-key race is a 409 (done, with test).
- [x] R-12 Event Center moved to the `infrastructure` area (owner + manager); back end, admin web, docs and tests updated. Optional: make it owner-only (`system`) if managers should not manage alerts.
- [x] R-10 the S3 backup endpoint passes the outbound policy; a private / plain-http MinIO needs the operator setting `MELORIN_BACKUP_S3_ALLOW_PRIVATE_ENDPOINT=true`.
- [x] R-15 store-web shares one token refresh between concurrent 401s.
- [ ] Optional: cache the per-request `fam` lookup (one indexed query per authenticated request today) if load tests show it matters; and pin the resolved address for the rclone connection to close the DNS-rebinding residual of R-10.

## Review coverage still missing
- [x] Second pass (2026-12-09): wallet, orders (create/pay/refund), tickets, Google login, bank-SMS auto-verification, subprocess use. No defect found (see `AUDIT_FINDINGS.md`).
- [x] Third pass (2026-12-09): identity sign-in, refresh, account, linking and consolidation; admin coupons; payments worker jobs and reconcile sweep; panel egress rules; bot secrets; Telegram id handling. One P4 (R-14) fixed, one design finding (R-13) found (mitigated afterwards).
- [x] Fourth pass (2026-12-09): `identity/admin_team.py`, `identity/auto_link.py`, `routes/google_redirect.py`, worker `jobs_accounts.py` and `retention.py`. No defect; two theoretical races noted in `AUDIT_FINDINGS.md`.
- [ ] Still unread (the public-operation list and the admin permission-area table were checked on 2026-12-11 without findings; two support tools, plan change and traffic/time adjust, give service value without charging by design: reason required and audited): other `modules/admin` routers, `modules/reseller` beyond API keys and auto-approval, `panel_integrations` adapters beyond egress, worker jobs other than payments, accounts and retention, Telegram bot handlers beyond id handling, frontends beyond lint/tests/grep. Tests pass there, but I did not review the code.
