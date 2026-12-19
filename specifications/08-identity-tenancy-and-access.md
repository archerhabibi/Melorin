# Identity, Tenant Isolation and Authorization Design

## 1. Current model observed

The codebase separates user accounts from provider identities and introduces a Person graph to represent linked accounts/consolidation. Store context and StoreScope are used across business operations. Admin access is channel-sensitive and can require TOTP and IP restrictions. Refresh sessions are hashed and carry channel/store context. Trusted devices and identity-link review/consolidation models exist.

## 2. Target identity concepts

- **User Account:** Authentication principal and login/session lifecycle.
- **Identity:** External provider subject (email, Google, Telegram) bound to a user.
- **Person:** A higher-level human/account grouping, not itself an authentication principal.
- **Store Membership:** Explicit relation between user and store with role/status.
- **Session:** Authentication proof bound to channel, device and optional store.
- **Authorization Decision:** Policy result for actor + action + resource + tenant + context.
- **Admin Grant:** Separate privileged role/permission assignment and assurance level.

A Person merge MUST NOT implicitly merge login credentials or admin privilege. Identity linking and person consolidation are distinct operations.

## 3. Authorization policy contract

Authorization decision input:
`actor, action, resource_type, resource_id, store_id, channel, session_assurance, device_trust, request_context`.

Decision output:
`allow | deny | step_up_required`, reason code, policy version and audit classification.

Requirements:
- **MEL-ACC-001:** Default is deny.
- **MEL-ACC-002:** Authentication and authorization are separate checks.
- **MEL-ACC-003:** Every tenant-owned query MUST be scoped before data is returned; post-fetch filtering is not sufficient.
- **MEL-ACC-004:** Store ID from URL/body/header is untrusted until resolved against an authorized membership/session context.
- **MEL-ACC-005:** Cross-store access is denied even when the actor has a valid account in another store.
- **MEL-ACC-006:** Reseller owner permission is scoped to the owned store(s), not to global reseller role alone.
- **MEL-ACC-007:** Admin channel and admin assurance are required for privileged operations; customer channel sessions do not inherit admin privileges.
- **MEL-ACC-008:** TOTP/step-up requirements are defined per action risk, not merely per route group.
- **MEL-ACC-009:** Admin role changes, session revocation and account suspension invalidate active authorization promptly.
- **MEL-ACC-010:** API credentials have explicit scopes, expiry, revocation, IP allowlist and rate limit.
- **MEL-ACC-011:** Authorization failures must not reveal resource existence across tenants.
- **MEL-ACC-012:** All high-risk allow/deny decisions and policy changes are auditable without logging secrets.

## 4. Tenant isolation matrix

| Actor | Resource | Allowed scope |
|---|---|---|
| Customer | Wallet, orders, payments, VPN accounts, tickets, loyalty | Own user + active store context |
| Reseller owner | Customers, pricing, payments, accounts, branding, broadcasts, API keys | Explicit owned store(s) |
| Reseller API key | API resources | Store + declared scopes + IP/rate policy |
| Admin | Platform resources | Explicit role/area and action permission |
| System worker | Async aggregate | Event's store/resource scope and service identity |
| Panel webhook | Provider event | One verified panel identity; never broad store authority |
| Public visitor | Store catalog/config | Public store surface only; no private customer fields |

## 5. Session lifecycle

1. Authenticate provider credential/code.
2. Resolve or create User and Identity with uniqueness constraints.
3. Determine permitted channel/store context.
4. Apply risk checks and step-up requirements.
5. Issue refresh token hash and short-lived access credential/cookie.
6. Rotate refresh token with family reuse detection.
7. Revoke family on reuse/logout/admin revocation.
8. Update trusted device only after explicit trust flow.
9. Re-evaluate authorization on each request; do not trust stale role claims for sensitive actions.

## 6. Account linking and consolidation

Linking a provider identity:
- Requires fresh proof of control over both relevant identities where conflict exists.
- Creates a pending operation with expiry and one-time token hash.
- Stores evidence records separately from operation state.
- Prevents provider subject uniqueness collisions.
- Requires manual review for ambiguous person conflicts.
- Unlinking must preserve at least one usable authentication method unless recovery policy explicitly covers the account.

Person consolidation:
- Is a separate business operation from linking.
- Requires preflight and explicit approval for conflicting accounts.
- Uses deterministic source/target selection.
- Transfers wallet value through balanced ledger transactions.
- Handles referrals, commissions, orders, tickets, VPN accounts, sessions and membership links according to an explicit matrix.
- Is resumable/idempotent and leaves an immutable audit trail.

## 7. Acceptance scenarios

- Customer A guesses customer B's wallet/order/account/ticket ID: no data returned.
- Reseller A changes `store_id` to Store B: denied before resource mutation.
- Admin user session in customer channel invokes admin endpoint: denied.
- Admin role is removed while session remains active: next sensitive request denied.
- Refresh token from an old rotation family is replayed: family revoked and security event emitted.
- A Person has two User accounts: linking does not duplicate wallet balance or transfer admin grants.
- Unlinking last identity is rejected unless a recovery method is established.
- Expired link operation cannot be confirmed.
