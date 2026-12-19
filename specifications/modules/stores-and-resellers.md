# Module Specification — Stores and Resellers

## 1. Responsibility

Stores represent tenant storefronts, memberships, reseller ownership, branding, pricing context, bot configuration and payment settings. Reseller application and lifecycle services coordinate approval, store creation, owner permissions, bot credentials, API keys, customer access and reseller-specific operations.

Primary areas: `kernel.models.stores`, `modules.reseller`, `modules.panelops.store_role`, `modules.panelops.store_usage`, `modules.panelops.sub_branding`, `core.deps`, `core.scope`, reseller bot runners.

## 2. Functional requirements

- **MEL-FR-STR-001:** Every store MUST have a stable identifier, status, kind, currency and public identity/slug as applicable.
- **MEL-FR-STR-002:** Membership status MUST be checked before customer operations.
- **MEL-FR-STR-003:** A customer session MUST remain bound to its store; switching store requires a new/explicitly re-bound context.
- **MEL-FR-STR-004:** Reseller application MUST support submission, review/approval/rejection and applicant notification.
- **MEL-FR-STR-005:** Store creation MUST validate domain/slug uniqueness and Telegram bot identity/token validity.
- **MEL-FR-STR-006:** Bot tokens MUST be encrypted at rest, never echoed/logged, and removed from the incoming chat when feasible.
- **MEL-FR-STR-007:** Reseller owners MUST only access their own store's customers, prices, payment review, branding, notices, usage and API credentials.
- **MEL-FR-STR-008:** Reseller store suspension MUST disable new sales and stop or suspend associated bot operations according to policy.
- **MEL-FR-STR-009:** Store-specific product and bundle prices MUST be explicit and currency-safe.
- **MEL-FR-STR-010:** Store-specific payment destinations and integration secrets MUST be isolated from other stores.
- **MEL-FR-STR-011:** Store deletion/closure MUST define treatment of customers, active VPN accounts, pending payments, balances, webhooks and audit history.
- **MEL-FR-STR-012:** Reseller API keys MUST be scoped, revocable, hashed or encrypted according to use, rate-limited and audited.

## 3. Reseller bot supervision

The reseller runner operates a Core-driven supervisor. It polls Core for active bots, maintains one isolated runner per store, restarts a bot when its fingerprint changes, stops it when disabled/suspended/token-removed, and reports status. A Core outage currently keeps the existing running bots rather than immediately stopping all of them.

Requirements:
- **MEL-INT-BOT-001:** The supervisor MUST isolate offsets, conversation state, HTTP context and token per store.
- **MEL-INT-BOT-002:** One store's bot crash MUST NOT stop other store bots.
- **MEL-INT-BOT-003:** Token changes MUST trigger a controlled restart; revoked tokens MUST not cause an infinite tight retry loop.
- **MEL-INT-BOT-004:** Status reporting MUST distinguish running, offline, error, revoked and stale heartbeat.
- **MEL-INT-BOT-005:** Supervisor polling failure MUST follow an explicit stale-configuration policy and alert operators.
- **MEL-INT-BOT-006:** Bot token retrieval endpoint MUST be internal-service authenticated and never available to customer/admin browser sessions.

## 4. Acceptance scenarios

- Customer of Store A cannot access a guessed order/account/payment ID from Store B.
- Reseller owner of Store A cannot manage Store B even if both stores share a user/person.
- Suspending a reseller causes new purchase attempts to fail and bot lifecycle to converge within the configured supervisor polling interval.
- Updating the bot token restarts only that store's runner.
- One malformed reseller bot configuration does not terminate healthy bot runners.
- A reseller API key revoked during use is rejected on the next authenticated request.

## 5. Open decisions

Define reseller commercial model, store closure/migration policy, custom domain verification, per-store resource quotas, bot state backup/retention, reseller API versioning and whether a reseller can have multiple stores.
