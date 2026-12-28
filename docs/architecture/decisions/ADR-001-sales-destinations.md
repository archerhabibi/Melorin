# ADR-001: Panel / Destination / Bundle

Status: accepted (owner decision, 2026-12-26). Branch: `refactor/sales-destination-architecture-r1`.

## Context (v0.5.0)
- `bundle_members` links a bundle to a **panel**; every server of that panel is sellable through the bundle.
- `servers.target = NULL` inherits every group in `panels.config.group_ids`; capacity of a multi-group slot cannot be read from the panel.
- A destination is chosen by the worker **after** payment (`resolve_allocation`). An automatic bundle with no member passes checkout.
- Nothing reserves capacity; two paid orders can compete for the last place.

Verified on the test install (2026-12-26, read only): the PasarGuard panel lists 48 groups and returns an integer
`total_users` for every one of them, so `capacity_source=panel` is workable for single-group destinations. The stored
value is null today only because the one existing slot inherits all groups. It has no user templates.

## Decisions
1. **Panel** is only the technical connection (URL, kind, credentials, health).
2. **Destination** replaces Server (table, keys, classes, API). Pre-release, so no compatibility layer.
   Identity is `(panel_id, target_type, remote_target_id)`, unique.
   - PasarGuard: exactly one `group` or one `template`. Sanaei: exactly one `inbound`.
   - Providers without selectable targets (`upstream_bot`, `mock`) need no canonical target.
   - `legacy`: inherited or multi-target rows from before this change. Never sellable where the provider requires a target;
     existing accounts stay linked and renew as before.
   - Access to several groups at once is expressed as a PasarGuard user template (one remote object).
3. **BundleDestination** replaces BundleMember. It holds membership, order, label and a per-bundle sales limit, never capacity.
4. **BundleProduct** and bundle naming/selection policy stay on the bundle side (unchanged).
5. **Capacity** is counted once per destination, whatever the number of bundles.
   - `held` = reservations not yet turned into an account; `local` = Melorin accounts that occupy a place.
   - `capacity_source=panel`: `max(local, remote + local accounts created after the reading) + held`.
     A missing or stale reading (older than 10 minutes) is **not sellable**, never "empty".
   - `capacity_source=melorin`: `local + held`. The explicit choice where the panel cannot count (template, inbound).
6. **Reservation** (`destination_reservations`): `held -> consumed | released`, one per order.
   Created in the same transaction as the wallet debit, after locking the bundle row and then the candidate destinations
   in id order (`SELECT ... FOR UPDATE`). It stays `held` through every provisioning retry and review hold, is consumed only
   when the order completes, and is released on refund or cancel. An account row whose order still holds a reservation is
   not counted again in `local` (a failed attempt archives its stub account; consuming earlier would drop the place).
   No expiry job: payment is a synchronous wallet debit in that transaction. A direct gateway payment would need one.
7. **One allocation service** for every channel. The order stores `destination_id` at creation. The worker never picks
   another one; an unusable reserved destination retries and then refunds. No silent failover.
8. **Renewal** keeps the account's destination and does not reserve. A broken link is refused before payment.
   No act on an existing account may move it: a queued (prepaid) package and an admin plan change send only volume,
   time and device limit, never a user template or groups (PasarGuard replaces the account's groups with the
   template's). The product-to-template link stays as the admin's opt-in for those two acts. A plan change starts
   from zero usage, like a renewal.
9. **Manual** bundles: the customer picks a destination (bundle label, never the panel name). With exactly one eligible
   option the server accepts no selection. **Automatic** bundles refuse a selection.
10. A bundle is offered only while it has at least one eligible destination.
11. **Distribution** (automatic bundles only). Eligibility is applied first and is the same for every method: a full,
    disabled, unhealthy, missing or unknown-usage destination is never chosen. Then `bundle.balancing` orders the rest:
    - `round_robin`: oldest `last_assigned_at` first. The turn belongs to the destination, so bundles sharing it share it.
    - `least_active`: fewest accounts in service (`active` + `on_hold`; expired and used-up ones do not count) plus paid
      places on their way. `capacity_source=panel` uses the panel's per-group count, read every 2 minutes (2 requests per
      group), plus sales completed since; `melorin` uses Melorin's own accounts. An unknown count goes last (round_robin
      order among them). Do not mix capacity sources in one bundle if the numbers have to be comparable.
    - `least_fill`: lowest filled / capacity (counts expired users where the panel's total fills the place).
    - `fill_first`: bundle order until full.
    Choosing and reserving happen under the same locks, so simultaneous buyers see each other's places.

## Migrations 0006–0010 (details: ../../implementation/sales-destination-migration-plan.md)
1. Rename `servers` -> `destinations`; add identity and remote-usage columns.
2. Backfill identity from an explicit single target; anything else becomes `legacy` (no guessing). Duplicates: the oldest keeps the identity.
3. `vpn_accounts.server_id` and `orders.allocated_server_id` -> `destination_id`; `orders.selected_panel_id` -> `selected_destination_id`.
4. `bundle_members` -> `bundle_destinations`: a panel membership expands to each destination of that panel;
   the sold counter stays on one row only.
5. Create `destination_reservations`.
6. 0010 adds `destinations.remote_active`; downgrade moves `least_active` bundles back to `round_robin`.

Rollback of the data mapping is a restore of the pre-migration dump; a pg_dump is mandatory before upgrade.

## Consequences
- **Behaviour change:** today a new account receives all groups of the panel default. Afterwards it receives the one
  group (or template) of its destination. To keep "all locations in one account", create a template on the panel.
- Breaking API: `/admin/servers` -> `/admin/destinations`, `selected_panel_id` -> `selected_destination_id`.
