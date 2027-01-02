# ADR-003: One owner for changes to an existing panel account

Status: **proposed** (2027-01-02). No code has changed.

## Context
Changes to an existing account reach the panel from `vpn_accounts`, `orders`, `panelops` and `worker`. Each call site
repeats capability checks, adapter seeding, closing and recording the sold entitlement, and they have drifted (one
passes the wrong object to `seed_adapter`). Linking an existing panel user has two paths. One adapter writes an
`orders` table directly. See `../MEDIATION-MAP.md`, sections 2, 3 and 5.

## Proposed decision
1. `vpn_accounts` exposes the only port for suspend, resume, extend, revoke, rotate and reset on an existing account.
   It checks the capability, builds and seeds the adapter, closes it and records the result (`sync.record_sale`).
2. `orders` (returns, refunds, renewal), `panelops` (bulk) and `worker` call that port. Worker handlers only dispatch.
3. Creating an account stays with `orders.provisioning` (re-create in `panelops` reuses it).
4. Adapters do not write domain tables. The upstream-bot purchase journal becomes a small interface that `orders`
   implements and passes in.
5. Linking an existing panel user is one service in `vpn_accounts`; the admin router only calls it.
6. An import-linter contract forbids `build_adapter` for lifecycle writes outside the port.

## Consequences
Behaviour should not change. Each step is a move with the existing tests before and after, one commit per call site.
It touches money paths (returns, refunds, renewal), so it follows the financial invariants work of Phase H4.

## Alternative
Leave the call sites and add a shared helper. Cheaper, but nothing stops the next caller from skipping it.
