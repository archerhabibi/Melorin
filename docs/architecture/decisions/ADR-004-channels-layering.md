# ADR-004: Break the channels cycle

Status: **proposed** (2027-01-02). No code has changed.

## Context
`channels/telegram` holds two different things: inbound sign-in adapters, which depend on `identity`, and the outbound
Bot API client (`bot_api`), which `eventcenter`, `channel_gate`, `notifications`, `reseller`,
`admin` and `worker` use. Together they form a
package-level cycle that the import-linter layer contract does not cover. See `../MEDIATION-MAP.md`, section 5.

## Proposed decision
1. Move `bot_api` to a leaf package (for example `melorin/integrations/telegram/`) that imports only `core` and `domain`.
2. Keep `channels/` for inbound adapters only.
3. Add contracts: no module except `admin` imports `melorin.channels`; the new leaf imports no module.
   `admin` also uses sign-in helpers (`oidc`, `web`, `trust`) for its settings screens. Moving those too, so the
   exception can be dropped, is a later step.

## Consequences
Import paths change in nine files that use the client, and in their tests. No runtime behaviour changes. Small, and safe to do on its own.

## Alternative
Add only a contract that tolerates today's edges. It documents the cycle without removing it.
