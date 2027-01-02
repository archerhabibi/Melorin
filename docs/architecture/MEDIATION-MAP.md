# Mediation map: user to destination panel and back (Phase H2)

Code read at `40752e86` (v0.7.0) on 2027-01-02. Paths are relative to `apps/api/melorin/` unless noted.
This is a snapshot: re-check the code before relying on it. Proposed changes are in `decisions/ADR-002` to `ADR-004`.

Melorin is a mediator: it takes the request, applies sales and access policy, asks a destination panel to act,
tracks the result and records the outcome. The panel owns the live account (usage, expiry, status, link).

## 1. Purchase and renewal path (H2-001)

```mermaid
sequenceDiagram
    participant C as Web / Telegram bot
    participant A as Core API
    participant DB as PostgreSQL
    participant W as Worker
    participant P as Destination panel
    C->>A: POST /api/v1/stores/{store}/orders (Idempotency-Key)
    A->>A: checks, plan_sale (bundle, destination, name, price)
    A->>DB: one commit: order, reserved place, ledger debit, status paid, outbox event
    A-->>C: order (paid)
    W->>DB: claim outbox event (every 2 s, SKIP LOCKED)
    W->>DB: lock order, mark provisioning, record attempt, commit
    W->>P: create_account or renew (through the adapter)
    P-->>W: account (or a classified error)
    W->>DB: account active, order completed, place consumed, events
    W-->>C: Telegram delivery (QR and link); web polls the order
```

| Step | Where | What it guarantees |
|---|---|---|
| Channels | `apps/store-web`, `apps/telegram-main/tgmain`, `apps/telegram-reseller` (reuses `tgmain`) | HTTP only: the bots import no database or core module |
| Entry | `modules/orders/router.py` to `modules/orders/service/create.py::create_order` | Same rules for every channel; idempotency by key and request identity |
| Policy | `modules/catalog/allocation/sale.py::plan_sale` | Bundle, destination choice, account name and price are decided before money moves |
| Money and place | `modules/orders/service/payment.py::pay_with_wallet`, `catalog/allocation/reservation.py::hold_place` | One transaction; no payment for a new account without a reserved destination |
| Queue | `worker/arq_app.py::poll_tick`, `worker/runner.py` | Transactional outbox; leased claims; per-topic handlers |
| Provisioning | `modules/orders/provisioning.py::provision_order` | Row lock plus `provisioning` state as the single-writer lease; commit before the network call |
| Allocation | `reservation.py::resolve_allocation` | The worker uses the reserved destination; no silent failover. A renewal keeps the account's own |
| Adapter | `panel_integrations/adapters/registry.py::build_adapter` | Credentials decrypted per call; the destination target is merged only for new accounts |
| Ownership on the panel | `panelops/panel_admins.py::owner_for` | A new account belongs to its store's panel admin |
| Errors | `adapters/base.py::ErrorKind` | `permanent` stops (upstream-bot orders keep the retry path); `transient` retries; `unknown` reads the panel back first |
| Retries | `provisioning.py::_fail` | 4 attempts, backoff 5/7/10 s (settings), then automatic refund or hold for review |
| Result | `orders/delivery.py::deliver_order`, reward and webhook handlers | Delivery deduplicated through `Notification`; link read from the panel |

Panel to Melorin (keeping the record true):

| Path | Where | Cadence |
|---|---|---|
| Webhooks | `panelops/webhook_router.py` then `panel_events.py` | pushed; processed every 10 s |
| Live reads for screens | `vpn_accounts/live.py` with `panel_integrations/reader.py` | on request, short cache |
| Health | `worker/jobs_panels.py::panel_health_job` | 2 min |
| Expiry and near expiry | `worker/jobs_accounts.py` | 5 min / 15 min |
| Reconciliation | `jobs_panels.py::reconciliation_job` | hourly |
| Store admins: sync and limits | `panel_admin_sync_job`, `store_governance_job` | 15 min |

Other writes to the panel: returns (`orders/service/account_return.py`), account tools (`vpn_accounts/account_tools.py`),
plan changes (`vpn_accounts/plans.py`), refunds (`worker/runner.py::revoke_account`, `rollback_renewal`),
bulk operations (`panelops/bulk_runner.py`), platform-admin operations (`modules/panelops`).

