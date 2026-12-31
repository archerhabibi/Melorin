# Architecture Decisions — Store Finance & Purchase Redesign

## ADR-RD-001 — One Master Skill with focused modules
Decision: one entry-point Skill with focused module instructions; canonical product policies remain in docs/designs.
Reason: one execution contract, modular implementation guidance.

## ADR-RD-002 — Preserve Core-first modular monolith
Decision: Core owns business rules, authorization, DB writes and financial invariants. API/UI/Telegram are adapters.
Reason: consistent behavior across channels and existing import boundaries.

## ADR-RD-003 — Customer Return and Admin Refund are separate policies
Decision: customer returns use configurable eligibility and partial refund; admin refunds retain full-refund behavior. Share ledger/refund primitives and audit.
Reason: admin override must not weaken customer policy.

## ADR-RD-004 — Exact restoration on rejected return
Decision: snapshot pre-return account state and restore exact prior state on admin rejection or safe pre-refund abort.
Reason: rejection must not shorten or extend customer entitlement.

## ADR-RD-005 — 30-day recommended renewal grace default
Decision: replace fixed 10-day window with configurable days; recommended default 30, supports 15 and any valid number.
Reason: user requested flexible renewal window.

## ADR-RD-006 — Durable purchase intent
Decision: persist checkout intent server-side and resume after top-up only after fresh validation; require confirmation if quote/availability changed.
Reason: browser/FSM state alone is insufficient for delayed approval, refresh or process restart.


## ADR-RD-005 — Shared manual wallet adjustment command
Decision: Main Store and reseller manual customer-wallet changes use one Core wallet command and the same double-entry ledger. The contra-account is selected by store kind: Main Store manual-adjustment clearing account versus reseller cash.
Reason: consistent authorization, locking, idempotency and audit without conflating the economic meaning of platform corrections with reseller cash receipts.


## ADR-2026-12-28-01 — Durable purchase intent belongs to Payment metadata
- Decision: persist a typed, price-free `purchase_intent` in the existing Payment JSON metadata when creating a wallet top-up.
- Rationale: this is a top-up-specific continuation token; existing Payment lifecycle, ownership and idempotency already exist. Avoid an unnecessary table/migration until intents need independent lifecycle/reporting.
- Expiry: seven days from top-up creation. Retrieval is allowed only after successful top-up and only to the same user/store.
- Resume always re-quotes in Core and requires explicit customer confirmation. The stored intent never authorizes a debit.

## ADR-2026-12-28-02 — Renewal grace is a platform-wide setting
- Decision: `renewal.grace_days` is a global SystemSetting, default 30, editable from Admin Settings → Advanced, allowed range 1..3650.
- Rationale: current settings infrastructure is platform-wide; no product requirement yet justifies per-store divergence.
- PanelOps must retain users for at least `max(panel.expected_retention_days, configured_grace_days)`.
