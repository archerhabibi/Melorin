# Application Specification — Web Clients and Shared Web Packages

## 1. Applications

The repository includes two Vite/React-style browser applications:
- **Admin Web:** platform operator control plane with authentication/session shell, navigation, dashboards and feature areas for catalog, customers, orders, payments, panels, reseller stores, reports, identity, loyalty, tickets, settings and operations.
- **Store Web:** public storefront and customer/reseller experience, including catalog, purchase, wallet, accounts, linking, loyalty, referral, reseller settings and support.

Shared packages include `@melorin/api-client` and `web-kit`. The store web public API helper uses the shared typed API client. Admin has API helpers and app shell/session modules.

## 2. Functional requirements

- **MEL-FR-WEB-001:** Browser clients MUST be presentation-only; Core owns authorization, price, store context and business state.
- **MEL-FR-WEB-002:** Every API call MUST use the canonical API client or a documented exception with equivalent security/error behavior.
- **MEL-FR-WEB-003:** API schemas/types MUST be generated or validated against the same OpenAPI contract used by Core.
- **MEL-FR-WEB-004:** Access/refresh credentials MUST not be persisted in unsafe browser storage; cookie flags and CSRF model must be explicit.
- **MEL-FR-WEB-005:** Admin UI MUST hide unavailable actions for usability but backend authorization remains authoritative.
- **MEL-FR-WEB-006:** UI MUST distinguish loading, empty, stale, permission denied, validation error, conflict and dependency outage states.
- **MEL-FR-WEB-007:** Destructive and financial actions MUST show confirmation, amount/currency, target and consequences.
- **MEL-FR-WEB-008:** Long-running jobs MUST show progress and final per-item result.
- **MEL-FR-WEB-009:** User-facing errors MUST map stable API error codes to localized messages.
- **MEL-FR-WEB-010:** Responsive, keyboard and screen-reader behavior MUST be tested.
- **MEL-FR-WEB-011:** Bundle budget, dependency policy, lockfile consistency and static checks MUST be enforced in CI.
- **MEL-FR-WEB-012:** Client-side cached data MUST be invalidated after mutations affecting wallet, orders, accounts, store settings or permissions.

## 3. Admin application areas

The admin feature tree indicates separate views for authentication, broadcast, catalog/products/bundles, coupons, customers, dashboard, Event Center, identity, loyalty, orders, panel operations, panels, payments/receipts, referrals, reports, resellers, settings, stores, tickets and VPN accounts.

Each feature document should specify: page purpose, actor/permission, data queries, mutations, loading/empty/error states, confirmation requirements, pagination/filtering, accessibility and corresponding API operation.

## 4. Store application areas

Store web includes landing/storefront, plans, purchase, dashboard, account inquiry/tools, subscriptions, wallet, pending purchases, identity linking, Google/Telegram sign-in, loyalty, referral, reseller onboarding/settings and ticket support. The same flow must be available through Telegram where product parity is intended.

## 5. Acceptance scenarios

- A customer cannot reveal another store's account by editing a route parameter.
- Admin read-only role sees data but cannot execute write action even if UI is manually manipulated.
- API error `IDEMPOTENCY_KEY_REUSE` is presented as a conflict, not a generic network error.
- A stale wallet balance is refreshed after a top-up/purchase result.
- Keyboard-only user can complete sign-in and checkout.
- Generated API client drift causes CI failure.

## 6. Open decisions

Define design system ownership, localization architecture, accessibility conformance target, browser support matrix, offline behavior, analytics/telemetry consent and whether admin/store apps should share a component system.