## 2. Ownership (H2-002)

| Unit | Owns | Also writes today (to tidy, ADR-003) |
|---|---|---|
| `orders` | Order state machine, payment, provisioning, refunds, returns | `VpnAccount` |
| `vpn_accounts` | Account lifecycle: sync, renewal, plans, tools, live reads, reconcile | creates an `Order` in `manual_assign` |
| `panel_integrations` | Adapters, capability probe, capacity and health readings, targets, templates | `Panel`, `Destination`; the upstream-bot adapter writes `Order.panel_operation_state` |
| `panelops` | Platform-admin operations on panels, store panel admins, bulk work, events | `Panel`, `VpnAccount` |
| `catalog.allocation` | Choosing and reserving a destination | `Order.destination_id`, `Destination.last_assigned_at` |
| `admin` | HTTP layer for the platform admin | `Panel` and `Destination` rows; `attach_account` holds lifecycle logic |
| `worker` | Dispatch and schedules | `VpnAccount` (revoke and renewal rollback live here) |

`Order` and `VpnAccount` are each written by five units. `Wallet`, `LedgerEntry`, `Payment` and `Ticket` have one writing module each.

## 3. Adapters and capability contract (H2-003)

Protocol and flags: `adapters/base.py`. Declaration per family: `adapters/providers.py`.

| Capability | PasarGuard | Sanaei (3x-ui) | Upstream bot |
|---|---|---|---|
| Declared flags (of 23) | 23 | 4: suspend, extend, subscription_url, traffic_reset | 2: subscription_url, extend (only if renewal is enabled) |
| Destination target | group or template | inbound | none |
| Per-store panel admin, webhooks, capacity listing | yes | no | no |
| Contract tests | yes | yes | yes (adapter tests) |

- Optional operations are gated with `supports()` / `capabilities_of()` in account tools, bulk work and returns.
- `providers.py` says callers should not compare `panel.kind`; at least 16 lines outside the adapters still do
  (`panelops`, `orders/provisioning.py`, `admin/panels.py`, `core/health.py`, `worker/jobs_panels.py`).
- Latent defect: `orders/service/account_return.py` calls `seed_adapter(adapter, panel)` twice; the function takes an
  account. No effect today: only the upstream-bot adapter uses the seed, and it cannot suspend, which returns require.
- Not proven here: behaviour against a live PasarGuard or Sanaei (H5-007).

## 4. Panel functions inside Melorin (H2-004)

The product boundary says Melorin does not replace the destination panel. Current surface, by kind:

| Group | What | Proposal (ADR-002) |
|---|---|---|
| A. Mediation | create, renew, revoke, suspend for returns; capacity, health and status reads; destination discovery; link delivery; webhooks; reconciliation; per-store panel admin | keep |
| B. Delegated actions on a sold account | rotate link, devices, usage history, traffic reset, queued plan, compensation, bulk extend and disable | keep as pass-through, store no copy |
| C. Panel operator functions | reconnect or sync a node, restart a core, enable or disable nodes, hosts and groups, create or edit user templates, back up the panel's own database | remove from Melorin and link to the panel |
| D. Borderline | settings drift check, panel metrics, API key and role provisioning, subscription page branding, subscription check, connection-IP view | owner decides one by one |

Nothing is removed until the owner decides.

## 5. Dependencies and parallel paths (H2-005)

Method: AST scan of 447 files, including imports inside functions. Writes are found by a heuristic, so treat the
counts as a lower bound.

- The 9 existing import-linter contracts pass on this commit.
- There is a **package-level cycle**: `channels` imports `identity`; `identity` reaches `channel_gate` and, through
  `referral`, `eventcenter`; both import `channels.telegram.bot_api` (`notifications` and `reseller` use that client too).
  The layer contract lists only `modules/*`, so it
  cannot see it (ADR-004). This corrects the Phase H0 note, which only ruled out two-module cycles.
- Parallel paths for one job:
  - linking an existing panel user to an order: `admin/orders.py::attach_account` and `vpn_accounts/manual_assign.py`;
  - changing an account on the panel (`extend_account`): `vpn_accounts` (renewal, tools), `orders` (returns),
    `panelops` (bulk), `worker` (renewal rollback).
- Models live in `kernel`, so any module can write any table; nothing enforces the ownership table above.
