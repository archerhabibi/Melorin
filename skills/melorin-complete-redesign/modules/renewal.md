# Renewal Grace Period

## Approved behavior
- Default grace period: **30 days** after the account's sold expiry time.
- The value is configurable to any integer from 0 through 3650 days (0 = no grace: renewable only until expiry).
- The setting is currently platform-wide (shared by Main Store and reseller stores); do not introduce a per-store override without an explicit product decision.
- Existing rules remain: same customer and store, same originally sold package/bundle/destination, account must be eligible and not revoked/archived/test, and a renewal already in progress blocks another renewal.
- Renewal is still a Core-owned rule; website, bots and admin UI must not implement independent day arithmetic.

## Current implementation
- Default constant: `apps/api/melorin/domain/renewal_policy.py` (`GRACE_DAYS = 30`, fallback only).
- Runtime setting: `SystemSetting` key `renewal.grace_days`, default 30 in `apps/api/melorin/core/settings_store.py`.
- Admin validation: `apps/api/melorin/modules/admin/settings.py`, integer 0..3650 only (`domain/renewal_policy.is_valid_grace_days`).
- Admin UI: Settings → Advanced → `مهلت تمدید اکانت منقضی‌شده`.
- Core reads the configured value in `apps/api/melorin/modules/vpn_accounts/renewal.py`; renewal offers, quote, order creation and account cards use the same value.
- Panel retention drift also reads the same setting. Effective retention is `max(panel.expected_retention_days, configured_grace_days)` so a panel cannot delete an expired user before the renewal window closes.
- No database migration is needed; the existing SystemSetting table stores the key.

## Invariants
- Compare timezone-aware UTC instants; do not round to calendar days.
- The grace window is based on the expiry time Melorin sold (`sold_expires_at`), not a mutable panel-side expiry.
- A changed setting applies immediately to new eligibility checks; it does not rewrite account expiry dates.
- The panel cleanup policy must retain expired users at least as long as the configured grace period.
- All debit, order and provisioning rules remain unchanged.

## Acceptance tests
- Default 30 days; configured 15 days; custom boundary; 1 and 3650 valid; 0, negative, boolean, string and 3651 rejected.
- Last instant inside the window accepted; first instant outside rejected.
- Website, Telegram, account list, renewal quote, order command and panel cleanup/drift agree.
- A panel retention shorter than the configured grace is reported as drift.
