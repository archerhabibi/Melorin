# Staging Acceptance Record — Melorin

**Last updated:** 2026-12-19  
**Environment:** Staging (owner-confirmed test environment)  
**Repository:** `archerhabibi/melorin-py`  
**Observed deployed commit during the initial staging verification:** `e4bfee40b1b596008dfd4c0ce89a914cb53f34ff`  
**Current repository main commit at the time of this record:** `f35d14ec77a6ff57a3ccff68cdac879f49d81763`  
**Release status:** Not released. This document records staging evidence only; it is not a production-readiness approval.

## 1. Purpose and evidence policy

This file is the single running record of staging acceptance before the planned small follow-up changes and the eventual first release.

Evidence is deliberately classified:
- **Owner-reported PASS:** the project owner performed the scenario and reported the result in the project conversation. This is valid acceptance evidence, but it is not represented as an independently witnessed test.
- **Observed PASS:** directly checked from the available server or public endpoint during the staging review.
- **CI PASS:** recorded as passing in GitHub Actions or repository test evidence.
- **OPEN / NOT VERIFIED:** not yet evidenced, or the latest available check failed.

Do not convert owner-reported checks into claims of independently executed tests. Append dated evidence as new changes are tested; preserve prior entries.

## 2. Staging environment

| Item | Recorded value / status |
|---|---|
| Admin panel | https://admin.88promax.ir |
| Storefront | https://shop.88promax.ir |
| Host | Staging VPS; owner has designated it as disposable test infrastructure |
| Application install path | `/opt/melorin` |
| Observed application commit during initial acceptance | `e4bfee40b1b596008dfd4c0ce89a914cb53f34ff` |
| HTTPS / public endpoints | **Observed PASS** — both domains returned HTTP 200 during the staging review |
| Application health endpoints | **Observed PASS** — API health/readiness endpoints returned HTTP 200 during the staging review |
| Docker Compose stack | **Observed PASS** — application, database, cache, worker, web, monitoring, backup and proxy services were running in the reviewed stack |
| Database migration | **Observed PASS** — Alembic reported `0002_backup_runs_history (head)` during the review |
| Recent application logs | **Observed PASS (limited)** — no error/critical/fatal/traceback/exception/warning lines were found in the sanitized two-hour log summary at the time checked |

These observations are point-in-time checks, not a continuous availability guarantee.

## 3. Owner-reported end-to-end acceptance

All items below were explicitly reported as successfully exercised by the owner in the staging environment:

| Scenario | Result | Evidence / notes |
|---|---|---|
| Create an admin panel / tenant | **PASS — owner-reported** | One panel was created |
| Create catalog products | **PASS — owner-reported** | Three products were created |
| Create a package | **PASS — owner-reported** | One package was created |
| Enable card-to-card payment method | **PASS — owner-reported** | Payment method was enabled |
| Top up a Telegram account | **PASS — owner-reported** | Test account was topped up |
| Submit payment receipt image | **PASS — owner-reported** | Receipt image was sent through the flow |
| Manually approve the submitted receipt | **PASS — owner-reported** | Manual approval completed |
| Complete a test purchase | **PASS — owner-reported** | Purchase flow completed successfully |
| Renew an existing service | **PASS — owner-reported** | Renewal completed successfully |
| Telegram bot buttons | **PASS — owner-reported** | Owner reported all tested Telegram buttons worked correctly |
| Backup operation | **PASS — owner-reported** | Backup was run successfully |
| Restore operation | **PASS — owner-reported** | Restore was run successfully |

**Scope note:** the payment evidence above is for the configured card-to-card/manual receipt workflow. It does not prove a live or sandbox integration with an external payment gateway. The backup/restore result is an owner-run staging drill; off-site/S3 backup and disaster recovery from a separate host have not been independently evidenced.

## 4. Automated and repository-level evidence

| Check | Result | Scope |
|---|---|---|
| Quality Suite | **PASS — previously observed in CI** | Repository test suite |
| PostgreSQL Lane | **PASS — previously observed in CI** | PostgreSQL integration/concurrency test lane |
| Browser E2E | **PASS — previously observed in CI** | CI browser tests; not equivalent to a fresh Playwright run against the deployed staging domains |
| `bash scripts/test_deploy.sh` | **PASS — previously run** | Deployment script contract/shell tests |
| `bash scripts/test_backup_cli.sh` | **PASS — previously run** | Backup CLI shell tests |
| Compose/configuration guards | **PASS — previously run** | Static configuration validation |
| External provider integrations | **OPEN** | No independently evidenced real Zarinpal/Sanaei/PasarGuard/S3/Google integration run in the earlier release audit |

