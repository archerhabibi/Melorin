# Melorin - Generated Status

> **Machine-owned file.** Regenerate with `python scripts/gen_docs.py`; CI fails (`--check`) if the
> migration head or API surface below is stale. Release approval is **not** stated here - the only
> release-status source is `docs/20-TESTING-QUALITY-RELEASE.md`.

| Measurement | Value |
|---|---|
| Alembic head | `0003_tickets_closed_is_final` |
| Migrations | 3 |
| ORM tables | 83 |
| API operations | 462 |
| API paths | 410 |
| Test files / test functions (static count) | 350 / 2950 |
| Coverage | not measured here (CI writes `apps/api/coverage.xml`; run `pytest --cov=melorin --cov-report=xml`) |
| Documents: repo root / `docs/` / `docs/history/` (tests only) | 6 / 24 / 0 |

Where things live: requirements and design `docs/01`-`docs/17` (13-17 are design records; 12 and 15 were merged into `DECISIONS.md` and `14`); route list `docs/API.md`;
operations `docs/18-OPERATIONS-DEPLOYMENT-DR.md`; decisions `docs/06-ARCHITECTURE-DECISIONS.md`; change log `docs/06-ARCHITECTURE-DECISIONS.md`;
historical phase reports (evidence, never current status) in git tag `docs-history-2026-10-22`, indexed in `docs/06-ARCHITECTURE-DECISIONS.md`.
