# Module Specification — Identity, Person and Access

## 1. Responsibility and boundary

Identity owns user authentication, credentials, sessions, identity-provider callbacks, channel-bound session issuance, account linking and person consolidation/review. Core authorization dependencies consume verified identity/session context; feature modules must not implement independent authentication.

Primary code areas: `melorin.modules.identity`, `melorin.modules.identity.account_linking`, `melorin.modules.identity.routes`, `melorin.core.security`, `melorin.core.channel`, `melorin.core.deps`, `melorin.domain.account_linking`, `melorin.domain.identity_link`, `melorin.kernel.models.identity`, `melorin.kernel.models.person`.

## 2. Actors and flows

Supported code paths include email/password/code, Google sign-in and redirect/PKCE, Telegram bot approval and Telegram OIDC, refresh/logout, admin invite, account linking, reauthentication and identity review. Admin sign-in is separate and requires admin-channel context and TOTP.

### Sign-in sequence
1. Client starts an enabled identity method.
2. Core validates rate limits, challenge/nonce/state and provider response.
3. Core resolves or creates the corresponding User/identity record under the linking policy.
4. Core checks account/person status and channel eligibility.
5. Core issues an access token with user, channel and store context and a refresh token stored as a hash.
6. Client receives the access credential and refresh cookie/token according to the channel flow.
7. Refresh rotates token family; replay/revocation must invalidate the appropriate family/session according to the implemented policy.

### Account linking
Linking is a security-sensitive merge of identities, not a simple update to an email/phone field. Evidence can require reauthentication, review and audit. Person consolidation can route wallet access to a central user while preserving source wallet state.

## 3. Functional requirements

- **MEL-FR-ID-001:** Support only explicitly enabled sign-in methods; disabled providers MUST fail with a stable error.
- **MEL-FR-ID-002:** Verification codes MUST expire, have bounded attempts and be rate-limited by relevant account/IP dimensions.
- **MEL-FR-ID-003:** Passwords MUST be stored only as salted memory-hard hashes; successful legacy verification SHOULD transparently upgrade the hash.
- **MEL-FR-ID-004:** Unknown-account and wrong-password responses MUST not reveal account existence.
- **MEL-FR-ID-005:** Access tokens MUST include issuer, audience, expiry, user identity and channel/store binding.
- **MEL-FR-ID-006:** Refresh credentials MUST be opaque, hashed at rest, rotated and revocable.
- **MEL-FR-ID-007:** A customer session MUST NOT acquire admin authority by changing client claims or using an admin account through a customer channel.
- **MEL-FR-ID-008:** Admin session MUST require privileged user, admin channel, TOTP and configured IP restrictions.
- **MEL-FR-ID-009:** Account linking MUST require sufficient proof of control over both identities or an explicit reviewed recovery path.
- **MEL-FR-ID-010:** Identity conflicts MUST be represented as reviewable cases with actor, evidence, status and audit trail.
- **MEL-FR-ID-011:** Person consolidation MUST preserve wallet, order, payment and ownership invariants; no data may become inaccessible due to routing.
- **MEL-FR-ID-012:** Logout, password change, TOTP reset, user deactivation and admin demotion MUST invalidate relevant sessions.

## 4. Security and edge cases

- Normalize Persian, Arabic-Indic and full-width digits before comparison or lookup where numeric identifiers/codes are accepted.
- Compare secrets using constant-time byte comparison.
- Use nonce/state/PKCE and strict redirect URI validation for OAuth/OIDC.
- Avoid logging authorization codes, bot tokens, passwords, refresh tokens, identity-provider tokens or recovery secrets.
- Handle concurrent refresh, duplicate link attempts, code replay, identity-provider timeout and a user blocked during an active session.
- A linked identity MUST not be silently reassigned between users.
- A foreign user's account-link review ID must behave as not found.

## 5. API and data contracts

The identity composition router exports auth and me route families. Exact paths/schemas are generated from runtime OpenAPI and must be captured in an endpoint appendix. Data includes users, verification codes, refresh tokens, terms acceptance, identity link review and person records.

## 6. Acceptance scenarios

**Scenario A — cross-channel token:** Given a customer authenticated in Store A's Telegram bot, when the token is presented to an operation requiring Store B context, then Core rejects it or resolves only the token's bound store; it must not authorize Store B.

**Scenario B — admin demotion:** Given an administrator with an active access token, when the account loses super-admin status, then the next privileged request is rejected even if the JWT has not expired.

**Scenario C — concurrent refresh:** Given one refresh token, when two refresh requests race, at most one rotation succeeds and replay handling follows a documented family-revocation policy.

**Scenario D — linking conflict:** Given an identity already owned by another user, a linking request must not overwrite ownership; it enters the defined conflict/review flow.

**Scenario E — Persian digits:** Given a valid numeric code represented with Persian digits, the normalization policy produces the same canonical comparison result as ASCII digits.

## 7. Open decisions

Define identity uniqueness rules, email/phone verification policy, account recovery assurance, session lifetime by channel, device/session management UX, person-merge reversibility, and legal basis/retention for identity evidence.
