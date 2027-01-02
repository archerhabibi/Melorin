# Agent handoff baseline (Phase H0)

Recorded 2027-01-02 UTC. This is a snapshot: re-check everything before relying on it.

The repository is public. Security findings and their statuses are deliberately NOT in this file. They are kept on the server, outside the repository.

## Git (H0-001)

- Code commit: `40752e86bc37aec27d3d6caf9fb31072c8f13460` (tag `v0.7.0`, equal to `origin/main` when checked).
- Live checkout `/opt/melorin`: detached HEAD, no tracked modification, no stash, one worktree.
- Untracked before this work: `AGENTS.md` and three folders under `.claude/skills/` (local agent notes). They must stay uncommitted.
- Push goes over SSH; authentication works.

## Runtime (H0-002)

- Compose project `melorin`: 12 services running and healthy; one-shot `migrate` and `secrets_init` exited 0.
- `api`, `worker`, `backup` started 2026-12-31 12:03 UTC; bots and web apps 2026-12-31 10:23 UTC.
- The code inside the `api` container is byte-identical to the commit (447 Python files).
- Schema head `0012_ticket_author_kind`. `/health` and `/health/ready` return ready.
- Host: 2 vCPU, 3.7 GiB RAM, 25 GiB free disk. Database size 16 MB.
- Logs, last 36 h: the only error matches were in the two Telegram bots (includes upstream 502 from Telegram).

## Test baseline on `40752e86` (H0-005)

Run on a clean clone in throwaway containers on 2027-01-01/02:

| Gate | Result |
|---|---|
| Guards: secrets, frontend contracts, release matrix, G001-G010, quality config, API client snapshot, ops baseline, docs | pass |
| `lint-imports` / `ruff check` / `ruff format --check` / `mypy` | pass (9 contracts kept; 839 files; 447 files) |
| Alembic `upgrade head`, `check`, migration smoke (throwaway PostgreSQL) | pass |
| `pytest -m "not integration"` on SQLite | 4182 passed, 69 skipped |
| `telegram-main` / `telegram-reseller` tests | 178 / 46 passed |
| `store-web`: lint, typecheck, format, tests, build | pass (250 tests, 43 files) |
| `admin-web`: lint, typecheck, format, tests, build | pass (634 tests, 79 files) |

Not obtained locally: the PostgreSQL pytest lane (stopped at about 11 percent, no result), `-m integration`, the coverage gate, browser E2E, and `preflight.py --runtime` (needs npm and docker together).

GitHub CI on the same commit: `quality`, `quality-suite`, `postgres-lane`, `web-e2e`, `deploy`, `backup-restore-move` succeeded.

Two red jobs, not yet analysed:

- `pin` (pin-images workflow), failed at the step that opens a pull request.
- `menu` on tag `v0.7.0` (server drill), failed at "Install, use and uninstall through the menu".

## Module map (H0-004)

Static imports only, from `apps/api/melorin`. "Imports" lists the `modules/*` that a unit imports.

| Unit | Files | Lines | Imports |
|---|---:|---:|---|
| modules/admin | 49 | 7573 | broadcast, catalog, channel_gate, identity, orders, panel_integrations, panelops, payments, reports, reseller, tickets, vpn_accounts, wallet |
| modules/panel_integrations | 40 | 6288 | - |
| modules/panelops | 24 | 4901 | panel_integrations, vpn_accounts |
| modules/payments | 27 | 4285 | panel_integrations, wallet |
| modules/identity | 27 | 4260 | channel_gate, referral, wallet |
| core | 41 | 4042 | - |
| domain | 35 | 3406 | - |
| modules/reseller | 32 | 3382 | broadcast, catalog, orders, panelops, payments, tickets, vpn_accounts, wallet, webhooks |
| modules/vpn_accounts | 18 | 3055 | panel_integrations |
| modules/catalog | 15 | 2895 | panel_integrations, vpn_accounts, wallet |
| modules/orders | 15 | 2760 | catalog, notifications, panel_integrations, panelops, vpn_accounts, wallet |
| backup | 15 | 2715 | - |
| worker | 15 | 2072 | eventcenter, identity, loyalty, notifications, orders, panel_integrations, panelops, payments, referral, reseller, vpn_accounts, wallet, webhooks |
| kernel | 18 | 1882 | - |
| channels | 8 | 1386 | identity |
| modules/loyalty | 13 | 1264 | wallet |
| modules/reports | 11 | 1135 | orders, reseller |
| modules/eventcenter | 8 | 1068 | - |
| modules/tickets | 6 | 843 | - |
| modules/referral | 7 | 764 | eventcenter, wallet |
| modules/wallet | 6 | 716 | - |
| others (webhooks, broadcast, channel_gate, notifications, cli, app) | - | under 320 each | - |

- No pair of modules imports each other. `domain`, `kernel` and `core` import no module.
- Largest files: `modules/payments/service.py` (1066), `modules/orders/service/account_return.py` (996), `backup/restore.py` (875), `modules/panel_integrations/adapters/upstream_bot/adapter.py` (667), `modules/admin/panels.py` (515).
- Data flow and domain ownership (user, API, adapter, destination panel) are Phase H2 work.

## Working rules found on the server that disagree

- Older local notes (untracked) ask for one agreed branch and their own `HANDOFF.md`. The owner's newer handoff asks for a dedicated branch and `PROGRESS.md`. The newer one is followed.
- Older notes advise against test or restore containers on this server. The newer handoff requires an isolated restore drill. The newer one is followed, with isolated containers only.
- A push or merge to `main` deploys to this server automatically. Do not do it without the owner's approval.
- The written handoff note describes a branch, a Caddyfile edit and other containers that do not exist on this server. It was probably written from another machine or image; the owner should confirm.
