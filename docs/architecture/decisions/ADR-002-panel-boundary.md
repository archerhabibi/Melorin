# ADR-002: What Melorin does on a destination panel

Status: **proposed** (2027-01-02). Needs the owner's decision; no code has changed.

## Context
The owner's boundary: Melorin mediates between users or stores and destination panels. It does not reimplement or
replace the panels' own functions. Earlier phases added operator tooling for PasarGuard (node, core, host, group and
template control, panel backup) that goes beyond mediation. Inventory: `../MEDIATION-MAP.md`, section 4.

## Proposed decision
1. A panel operation belongs in Melorin only if it is needed to sell, deliver, renew, return, support or account for
   something Melorin sold, or to decide whether it can be sold now (health, capacity).
2. Keep groups A and B. Group B stays a pass-through: Melorin stores no second copy of panel state.
3. Remove group C from the Melorin UI and API, and offer a link to the panel instead. Reading node and group state
   stays, because selling depends on it.
4. Decide group D item by item.

## Consequences
- Smaller API surface and a narrower panel credential (infrastructure and template permissions can be dropped).
- Operators use the panel's own screens for infrastructure work.
- Templates remain usable as destinations; they are just created on the panel.
- Removal touches the admin web, routes, OpenAPI snapshot, tests and the capability list. One pull request per feature.

## Alternatives
- Keep everything: no work now, but two places to operate a panel and a wider credential.
- Hide group C behind a feature flag: reversible, but the code and permissions remain.

## Questions for the owner
1. Remove group C, hide it behind a flag, or keep it?
2. Who backs up the destination panel's database: its operator, or Melorin?
3. Group D: which items stay?
