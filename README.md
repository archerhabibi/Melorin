# Melorin

[فارسی](README.fa.md)

VPN sales and management platform: main store, reseller stores, Telegram bots, admin panel and a central API (FastAPI, PostgreSQL, Redis; React front ends). Modular Monolith. **Version 0.4.0.**

## Quick start

Prerequisites: Docker with Compose v2 (production) or Python 3.12 + Node 22 + PostgreSQL + Redis (development).

Production (a fresh Ubuntu 22.04+ / Debian 12+ server with 4 GB RAM; run as root, or as a sudo user: the installer asks for sudo itself). Point the A records of your store domain and admin domain at the server first (the installer checks them), then run one line:

```bash
bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh)
```

This installs the newest **release** (never the moving `main`), puts the project in `/opt/melorin`, registers the `melorin` command and opens the menu: choose **1) Install**. At the end the installer prints a one-time admin password and a TOTP seed; save both immediately. Unattended install (automation, cloud-init) and a read-only server check:

```bash
export MAIN_BOT_TOKEN='123456:ABC...'   # optional; never put the token on the command line
bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh) \
  install --domain shop.example.com --admin-domain admin.example.com --email you@example.com --yes
bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh) doctor   # check only: installs no Melorin component
```

Reproducible install (recommended for production): pin an exact release and verify its checksum before anything runs; if the check fails, nothing is executed. The first release is `v0.1.0`; use a newer tag once one exists:

```bash
TAG=v0.1.0; B=https://github.com/archerhabibi/Melorin/releases/download/$TAG; ( cd "$(mktemp -d)" && curl -fsSLO "$B/get.sh" -O "$B/SHA256SUMS" && sha256sum -c --ignore-missing SHA256SUMS && bash get.sh --ref "$TAG" )
```

To pin the exact commit as well, add `--commit <full 40-character SHA>` (`v0.1.0` is `651b3267bb899c2d19b3d38885bcf9c3f349f7ae`). All flags (`install --yes`, `doctor`, `--external-proxy`, `--ref`, `--commit`): docs/18.

Development / from a clone:

```bash
git clone https://github.com/archerhabibi/Melorin.git && cd Melorin
sudo bash melorin.sh install        # production install from a clone (docs/18)
# development
cd apps/api && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
alembic upgrade head && pytest -q
```

## Moving to a new server

```bash
# old server
melorin export                      # one encrypted file + a transfer code (shown once)
# new server (may be empty), after copying the file there
bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh) move /root/melorin-transfer-XXXX.kit
```

Then point the DNS records at the new server and run `melorin resume`. No transfer file? `move root@OLD-SERVER` fetches everything over SSH.

Full install, deployment, backup/restore and local development: [docs/18-OPERATIONS-DEPLOYMENT-DR.md](docs/18-OPERATIONS-DEPLOYMENT-DR.md). Database baseline: [docs/19-DATABASE-MIGRATIONS.md](docs/19-DATABASE-MIGRATIONS.md).

## Install notes

- Recommended server: 4 GB RAM (the compose memory budget is 3584 MiB). With an external reverse proxy use `EXTERNAL_PROXY=true` and bind to `127.0.0.1:18080`: `docker compose -f docker-compose.yml -f docker-compose.external.yml up -d --build`.
- Manual steps: `alembic upgrade head`, then the Admin bootstrap (create the first admin) and add panels / payment methods in the Admin panel; optional integrations (S3 backups, Google/Telegram login) are described in the docs below.

- Database: during pre-release development the Alembic baseline (`0001_initial_baseline`) was edited in place, so a development database created before v0.1.0 must be recreated (`alembic upgrade head` on an empty DB). From v0.1.0 on the baseline is not edited again: every schema change is a new forward migration.
- Refunds: gateway refunds run as a durable workflow (claim -> gateway call without locks -> ledger reversal); the worker's `refund_recovery_job` repairs interrupted ones, and providers without refund support (manual card) end in `manual_review`. Details: [docs/15-PAYMENTS-WALLET-FINANCE.md](docs/15-PAYMENTS-WALLET-FINANCE.md).
- Quality gate: `make guards` / `scripts/run_quality_gate.sh`. `npm audit` blocks runtime dependencies at `high` and dev tooling at `critical` (ADR-R2 in [docs/06](docs/06-ARCHITECTURE-DECISIONS.md)). Browser E2E (`e2e/`) is a blocking CI job.

## Documentation

All reference documents are bilingual (Persian first, then English). Start at [docs/00-DOCUMENTATION-INDEX.md](docs/00-DOCUMENTATION-INDEX.md).

- [Index / فهرست](docs/00-DOCUMENTATION-INDEX.md)
- [Product / محصول](docs/01-PRODUCT-OVERVIEW.md)
- [Architecture / معماری](docs/05-SYSTEM-ARCHITECTURE.md)
- [Admin UI / پنل ادمین](docs/09-ADMIN-UI-ARCHITECTURE.md)
- [API](docs/11-API-CONTRACTS.md)
- [Security / امنیت](docs/12-SECURITY-AUTHORIZATION.md)
- [Operations / عملیات](docs/18-OPERATIONS-DEPLOYMENT-DR.md)
- [Database / پایگاه داده](docs/19-DATABASE-MIGRATIONS.md)
- [Testing / تست](docs/20-TESTING-QUALITY-RELEASE.md)
- [Roadmap & debt / نقشه راه](docs/21-ROADMAP-TECHNICAL-DEBT.md)

`docs/STATUS.md` and `docs/API.md` are generated (`make docs`).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The previous long README is preserved in [docs/01-PRODUCT-OVERVIEW.md](docs/01-PRODUCT-OVERVIEW.md).

## License

Proprietary, **all rights reserved** (see [LICENSE](LICENSE)). The source is public so it can be read; it is not open source, and reading it grants no right to use, copy, modify, host or redistribute it. Use needs a separate written license from the owner. Third-party dependencies keep their own licenses.
