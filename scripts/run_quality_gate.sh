#!/usr/bin/env bash
set -euo pipefail

# H012: one local/CI entrypoint for the complete declared quality gate.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
python scripts/verify_runtime.py
bash scripts/check_secrets.sh
python scripts/check_frontend_contracts.py
python scripts/check_release_matrix.py
# M6.11: static guards must run in the same gate that CI runs.
python scripts/check_g001_g010.py
python scripts/check_quality_config.py
python scripts/check_ops_p0.py
python scripts/gen_api_client.py --check
python scripts/gen_docs.py --check
bash scripts/test_deploy.sh
bash scripts/test_backup_cli.sh
python -m compileall -q apps/api/melorin apps/api/tests apps/telegram-main apps/telegram-reseller
(cd apps/api && lint-imports)
ruff check apps/api/melorin --config apps/api/pyproject.toml
# T36: alembic migrations are part of the format gate (CI and `make lint` already check them).
ruff format --check apps/api/melorin apps/api/tests apps/api/alembic --config apps/api/pyproject.toml
for web in apps/store-web apps/admin-web; do
  # Runtime deps: high. Dev tooling: critical only while GHSA-fc5q-39xc-vjpf (picomatch) has no patched release (ADR-R2).
  (cd "$web" && npm audit --omit=dev --audit-level=high && npm audit --include=dev --audit-level=critical)
  # Phase 6: lint + formatting are part of the gate when dependencies are installed (CI always installs them).
  if [ -d "$web/node_modules/eslint" ]; then
    (cd "$web" && npm run lint && npm run format:check)
  fi
done
python scripts/test_matrix.py unit
# Both Telegram bots have their own suites; CI runs them, so the local gate must too (T-R3).
(cd apps/api && MELORIN_CORE_URL=http://core.invalid pytest -q -p no:cacheprovider ../telegram-main/tests ../telegram-reseller/tests)
echo "Melorin quality gate passed"
