# AUDIT_TEST_EVIDENCE — what was actually run (2026-12-07/08)

Levels: 1 Implemented · 2 Static-tested · 3 Runtime-tested · 4 Production-evidenced.
Environment: a disposable Linux host (4 GB), Python venv with the repo's requirements, PostgreSQL 16 and Redis 7 containers on loopback, Docker, real Caddy image, `node:22-alpine`.
Commands mirror `.github/workflows/ci.yml`. Counts are copied from the logs; nothing here is a claim from the previous agent.

## 1. Baseline on `main` @ `2acf283` (before any change)
| Lane | Result |
|---|---|
| ruff check / ruff format --check / lint-imports | pass |
| A unit on PostgreSQL (`-m "not integration"`, cov >= 75) | 3 failed, 3436 passed, 56 skipped |
| B SQLite http + service | 1247 passed, 1 skipped |
| C integration (Redis + PG, mock providers) | 14 passed, 2 skipped |
| D telegram-main / telegram-reseller | 130 passed / 7 passed |
| E PostgreSQL lane | 3 failed, 3486 passed, 6 skipped (31 min) |
| G alembic `upgrade head` and `alembic check` | pass; "No new upgrade operations detected" |

The 3 failures in A and E were the same contract tests and are **not** an application defect: `tests/_source.py::web_file` found the repo root by the first `src` path component and my first checkout lived in a directory named `src` (R-08). With the directory renamed, they passed.

