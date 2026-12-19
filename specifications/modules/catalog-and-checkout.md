# Module Specification — Catalog, Pricing, Bundles and Checkout

## 1. Responsibility

Catalog defines products, store availability, bundle composition, panel/target allocation, reseller price rules, quote calculation and coupon validation. Orders owns checkout and order lifecycle; wallet/payments own settlement and funding. Catalog MUST not directly provision VPN accounts or post financial ledger entries.

Primary code areas: `modules.catalog`, `modules.catalog.allocation`, `domain.pricing`, `domain.coupon`, `domain.product_snapshot`, `modules.orders`, `kernel.models.catalog`, `kernel.models.bundles`, `kernel.models.orders`.

## 2. Catalog concepts

- Product: canonical service/package attributes, duration, traffic, device limits, category, base price and currency.
- StoreProduct: store-specific enable/list flags and optional customer price.
- Bundle: customer-facing group of sale packages and panel selection/naming policy.
- StoreBundlePrice: store-specific product pricing in a bundle.
- Allocation: chooses eligible offers, reseller prices, route/target and sale candidate.
- Coupon: code, owner/scope, date/usage limits, eligible stores/products, discount cap, currency, combinability and funding source.
- Quote: authoritative price result for the current store and selected package/target.

## 3. Functional requirements

- **MEL-FR-CAT-001:** Public catalog MUST include only active, non-archived, non-test, store-enabled and listed products.
- **MEL-FR-CAT-002:** Reseller visibility MUST additionally honor reseller-enabled status and required store/bundle price configuration.
- **MEL-FR-CAT-003:** Product currency MUST match store currency unless a separately specified conversion service/policy exists; implicit conversion is forbidden.
- **MEL-FR-CAT-004:** Bundle list MUST expose only bundles with at least one sellable package and valid selectable panel/target options.
- **MEL-FR-CAT-005:** Quote MUST be calculated server-side from current store, product, bundle, target, customer eligibility and coupon rules.
- **MEL-FR-CAT-006:** Coupon code normalization MUST be deterministic; store-owned coupon precedence over platform coupon must be explicit and tested.
- **MEL-FR-CAT-007:** Coupon validation MUST enforce start/end, status, redemption limits, per-customer-per-store limit, store/product scope, minimum amount, currency, cap and funding policy.
- **MEL-FR-CAT-008:** Coupon redemption MUST be reserved/committed atomically with order settlement; concurrent redemption cannot exceed configured limits.
- **MEL-FR-CAT-009:** The quote and order MUST preserve a pricing snapshot so later catalog changes do not rewrite historical purchase facts.
- **MEL-FR-CAT-010:** Test products/accounts MUST be isolated from ordinary sale and controlled by explicit grants/quotas.

## 4. Checkout contract

The current order endpoint requires `Idempotency-Key` (8–100 characters) and accepts product, payment method, coupon, order kind, VPN account for renewal, bundle, selected panel, account name and renewal mode. Current service is wallet-only: gateways/manual transfers fund the wallet rather than directly paying the order.

Checkout sequence:
1. Resolve StoreContext and membership.
2. Normalize renewal mode and request identity.
3. Look up existing order by user + store + idempotency key.
4. If found, compare stored request identity; return existing order only when the request matches, otherwise return conflict.
5. Verify purchase/reseller feature flags and product/bundle/target sellability.
6. Lock the target VPN account for renewal and re-check eligibility after lock.
7. Calculate price/discount and reserve coupon redemption.
8. Debit wallet and create ledger postings.
9. Create order and state transition, snapshots and outbox event in one transaction.
10. Worker provisions/delivers asynchronously.

The exact internal call order should be kept in sequence tests; no external provider call should be performed while holding wallet/account locks unless the operation explicitly requires it and its timeout/compensation behavior is proven.

## 5. Order state requirements

- Every transition MUST be from an allowed prior state and have an actor/reason where appropriate.
- Paid orders MUST not be marked completed until provisioning succeeds and required delivery conditions are met.
- Provisioning failure MUST enter a recoverable failure path, including manual review or automatic refund only when policy permits.
- Renewal MUST be restricted to the same product/package where coded policy requires it and to an account owned by the requesting user in the current store.
- Queued renewals MUST be represented distinctly from immediate extension and reconciled with panel capabilities.
- Customer order reads MUST be StoreScope-limited; admin reads use admin APIs.

## 6. Acceptance scenarios

**Scenario A — hidden product:** disabled, archived, test-only or non-listed product is not returned in customer catalog and cannot be purchased by guessing its ID.

**Scenario B — currency mismatch:** a product priced in a different currency from the store is not silently converted or sold.

**Scenario C — idempotent retry:** retrying an identical checkout with the same key returns the original order; changing product/coupon/target with the same key returns conflict.

**Scenario D — competing renewal:** two concurrent renewal requests for the same account cannot both debit and create active renewal operations.

**Scenario E — coupon race:** simultaneous redemption attempts cannot exceed a global or per-customer cap.

**Scenario F — provisioning failure:** a paid order with a permanent provider failure follows explicit recovery/refund/manual-review policy and remains auditable.

## 7. Open decisions

Define public product taxonomy, whether catalog prices can be time-bound, price locking duration, bundle composition rules, target-selection UX, coupon stacking policy, reseller margin model and whether checkout should support direct gateway payment in a future version.
