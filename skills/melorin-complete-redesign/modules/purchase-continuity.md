# Purchase Continuity — Durable Top-up and Resume

## Objective
A customer who reaches an insufficient-wallet state must not lose the selected service, bundle/option, destination, username or coupon while topping up. The same flow must work in the main Telegram bot and customer website, survive restarts/refreshes and never place an order or debit money twice.

## Core rules
- The selected purchase intent is a *selection*, not a price authorization. Never trust a client-supplied amount, discount or quote after a delay.
- Persist the selection server-side with the top-up Payment before external payment/receipt work starts.
- Bind the idempotency key to the exact purchase intent. Reusing the key with a different intent is `409 IDEMPOTENCY_KEY_REUSE`.
- After the top-up is confirmed, retrieve the intent only through a store- and owner-scoped Core endpoint, re-quote with current catalog/panel/coupon rules, and ask the customer to confirm the refreshed order.
- Do not automatically create an order immediately after a wallet top-up. A price, product, destination or coupon may have changed; the customer must see and confirm the new quote.
- Top-up credit and later order debit are separate ledger transactions. Both are independently idempotent.

## Current implementation
- Request model: `apps/api/melorin/modules/payments/schemas.py` (`PurchaseIntentIn`, nested in `TopupRequest`).
- Durable storage: `Payment.meta.purchase_intent`, `purchase_intent_created_at`, `purchase_intent_expires_at`. No migration is needed; `Payment.meta` is existing JSON. Current intent TTL: 7 days after top-up creation.
- Provider create/retry paths preserve the intent metadata. Idempotency replay compares the exact intent as well as amount/provider/purpose.
- Owner-scoped resume endpoint: `GET /api/v1/stores/{store_id}/payments/{payment_id}/purchase-intent`. It only returns after `Payment.status == succeeded`, checks StoreScope ownership, and fails closed on expiry/missing metadata.
- Payment success notification carries a Telegram inline `ادامه خرید` button (`resume:{payment_id}`) when an intent exists. Outbox delivery passes the keyboard to Telegram; no keyboard is attached to ordinary top-ups.
- Main Telegram bot: `show_quote` stores a purchase/renewal intent when balance is insufficient; `create_topup` sends it to Core; receipt upload merges state instead of replacing the purchase flow; `cb_resume_purchase` retrieves the server intent, restores FSM selection/coupon/name and re-quotes.
- Website: CheckoutDialog delegates wallet navigation to App; App stores an account/store-scoped intent in localStorage, opens the Wallet tab, and passes the intent to the top-up API. Wallet stores the Payment ID and matching intent key in IndexedDB, restores after refresh/browser restart, polls payment status, retrieves the server intent after success and offers `ادامه خرید قبلی`. App re-quotes before reopening checkout. Successful order/logout/new explicit product selection clears the local envelope.
- Core quote now returns `product_name`, `traffic_gb` (0 = unlimited) and `duration_days`; Telegram invoice renders volume and duration from that quote.

## Failure and security behavior
- Receipt/top-up approval may be delayed; the browser restores the pending payment ID and polls again when Wallet is opened.
- If a payment is not succeeded, the resume endpoint returns 409. If intent expires, it returns 410; the wallet balance remains credited and the customer can start a fresh purchase.
- A stale/unavailable product, bundle, destination or coupon is revalidated by Core; do not silently substitute another option.
- Payment IDs are not bearer secrets. Resume always authenticates the user and enforces exact store/user ownership.
- Never debit on quote display, resume lookup or top-up approval. Debit only through the ordinary Core order command after explicit customer confirmation.

## Acceptance tests
- Telegram top-up carries the selected product/bundle/destination/name/coupon; receipt upload preserves FSM; approval notification has a resume button; callback restores selections and re-quotes.
- Website insufficient-balance action persists intent; top-up body includes it; approval polling restores it after refresh; Continue re-quotes; order uses the refreshed quote/coupon.
- Same idempotency key + same intent replays; same key + changed intent conflicts.
- Resume before success, by another user/store, without intent, or after expiry is rejected.
- Double callback/double click never creates a duplicate order or debit.
- Browser/Telegram process restart does not lose the server-side intent.