## 2. After the fixes (branch `audit/pre-release-fixes-2026-12-07`, head `35513bc`)
| Check | Result |
|---|---|
| ruff check, ruff format --check, lint-imports | pass |
| A unit on PostgreSQL (first run, head `2246edb`) | 1 failed, 3451 passed, 56 skipped; the 1 failure was `test_messaging_policy::test_the_admin_dm_set_is_exactly_the_very_important_kinds`, which pins the exact admin-DM kinds and did not know the new `payment_paid_not_credited` kind. Fixed by adding it to the pinned set (it is the policy's own definition of a DM-worthy event) |
| B SQLite http + service | pass (no failure) |
| C integration | pass |
| D telegram main + reseller | pass |
| E PostgreSQL lane (first run, head `2246edb`) | 1 failed (the same test), 3501 passed, 6 skipped |
| Re-run at head `35513bc`: messaging policy + admin notice routing + payments service | 80 passed |
| G alembic upgrade + check | pass |
| mypy (`--config-file pyproject.toml`) | Success: no issues found in 401 source files |
| `gen_docs.py --check` | passed (head `0001_initial_baseline`, 453 operations) |
| `verify_runtime`, `check_secrets.sh`, `check_frontend_contracts`, `check_release_matrix`, `check_g001_g010`, `check_quality_config`, `check_ops_p0`, `gen_api_client --check`, `compileall` | all exit 0 |
| `test_deploy.sh`, `test_restore_drill.sh`, `test_backup_retention.sh` | all exit 0 |
| Targeted payment tests on SQLite and PostgreSQL | 133 passed + 2 skipped / 57 passed |
| Caddy, real image v2.11 + stub upstream | see `AUDIT_FINDINGS.md` R-05/R-06/R-09: blocked paths 404 on all three blocks, `/api/v1/admin/*` 404 except on the admin domain |

Only the two tests affected by the last commit were re-run on my host after it. The full GitHub Actions workflow `CI` was then run by GitHub on the pushed commits:

| Commit | `quality` | `quality-suite` | `postgres-lane` | `web-e2e` (Playwright) |
|---|---|---|---|---|
| `10d2f1d` (first fix) | failure | failure | failure | not read |
| `2246edb` (payment fix) | failure | failure | failure | success |
| `35513bc` (policy test pinned) | **success** | **success** | **success** | **success** |
| `d4053e1` (adds the R-11 fix and test; docs) | **success** | **success** | **success** | **success** |
| `593c9a0` (R-12 Event Center area; docs) | **success** | **success** | **success** | **success** |
| `8dcb8f0` (R-13 2FA re-key; push and pull_request runs) | **success** | **success** | **success** | **success** |
| `401e92e` (second pass: R-03, R-10, R-13 password, R-15; generated files; docs) | failure | success | **failure** | success |
| `c64f0fa` (the unlink test double forwards `keep_family`; push and pull_request runs) | **success** | **success** | **success** | **success** |

The one failure on `401e92e` is `tests/postgres/test_identity_password_races_postgres.py::test_unlink_holds_verified_password_lock_until_commit` (see section 2b): a test double with a fixed signature, fixed in `c64f0fa`. Before pushing that fix I ran the same file, the panel-admin PostgreSQL tests and the session, admin-team, identity (account, linking, sign-in) and S3 endpoint HTTP tests against a throw-away PostgreSQL 16 container on my host: 110 passed.

R-14 (coupon creation race) on my host before pushing: coupon HTTP tests (admin ops, patch/funding, store-scoped) 54 passed; the new test fails without the fix (500 `INTERNAL_ERROR`) and passes with it; `ruff check`, `ruff format --check` and mypy clean on the changed file. The CI result of the R-14 commit is shown in the PR checks, not recorded here (a docs-only commit to record it would start another run).

R-13 (2FA re-key) on my host before pushing: identity-account and admin-sealed-session tests 29 passed; the three new tests fail without the fix (setup answered 200) and pass with it; `tests/http tests/unit tests/service` run to the end with exit 0 (`-x`); `ruff format --check melorin tests alembic` (726 files) and `ruff check` clean; `lint-imports` 8 contracts kept; mypy on `modules/identity` clean; `gen_api_client --check`, `gen_docs --check`, `check_frontend_contracts` (9) pass; `packages/api-client` typecheck and tests (10) pass in `node:22-alpine`. The CI result of this commit is shown in the PR checks.

R-12 (`593c9a0`) on my host before pushing: admin access, remediation, admin-security contract and admin team tests 112 passed; `ruff format --check`, mypy (401 files) and `check_frontend_contracts` clean;
admin-web in `node:22-alpine` with captured exit codes: lint 0, typecheck 0, format:check 0, tests 0 (64 files, 519 passed).

R-11 (`15e9886`) was also run on my host before pushing: reseller routes + API-key channel tests 64 passed, `ruff format --check` (726 files), `ruff check`, mypy (401 files) clean.

For `2246edb` the failing test in the log is the messaging-policy test described above. For `10d2f1d` I did not read the CI log; on my host it had the two payment tests broken by the `session.rollback()` (fixed in `2246edb`). The documentation commit changes no code.

### Frontends (`node:22-alpine`, `npm ci --include=dev --ignore-scripts`)
| App | lint | typecheck | format:check | tests | build | npm audit (prod high / dev critical) |
|---|---|---|---|---|---|---|
| admin-web | no findings | no errors | clean | 64 files, 518 passed | built | exit 0 / exit 0 |
| store-web | no findings | no errors | clean | 29 files, 184 passed | built | exit 0 / exit 0 |

Caveat: my wrapper script did not capture the exit code of each npm step (it printed `?`); the verdicts above come from the printed output (no ESLint/tsc errors, "All matched files use Prettier code style", vitest summaries, "built in ..."). `npm audit` exits were captured and are 0.

### Compose smoke (external-proxy mode, own project name, loopback ports)
`docker compose -p <own project> -f docker-compose.yml -f docker-compose.external.yml up -d --build postgres redis migrate api worker store_web admin_web`, development env, generated throw-away secrets, API/web on `127.0.0.1` only.
- Images built from the branch; `migrate` ran `0001_initial_baseline`; api, worker, postgres, redis, store_web and admin_web all reported `healthy`.
- `GET /health/live` 200, `/health/ready` 200 (`database ok`, `redis ok`, `worker ok`, `outbox_pending 0`), store web 200, admin web 200, 0 errors/tracebacks in the API log. (`/docs` and `/openapi.json` answered 200 because the smoke ran in `development`; they are disabled outside it.)
- Bootstrap: `python -m melorin.cli bootstrap` needs a real-looking e-mail domain, a password of at least 24 characters and a TOTP secret (the `.env.example` placeholder e-mail is not accepted by design). The installer does this step.
- Admin flow: wrong password -> 401 `INVALID_CREDENTIALS`; right password without code -> 401 `TOTP_REQUIRED`; password + TOTP -> 200 with tokens; `/api/v1/admin/dashboard` and `/api/v1/admin/stores` -> 200; the same admin route without a token -> 401.
- Teardown removed only this project's containers, volumes, network and the three `:local` images. Not covered: Caddy in front, TLS, Telegram bots, Prometheus/Alertmanager, backup container, the installer script.

## 2b. Second pass (2026-12-10): R-03, R-10, R-13 (password), R-15
Head under test: the local commits that sit on top of `8dcb8f0` (series ends with `88322ab` + the generated files + docs). Host: the same disposable 4 GB server, SQLite for the app tests, one heavy job at a time (a first attempt that ran pytest next to two docker builds was killed by the OOM killer; it was not a test failure and was re-run alone).

| Check | Result |
|---|---|
| New/changed tests first, then each fix disabled to prove the test is not vacuous | R-03: `test_session_revocation_http.py` 8 passed with the fix, 7 of 8 fail with the check in `auth_session` switched off (the 8th checks the claim only); R-10: 8 tests fail with the policy short-circuited; R-13: the 4 new/changed tests fail against the old `set_password` (answered 200); R-15: the shared-refresh test fails against the old `useCoreFetch` (3 refreshes instead of 1) |
| `pytest -n 2 -m "not integration"` over all of `tests/` (SQLite) | **3511 passed, 56 skipped** (first full run found 1 failure, `test_suspending_an_admin_kills_the_session_at_once...`, whose old last assertion depended on the R-03 gap; changed on purpose, see `AUDIT_FINDINGS.md`) |
| `ruff format --check melorin tests alembic`, `ruff check melorin`, `lint-imports`, `mypy --config-file pyproject.toml` (403 files), `compileall` | all exit 0 (an earlier run found one mypy error in my R-10 route; fixed) |
| `gen_api_client.py --check`, `gen_docs.py --check`, `check_frontend_contracts`, `check_quality_config`, `check_g001_g010`, `check_release_matrix` | all exit 0 after regenerating `openapi.json`, `schema.d.ts` (`openapi-typescript` in `node:22-alpine`) and `docs/STATUS.md` (320 files / 2730 tests) |
| store-web in `node:22-alpine` (`npm ci`, then lint, typecheck, `format:check`, vitest) | exit 0 for all four; 31 files, 190 tests passed |
| admin-web (same commands, run on `c271cdb`, before the store-web-only change) | exit 0 for all four; 64 files, 519 tests passed |
| `alembic upgrade head` / `alembic check` | not re-run: this pass changes no model and no migration (`0001_initial_baseline` untouched); the PostgreSQL lane in GitHub Actions covers it |
| PostgreSQL lane, integration lane, Playwright E2E | by GitHub Actions only. First run on `401e92e`: `postgres-lane` 1 failed, 3561 passed, 5 skipped: `tests/postgres/test_identity_password_races_postgres.py::test_unlink_holds_verified_password_lock_until_commit`. Its test double replaces `linking.unlink_identity` with a fixed signature and did not forward the new `keep_family` keyword (a test seam, not a product defect; my host does not run `tests/postgres`, which needs a PostgreSQL container). The double now forwards `**kwargs`; its assertions are unchanged. Re-run results are in the CI table below. |

## 3. Not run
| Item | Why |
|---|---|
| Playwright E2E on my host | not run here; it passed in GitHub Actions (`web-e2e`, table above), against the CI stack with mock providers |
| `scripts/test_matrix.py unit`, `scripts/check_coverage_floors.py`, `check_bundle_budget.py`, `check_web_lockfiles.py` | not run separately (the unit lanes A/E already cover the tests) |
| Installer on a clean host, TLS issuance, Telegram bots, Prometheus/Alertmanager delivery | the host is shared with an unrelated PasarGuard stack; a clean staging host is needed |
| Real Zarinpal / Sanaei / PasarGuard / Telegram / S3 / Google | need credentials and sandboxes |
| S3 restore drill | needs a bucket |
| `shellcheck`, `pip-audit` | not installed / not run |
| GitHub Actions status for `main` and other branches | only this branch's runs were read |

## 4. Subagents
Four read-only review agents were started twice and were cut off by the account's usage limit; **their coverage is zero**. Every finding comes from my own reading and the runs above.

## 5. Not claimed
Statements in `TODO.md` and `audit/FINAL-REPORT.md` ("e2e smoke ALL PASSED", "load probe 74 rps", ...) were not reproduced.
