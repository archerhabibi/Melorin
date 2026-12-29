# نقشهٔ قابلیت‌های §6 تا §10

مسیرها نسبت به ریشهٔ مخزن‌اند. `api/` یعنی `apps/api/melorin/`. آخرین تطبیق: `8812ebc8` (2026-12-29).

| § | قابلیت | کد | تست | commitها |
|---|---|---|---|---|
| 6 | اصلاح دستی کیف پول فروشگاه اصلی | `api/modules/wallet/manual_adjustment.py`، `api/modules/admin/wallet_adjustments.py`، `apps/admin-web/src/features/customers/{UsersView,WalletAdjust}.tsx` | `apps/api/tests/service/test_manual_wallet_adjustment.py` | `bc4faf36` |
| 7 | مهلت تمدید قابل تنظیم (۰ تا ۳۶۵۰) | `api/domain/renewal_policy.py`، `api/modules/vpn_accounts/renewal.py`، `api/modules/panelops/settings_drift.py`، `apps/admin-web/src/features/settings/SettingsView.tsx` | `apps/api/tests/service/test_renewal_core.py` | `bc4faf36`، `b9717a7c` |
| 8 | ادامهٔ خرید پس از شارژ | `api/modules/payments/` (`schemas.py`، `service.py`، `router.py`)، `apps/telegram-main/tgmain/handlers/` (`plans.py`، `wallet.py`)، `apps/store-web/src/` (`App.tsx`، `Dashboard.tsx`، `dashboard/DashboardWallet.tsx`) | `apps/api/tests/service/test_payments_service_db.py` | `bc4faf36`، `72589482`، `3f52e645`، `1d871862`، `f50fe18c` |
| 9 | یک پیام در `/start` | `apps/telegram-main/tgmain/core.py` (`cmd_start`) | `apps/api/tests/contracts/test_telegram_bot_flows.py` | `bc4faf36`، `3f52e645` |
| 10 | مرجوعی با بازپرداخت جزئی | `api/modules/orders/service/account_return.py`، `api/modules/vpn_accounts/returns.py`، `api/modules/admin/orders.py`، migration `0011_account_return_refund`، `apps/telegram-main/tgmain/handlers/accounts.py`، `apps/store-web/src/dashboard/DashboardAccounts.tsx`، `apps/admin-web/src/features/orders/OrdersView.tsx` | `apps/api/tests/service/test_account_return.py`، `apps/telegram-main/tests/test_account_returns.py` | `bc4faf36`، `3f52e645`، `cc18c493`، `463252af`، `9501a3cb`، `1007dbd5` |

سیاست مصوب مرجوعی: `docs/designs/account-return-policy.md`. فهرست routeها: `docs/API.md`.
