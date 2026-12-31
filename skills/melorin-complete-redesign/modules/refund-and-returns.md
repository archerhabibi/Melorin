# Module — Refund & Account Returns

Canonical policy: docs/designs/account-return-policy.md.

## Separate policies, shared financial engine
- Customer Return: customer-initiated, eligibility-gated, usage-based partial refund to the wallet of the original purchase store.
- Admin Refund: admin-initiated override remains a full refund, subject to the renewed-account restriction in the canonical policy.
- Both use shared Core ledger/refund primitives, audit trail and idempotency. Never fork wallet accounting.

## Existing implementation to audit before replacement
- `apps/api/melorin/modules/vpn_accounts/returns.py` currently owns eligibility and stages `AccountReturn`.
- `apps/api/melorin/modules/orders/service/account_return.py` and `refund.py` perform financial/panel effects.
- Legacy eligibility constants currently differ from the approved target (3 days, 5%, 3 returns per rolling 24 hours); do not preserve them by accident.
- `AccountReturn` is in `apps/api/melorin/kernel/models/vpn.py`; inspect current migrations, constraints and status transitions before designing the replacement.
- Existing tests include `apps/api/tests/service/test_account_return.py`, referral refund and concurrency tests. Read all related tests before changing behavior.

## Required behavior
- Core alone decides eligibility, live usage, calculations, state transitions and refund posting.
- Panel health/capability is a hard precondition. If panel access or required operation is unavailable, make no destructive account change and no money movement.
- Show an estimate before confirmation; compute final refund from a fresh post-disable usage reading.
- Snapshot exact pre-return state. Safe abort and admin rejection must restore the exact prior expiry, quota, status, panel configuration and metadata.
- External panel calls stay outside long DB transactions. Use durable state machine, retries and reconciliation.
- Refund exactly once with unique ledger idempotency key and DB constraints/locking.
- If refund commits but panel deletion fails, do not repeat or reverse refund; retain cleanup-pending state and retry deletion.
- Pending requests keep account disabled and block renewal/duplicate return.
- Reverse reseller cost proportionally from original purchase snapshot; reverse referral reward fully; reverse loyalty points granted by the purchase without ever making the customer's points balance negative or imposing a return penalty; release coupon according to original reservation semantics; retained deduction remains sales revenue.
- Customer must not see return counts; only authorized admins can. No negative points or extra loyalty penalty is applied for returning an account.

## Default policy
3 days from purchase; maximum usage 5%; free allowance 200 MiB; 2 automatic returns per rolling 30 days; third and later otherwise-eligible requests go to PENDING_ADMIN. All five settings are admin-configurable.

## State semantics
REQUESTED -> VALIDATING -> DISABLING -> FINAL_USAGE_CHECK. Then PENDING_ADMIN or REFUNDING -> REFUNDED -> PANEL_CLEANUP_PENDING -> COMPLETED. Safe abort/rejection: RESTORING -> REJECTED. Unknown external outcomes require reconciliation; never guess.

## Admin
Queue shows reason, account/order/customer/store, measured usage, quota, estimate/final deduction, refund and accounting breakdown. Approve/reject requires permission and audit note. Settings: eligibility days, max usage %, free bytes, auto count and rolling window days. Admin full refund is a separate action.

## Acceptance
Test 100 MiB and exactly 200 MiB -> full refund; >200 MiB within 5% -> exact partial formula; exactly 5% allowed; >5% rejected; 3-day boundary; test/unlimited/free/renewed/foreign-store accounts rejected; panel unavailable -> no changes; panel failure after disable -> exact restore/no money; third request -> pending; pending blocks renewal; rejection restores exact snapshot; double-click/concurrency/retry -> one refund; delete failure after refund -> cleanup retry only; reseller/referral/loyalty/coupon accounting correct; retained amount in sales reports; admin full refund remains distinct.
