# Main Store Wallet Manual Adjustment

## Current implementation
- Shared Core command: `apps/api/melorin/modules/wallet/manual_adjustment.py`.
- Main Store admin API: `GET/POST /api/v1/admin/users/{customer_id}/wallet` in `modules/admin/wallet_adjustments.py`.
- Admin Users detail drawer shows Main Store wallet and manual credit/debit actions.
- Reseller customer adjustment endpoint delegates to the same Core command while retaining its reseller cash contra-account, historical idempotency prefix, existing cap and audit action.

## Invariants
- Main Store and reseller wallets/contra accounts remain isolated by StoreScope.
- Every manual change is an immutable double-entry ledger transaction, never a direct balance edit.
- Require positive amount, explicit reason and confirmation; record actor/store/customer/amount/reason in audit.
- Lock the wallet row; prevent overdraft; idempotency replay is safe; reusing a key for a different amount/direction/customer/store conflicts.
- Main Store uses `store:{store_id}:manual_wallet_adjustment` as its balancing account. Never use reseller cash accounts for Main Store adjustments.
- Permission is server-side `payments:rw`; Support/Viewer remain read-only.

## Acceptance tests
Credit, debit, overdraft, no wallet, store isolation, same-key replay, changed-request key conflict, audit trail, concurrent debits, and reseller regression tests.
