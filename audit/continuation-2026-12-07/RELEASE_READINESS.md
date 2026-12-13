# RELEASE_READINESS — Melorin

## Decision: CONDITIONAL GO (2026-12-10; first written 2026-12-08, branch `audit/pre-release-fixes-2026-12-07`, base `2acf283`)

Meaning: the code on this branch has real runtime evidence (about 3,500 backend tests on SQLite and PostgreSQL, mypy, migrations, guards, both frontends)
and I found no unresolved P0/P1 defect in what I read or ran. It is **not** a GO for a public launch of a payment product because four things have no evidence yet
(real payment provider, clean-host install, backup + restore drill, deploy pipeline). Nothing was merged, tagged, released or deployed by me.

## Criteria vs evidence
| Criterion | Evidence | Status |
|---|---|---|
| Functional correctness | lanes A, B, C, D, E green after the fixes (only a one-line test-list update was needed); mypy clean; 518 + 184 frontend tests; GitHub Actions `CI` fully green at `35513bc` (`quality`, `quality-suite`, `postgres-lane`, `web-e2e`) | met (level 3, mock providers) |
| Security | auth/ledger/compose design read and sound; R-05/R-06/R-09 fixed and proved against real Caddy; R-02 fixed in tree; R-03, R-10, R-13 fixed (second pass); X-01 unconfirmed | partial |
| Financial consistency | idempotent ledger + DB triggers; PostgreSQL concurrency lane green; R-01 now visible to admins (rule unchanged); no real-gateway run | partial |
| Tenant isolation | `StoreContext`/channel binding read; the suite covers it (`test_authz_matrix.py` runs anonymous / customer / other-store probes over every operation that declares the bearer scheme); the 52 of 453 operations without it were listed and each is intentionally public or protected another way (bot secret, API key, device key, gateway callback, health); the admin path -> permission-area table and the state-changing routes of the `customers`, `support`, `orders` and `payments` areas were read (unmapped paths fail closed to owner-only); admin/reseller routers otherwise not fully reviewed by me | partial |
| Database integrity | `alembic upgrade head` + `alembic check` pass on PostgreSQL 16; single baseline migration | met (level 3) |
| Reliable external integrations | all tests use fakes; no Zarinpal/Sanaei/PasarGuard/Telegram/S3/Google run | **missing** |
| Deployment safety | deploy/restore/backup shell tests pass; compose files validate; smoke in `AUDIT_TEST_EVIDENCE.md`; deploy workflow fails at its SSH pre-check; no tag | **blocked** |
| Backup and restore | `test_restore_drill.sh` and retention tests pass; no S3/off-site drill and no restore from a real backup | missing |
| Monitoring / operations | config validated by guards; alert delivery never exercised | unproven |
| Staging verification | none | **missing** |

## Conditions before a public GO
1. Review and merge the audit branch (owner decision). No tag exists; installs track moving `main`, so create the first tag only after step 2.
2. On a **clean staging host**: run the installer, issue TLS for the real domains, make one real Zarinpal sandbox payment, provision one panel account, run one backup + restore (include S3 if used).
   Re-run the Playwright E2E there against the real domains (in CI it passes with mock providers).
3. Fix the deploy workflow target/secrets so its SSH pre-check passes, and make `postgres-lane` and `web-e2e` required checks next to `quality`.
4. Owner confirmations: X-01 (the connector endpoint needs a secret or IP restriction); **revoke the GitHub token that was pasted in chat**; decide whether git history must be rewritten for R-02; note the R-12 behaviour change (support and finance no longer get the Event Center screen; owner and manager keep it). Note the R-13 behaviour change too: `POST /me/2fa/setup` on an account whose 2FA is already on now needs the current code (401 `REAUTH_REQUIRED` otherwise); first enrolment is unchanged.
5. Triage the Dependabot PRs (majors) and the 2 low alerts.

## Acceptable to ship with a documented risk
- R-01's open follow-up (no automatic re-check of FAILED payments; admins are now alerted instead).
- R-10 residual: rclone resolves the S3 host name again when it connects (DNS rebinding between our check and its connection is not caught).
- R-03 costs one indexed lookup per authenticated request; no load test was run.

## Breaking changes for the owner to know about (allowed because nothing is released)
Password change needs the current password or a mailed code; a password change ends the other logins; admin accounts change their password only through `/auth/admin/password`; logout / suspension end the access token at once (a reactivated admin signs in again); a private or plain-http S3 endpoint needs `MELORIN_BACKUP_S3_ALLOW_PRIVATE_ENDPOINT=true`. Table in `AUDIT_FINDINGS.md`. Two pinned tests were replaced on purpose (both say so in their docstrings); none was deleted.
