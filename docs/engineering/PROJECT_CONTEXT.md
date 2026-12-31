# زمینهٔ پروژه (خلاصه و ارجاع)

راستی‌آزمایی: 2026-12-29 روی `8812ebc8` (کد اجرا برابر نصب زنده `596e25f0`).

- **ساختار:** مونولیت ماژولار Core-first. `apps/api` (Python 3.12، FastAPI، SQLAlchemy async، worker با arq)، `apps/telegram-main`، `apps/telegram-reseller`، `apps/admin-web` و `apps/store-web` (React 18، Vite، TypeScript)، `packages/api-client` و `packages/web-kit`.
- **اجرا:** Docker Compose با PostgreSQL 16، Redis 7، Caddy، Prometheus، Alertmanager و سرویس backup.
- **قواعد پول:** دفتر دوطرفه، کیف پول جدا برای هر فروشگاه، مبلغ صحیح (`IRT`)، کلید idempotency. همهٔ محاسبه‌ها در Core است.
- **تنظیمات:** جدول `system_settings` با پیش‌فرض‌های `apps/api/melorin/core/settings_store.py`.

جزئیات: `docs/04-BUSINESS-RULES.md`، `docs/05-SYSTEM-ARCHITECTURE.md`، `docs/07-DOMAIN-DATA-MODEL.md`، `docs/14-ORDERS-VPN-PROVISIONING.md`، `docs/15-PAYMENTS-WALLET-FINANCE.md`، `docs/18-OPERATIONS-DEPLOYMENT-DR.md`.
