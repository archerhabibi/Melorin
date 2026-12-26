# پیشرفت بازطراحی مسیر فروش (Panel / Destination / Bundle)

شاخه: `refactor/sales-destination-architecture-r1` · مبنا: `a363864a` (`v0.5.0`) · تصمیم: [ADR-001](../architecture/decisions/ADR-001-sales-destinations.md)

| Phase | عنوان | وضعیت |
|---|---|---|
| 0 | Baseline و ایمنی | انجام شد |
| 1 | مدل دامنه و طرح migration | انجام شد |
| 2 | Schema و migration | در حال انجام |
| 3 | کشف مقصد و مدیریت آن | — |
| 4 | ظرفیت و سلامت | — |
| 5 | بسته و کاتالوگ | — |
| 6 | قیمت‌گذاری، رزرو، پرداخت، ساخت | — |
| 7 | پنل مدیریت | — |
| 8 | فروشگاه و ربات‌ها | — |
| 9 | یکپارچه‌سازی و آماده‌سازی انتشار | — |

## Phase 0 — Baseline و ایمنی (2026-12-26)

### Git و Push
- شاخه کاری روی `a363864a` ساخته شده است.
- **Push ممکن نیست:** هیچ اعتبارنامه GitHub روی سرور تنظیم نشده (`git push --dry-run` نام کاربری می‌خواهد). commitها محلی می‌مانند.

### داده و Backup
- Backup (خارج از Git): `/root/melorin-redesign-backups/pre-redesign-20261226T063029Z.dump` به همراه `.sha256`.
- restore روی PostgreSQL جداگانه آزموده شد و شمارش‌ها با دیتابیس نصب یکی بود:
  alembic `0005_upstream_bot_ops`، panels=1، servers=1، bundles=1، bundle_members=0، products=2، bundle_products=2،
  orders=0، vpn_accounts=0، users=1.
- پنل PasarGuard: ۴۸ گروه، همگی با `total_users` عددی (مجموع ۲۷۱)، بدون user template.

### Baseline تست‌ها (روی `a363864a`، دیتابیس و Redis موقت)
| مجموعه | نتیجه |
|---|---|
| API unit/service/http (`-m "not integration"`) | 3967 passed، 55 skipped |
| API integration (PostgreSQL) | 68 passed، 4 skipped |
| telegram-main / telegram-reseller | 153 / 7 passed |
| admin-web: lint، typecheck، format، test، build | سبز، 603 test |
| store-web: lint، typecheck، format، test، build | سبز، 215 test |
| api-client: typecheck، test | سبز |
| lint-imports، ruff، mypy، بررسی‌های `scripts/check_*` و `gen_* --check` | سبز |

هیچ خطای از پیش موجودی نیست؛ هر شکست بعدی ناشی از همین کار است.

محیط تست: کانتینرهای `melorin-test-pg` (127.0.0.1:55433) و `melorin-test-redis` (127.0.0.1:56379)،
virtualenv در `/opt/melorin-venv`، متغیرها در `/root/melorin-work/testenv.sh`. Node فقط داخل کانتینر `node:22-alpine`.

### Inventory
| لایه | محل‌های وابسته |
|---|---|
| مدل | `kernel/models/vpn.py` (`Server`، `VpnAccount.server_id`)، `bundles.py` (`BundleMember.panel_id`)، `orders.py` (`selected_panel_id`، `allocated_server_id`) |
| تخصیص | `catalog/allocation/{routing,offers,sale}.py`، `orders/service/create.py`، `orders/provisioning.py` |
| ظرفیت و سلامت | `panel_integrations/{capacity,targets,health}.py`، `worker/jobs_panels.py` |
| مدیریت | `admin/{panels,targets,bundles,templates,panel_monitoring,panel_operations,panel_live_events,panel_reconciliation,capacity,orders}.py` |
| سایر مصرف‌کنندگان Server | `panelops/{queries,recreate,panel_metrics}.py`، `vpn_accounts/{manual_assign,reconcile}.py` |
| کانال‌ها | `store-web` (App.tsx، PlansSection.tsx)، `telegram-main` (handlers/plans.py)، API نمایندگی |
| پنل مدیریت | `features/panels/*`، `features/catalog/bundles/*`، `features/panel-operations/*`، `vpn-accounts/AttachAccountForm.tsx` |
| اسکریپت‌ها | `scripts/e2e_smoke.py`، `scripts/lib/{move_kit,backup_move}.sh` |

### یافته‌های تأییدشده در کد
- بسته خودکار بدون عضو، از checkout عبور می‌کند و خطا بعد از برداشت وجه رخ می‌دهد (`resolve_order_group` عضویت را نمی‌بیند).
- ظرفیت رزرو نمی‌شود؛ `sold_count` فقط پس از ساخت اکانت بالا می‌رود، پس سقف فروش بسته هم با سفارش‌های هم‌زمان رد می‌شود.
- مقصد بدون Target همه گروه‌های پنل را می‌گیرد و ظرفیت آن از پنل خوانده نمی‌شود.
- خطای `PERMANENT` هنگام ساخت هم مثل transient چهار بار تلاش می‌شود.

## Phase 1 — مدل دامنه و طرح migration (2026-12-26)
- خروجی: [طرح مدل داده و migration](sales-destination-migration-plan.md) و تکمیل ADR-001.
- اثر بر داده: ندارد (فقط سند).
- تغییر نسبت به ADR اولیه: migration به چهار revision کوچک (0006 تا 0009) تقسیم شد تا هر گام جدا آزموده شود.