Refer to `audit/continuation-2026-12-07/RELEASE_READINESS.md` for the detailed code/security review and historical findings. That audit predates the owner-reported staging scenarios above and should be updated during release preparation.

## 5. Deployment pipeline — current observed state

The latest Deploy workflow visible during preparation of this record was:

- Workflow run: [Deploy #206](https://github.com/archerhabibi/melorin-py/actions/runs/50423748976)
- Commit: `f35d14ec77a6ff57a3ccff68cdac879f49d81763`
- `prepare`: **PASS**
- `deploy`: **FAIL** at the step that checks deployment configuration and SSH reachability
- Actual deployment step: **SKIPPED** because the pre-check failed

This run does **not** prove that the latest deployment succeeded. The owner has since reported that the Deploy configuration was corrected; a subsequent successful run must be linked here before this item can be marked PASS. Do not infer success from a queued run or from the successful `prepare` job.

## 6. Open items before the first release

1. **Confirm a fresh successful Deploy workflow run** after the owner's configuration change. It must complete the SSH pre-check and the actual deploy/health-check steps for the intended commit.
2. **Reconcile environment naming:** the reviewed `.env` had `MELORIN_ENV=production` although the host is being used as staging. Confirm the intended setting and its effects before changing it; do not silently alter it.
3. **Review backup destination and recovery scope:** the reviewed `MELORIN_BACKUP_OFFSITE_URI` was empty. Decide whether local-only backup is sufficient for the first release or configure and test off-site storage and a separate-host restore.
4. **Review alert delivery:** Telegram alert variables were configured, but successful alert delivery was not independently exercised; SMTP alert settings were empty.
5. **External payment/provider scope:** decide which provider integrations are in scope for v0.1.0 and run their sandbox/production-equivalent acceptance tests where required. The card-to-card manual flow alone does not close this item.
6. **Security/release audit follow-up:** revisit the unresolved or partial items in `audit/continuation-2026-12-07/RELEASE_READINESS.md`, including the connector endpoint restriction/secret review and credential rotation actions recorded there.
7. **Final candidate verification:** after the small planned changes are merged, rerun required CI lanes and staging smoke/acceptance checks against the exact release candidate commit.

## 7. Release decision

**Current decision: STAGING ACCEPTANCE RECORDED; RELEASE DEFERRED.**

The owner-reported core business flows (panel/catalog/package setup, manual receipt payment, purchase, renewal, Telegram interactions, backup and restore) are recorded as passing. The staging infrastructure and health checks were also observed healthy at the time of review.

No version tag or GitHub Release is created by this record. The planned small changes should be completed first; then update this file with their test evidence, confirm a successful deployment of the exact candidate commit, close or explicitly accept the remaining release risks, and only then prepare the first release.


## 8. Post-review update — 2026-12-19

The following observations were made after the initial record above; they do not upgrade any owner-reported item into an independently witnessed test.

| Item | Post-review observation |
|---|---|
| Repository main | `c05ffc44f1492d656c107d2cbe7debd05cda5b8e` |
| CI | Run [CI #2822](https://github.com/archerhabibi/melorin-py/actions/runs/50509024723) completed successfully; all four jobs (`quality-suite`, `postgres-lane`, `web-e2e`, `quality`) passed for the current main commit. |
| Server checkout | The application checkout at `/opt/melorin` was at `f35d14ec77a6ff57a3ccff68cdac879f49d81763`, not the current main commit. The difference includes the store-logo feature and migration `0004_store_logos`. |
| Running containers | The inspected API, worker and main Telegram containers were running; Docker health alone does not establish that they run the current main commit. |
| Latest Deploy | [Deploy #208](https://github.com/archerhabibi/melorin-py/actions/runs/50510839805) failed at SSH reachability. The deploy step was skipped; no successful deployment of the current main commit is evidenced. |
| Release tags | No semantic version tag (for example `v0.1.0`) was present. The two existing tags are historical documentation snapshots. |

No production/staging configuration, running container, database, secret, or service was changed during this review.
