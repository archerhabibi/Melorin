# پیشرفت بازطراحی مسیر فروش (Panel / Destination / Bundle)

شاخه: `refactor/sales-destination-architecture-r1` · مبنا: `a363864a` (`v0.5.0`) · تصمیم: [ADR-001](../architecture/decisions/ADR-001-sales-destinations.md)

| Phase | عنوان | وضعیت |
|---|---|---|
| 0 | Baseline و ایمنی | انجام شد |
| 1 | مدل دامنه و طرح migration | انجام شد |
| 2 | Schema و migration | انجام شد |
| 3 | کشف مقصد و مدیریت آن | انجام شد |
| 4 | ظرفیت و سلامت | در حال انجام |
| 5 | بسته و کاتالوگ | در حال انجام |
| 6 | قیمت‌گذاری، رزرو، پرداخت، ساخت | در حال انجام |
| 7 | پنل مدیریت | انجام شد |
| 8 | فروشگاه و ربات‌ها | — |
| 9 | یکپارچه‌سازی و آماده‌سازی انتشار | — |

## Phase 0 — Baseline و ایمنی (2026-12-26)

### Git و Push
- شاخه کاری روی `a363864a` ساخته شده است.
- روی خود سرور اعتبارنامه GitHub تنظیم نشده (`git push --dry-run` نام کاربری می‌خواهد). از Phase 2 به بعد commitها با `git bundle`
  به نشست عامل منتقل و از آنجا با همان SHA به GitHub ارسال می‌شوند.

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

## Phase 2 — گام ۱: تغییر نام Server به Destination (2026-12-26)

- **تغییر:** migration `0006_destinations` (فقط نام جدول، ستون، کلید و ایندکس؛ downgrade دقیق). مدل `Destination`،
  `vpn_accounts.destination_id`، `orders.destination_id`، مسیرهای `/admin/destinations` و
  `/admin/panels/{id}/destinations/from-targets`، رویدادهای audit (`destination.*`)، metric و alert ظرفیت، admin-web و api-client.
- **خطای اصلاح‌شده حین بازبینی:** فیلد `CapacityChange` تغییر نام یافته بود ولی `panel_notices.py` هنوز `c.server` می‌خواند؛
  اعلان تغییر ظرفیت crash می‌کرد.
- **اثر بر داده:** هیچ ردیفی تغییر نمی‌کند. snapshot تغییرناپذیر `vpn_accounts.placement` اکانت‌های قدیمی کلید `server` دارد و
  پنل مدیریت هر دو کلید را می‌خواند.
- **تست:** unit/service/http: 3967 passed، 55 skipped (برابر baseline). admin-web: lint، typecheck، format، 603 test، build سبز.
  api-client سبز. lint-imports، ruff، mypy، `check_*`، `gen_* --check` سبز. integration: seed تست‌های restore فقط جدول‌های
  لازم migrationهای قبلی را داشت و برای `0006` کامل شد؛ تست حفظ داده `test_destination_migrations.py` اضافه شد.
- **نصب آزمایشی:** imageها ساعت 06:51 UTC از همین working tree پیش از commit ساخته شده بودند (دیتابیس روی `0006`)، ولی
  admin-web قدیمی مانده و مسیر حذف‌شده `/admin/servers` را صدا می‌زد. پس از این commit دوباره build می‌شود.
- **رخداد:** اجرای pytest با ۴ worker روی این سرور (۳٫۷ گیگ RAM) باعث OOM و restart شدن worker شد. تست‌ها از این پس با
  `-n 2`، اولویت پایین و در پس‌زمینه اجرا می‌شوند.
- **بعدی:** `0007_destination_identity`.

## Phase 2 — گام ۲: هویت یکتای مقصد (2026-12-26)

- **تغییر:** migration `0007_destination_identity`: ستون‌های `target_type`، `remote_target_id`، `remote_name`، `remote_state`،
  `remote_usage`، `remote_usage_at` و قید یکتای `(panel_id, target_type, remote_target_id)`. تابع `identity_of`. ثبت دوباره همان
  گروه/تمپلیت/اینباند اکنون `409 DESTINATION_EXISTS` است (قبلاً فقط هشدار بود).
- **اثر بر داده:** فقط Target صریحِ تک‌شیء هویت می‌گیرد؛ Target ارثی، چندتایی یا تکراری `legacy` می‌شود. سفارش و اکانت دست نمی‌خورد.
- **تست:** unit/service/http سبز؛ تست حفظ داده 0007 (upgrade/downgrade/upgrade) سبز؛ seed تست‌های restore کامل شد.
- **ایراد از پیش موجود (خارج از دامنه):** تست‌های backup زیر بار گاهی با `age ... exit -13` (SIGPIPE در `backup/bundle.py`،
  کدی که این شاخه تغییر نداده) شکست می‌خورند؛ اجرای جداگانه همان فایل‌ها سبز است.

## Phase 2 — گام ۳: بسته، مقصد می‌فروشد (2026-12-26)

- **تغییر:** migration `0008_bundle_destinations` (`bundle_members` → `bundle_destinations`، `orders.selected_panel_id` → `selected_destination_id`)،
  ماژول `catalog/allocation/eligibility.py` (یک قاعده واحد برای فهرست، قیمت‌گذاری، سفارش و worker)، مسیر
  `PATCH /admin/bundles/{id}/destinations/{destination_id}`، فرم بسته (انتخاب مقصد)، حذف عضویت بسته از فرم پنل،
  فروشگاه وب و ربات اصلی (`destination_id`؛ با یک گزینه چیزی پرسیده نمی‌شود)، راهنمای داخل برنامه.
  بخشی از Phase 5، 7 و 8 هم با همین گام جلو رفت (قرارداد API شکسته شده و باید هم‌زمان تغییر می‌کرد).
- **رفتار تازه:** بسته بدون مقصدِ آماده عرضه نمی‌شود و سفارش پیش از برداشت وجه رد می‌شود؛ مقصد `legacy` یا حذف‌شده از پنل
  فروخته نمی‌شود؛ مقصد دارای سفارش حذف نمی‌شود.
- **خطای اصلاح‌شده:** مسیر reconcile (ساخت موفق پس از timeout) فروش را در سقف بسته نمی‌شمرد.
- **اثر بر داده:** هر عضویت پنل به مقصدهای همان پنل باز می‌شود؛ شمارنده فقط روی ردیف اول می‌ماند و هیچ سقفی زیاد نمی‌شود.
- **تست:** unit/service/contracts/http/adapters: 3991 passed، 7 skipped. integration: 70 passed، 4 skipped و یک انتظار کهنه
  (تعداد جدول‌های seed در drill) که اصلاح و دوباره اجرا شد. lint-imports، ruff، mypy، `check_*`، `gen_* --check` سبز.
- **هنوز باقی است:** رزرو ظرفیت (`0009`)؛ تا آن گام دو سفارش هم‌زمان می‌توانند آخرین جای خالی را بگیرند.

## Phase 2 — گام ۴: رزرو جای مقصد (2026-12-26)

- **تغییر:** migration `0009_destination_reservations` (برای هر سفارش حداکثر یک ردیف؛ سفارش‌های منتظر ساخت هنگام upgrade
  رزرو می‌گیرند). `catalog/allocation/reservation.py`: `hold_place` داخل همان تراکنش پرداخت (و اکانت تست) زیر قفل بسته و
  مقصد؛ worker همان مقصد را می‌گیرد؛ `fulfil_place` رزرو را به اکانت تبدیل می‌کند و `release_place` هنگام لغو/برگشت وجه آزاد می‌کند.
- **رفتار تازه:** بدون جای خالی پولی برداشت نمی‌شود. مقصد رزروشدهٔ ناآماده دوباره تلاش و در پایان refund می‌شود؛ جابه‌جایی
  بی‌صدا نیست. رزرو انقضا ندارد چون برداشت از کیف پول هم‌زمان و در همان تراکنش است.
- **خطای اصلاح‌شده حین بازبینی:** اگر تکمیل سفارش یک بسته بین دو شمارش خریدارِ بستهٔ دیگر (مقصد مشترک) می‌نشست، آن جا در هیچ
  شمارشی نبود و دوباره فروخته می‌شد. `fulfil_place` اکنون ردیف مقصد را قفل می‌کند؛ تست PostgreSQL آن پیش از اصلاح شکست می‌خورد.
- **اثر بر داده:** فقط یک جدول تازه؛ downgrade همان جدول را حذف می‌کند.
- **تست:** unit/service/contracts/http/adapters: 4064 passed، 65 skipped. PostgreSQL (integration + concurrency): 124 passed، 1 skipped.
  lint-imports، ruff، mypy، `check_*`، `gen_* --check` سبز.


## Phase 4 — گام ۱: مصرف مقصد، نامعلوم یعنی غیرقابل فروش (2026-12-26)

- **تغییر:** شمارش خود پنل از این پس در `destinations.remote_usage` و `remote_usage_at` ثبت می‌شود (health job و ثبت مقصد).
  نبودن یا کهنه بودن آن (بیش از ۱۰ دقیقه) فروش تازه را متوقف می‌کند و پنل مدیریت آن را «نامعلوم» نشان می‌دهد. مقصد غیرگروهی
  همیشه با شمارش Melorin سنجیده می‌شود. `sale_blocker` در خروجی مقصد، دلیل عدم فروش را با همان قاعدهٔ checkout می‌دهد.
- **هماهنگی با پنل:** تغییر نام گروه همان مقصد را نگه می‌دارد؛ حذف آن روی پنل `remote_state=missing` می‌شود و اعلان، اکانت‌ها و
  سفارش‌های متصل را می‌شمارد. خوانده نشدن فهرست چیزی را تغییر نمی‌دهد.
- **خطای اصلاح‌شده حین بازبینی:** فروشی که پس از آخرین خواندن پنل تکمیل می‌شد در `max(محلی، پنل)` دیده نمی‌شد و جای آن تا
  خواندن بعدی دوباره فروخته می‌شد. اکنون طبق ADR-001 به شمارش پنل افزوده می‌شود (`unseen_counts`).
- **فایل‌ها:** `panel_integrations/capacity.py`، `catalog/allocation/eligibility.py`، `admin/{panels,capacity,targets,schemas}.py`،
  `panelops/panel_metrics.py`، `PanelCapacityTab.tsx`، api-client.
- **اثر بر داده:** ندارد (migration تازه‌ای نیست).
- **تست:** unit/service/contracts/http/adapters: ابتدا ۴۰۶۳ passed و ۱۰ failed (دادهٔ تست بدون آمار پنل؛ اصلاح fixtureها بدون حذف
  assertion) و سپس اجرای دوبارهٔ همان فایل‌ها سبز. PostgreSQL: 124 passed، 1 skipped. lint-imports، ruff، mypy، `check_*`،
  `gen_* --check` سبز. admin-web: lint، typecheck، format، 603 test، build و api-client سبز.
- **Push:** ناموفق (حساب GitHub به نشست عامل وصل نیست). `c31eaf7f` و این commit هنوز روی GitHub نیستند.

## Phase 3 — مقصد فقط یک شیء پنل را نام می‌برد (2026-12-26)

- **Backend (`ad485719`):** مقصد تازه یا تغییر Target باید دقیقاً یک group، template یا inbound داشته باشد (`TARGET_REQUIRED`،
  `TARGET_NOT_SINGLE`). Target مقصدی که اکانت یا رزرو دارد به شیء دیگر منتقل نمی‌شود. مقصدهای قدیمی ارث‌بر با `legacy_of`
  گزارش می‌شوند و مانع ثبت گروه نیستند.
- **پنل مدیریت:** انتخاب مقصد تک‌گزینه‌ای شد، «ارث‌بری از پنل» و ساخت خودکار مقصد بدون Target (برای پنل دارای گروه/اینباند)
  حذف شد و پس از ثبت پنل، پنجرهٔ ساخت مقصد از روی انتخاب‌ها باز می‌شود.
- **تست:** admin-web: format، lint، typecheck، 603 test و build سبز. API: اجرای مقصدهای مدیریت در commit قبلی.
- **Push:** از این پس با deploy key سرور، مستقیم از `/opt/melorin`.

## Phase 6 — خطای دائمی پنل دوباره تلاش نمی‌شود (2026-12-26)

- **تغییر:** `orders/provisioning.py`؛ وقتی پنل خود درخواست را رد می‌کند (`PERMANENT`) سفارش بلافاصله برگشت وجه می‌گیرد.
  تمدید پولی ربات واسط و خرید از پنل `upstream_bot` مسیر قبلی را دارند، چون ممکن است پول پیش‌تر خرج شده باشد.
- **اثر بر داده:** ندارد.
- **تست:** تست تازه در `test_provisioning_db.py`؛ provisioning، تمدید، worker، golden purchase و adapterها: 192 passed.

## Phase 7 — پنل‌ها و مقصدهای فروش (2026-12-26)

- **تغییر:** عنوان منو و صفحه «پنل‌ها و مقصدهای فروش»؛ دو نمای «پنل‌های متصل» و «مقصدهای فروش» (`DestinationsView.tsx`) با
  شیء پنل، مصرف مشترک، بسته‌ها و دلیل عدم فروش (`sale_blocker`، همان قاعدهٔ checkout). «سرور» به معنای مقصد از متن پنل،
  راهنما و قواعد کسب‌وکار حذف شد (سرور فیزیکی همان «سرور» مانده است).
- **خطای اصلاح‌شده:** تست قرارداد هنوز `ServerImport` حذف‌شده در `ef40fdb6` را انتظار داشت؛ دو فایل هم با `ruff format` ناسازگار بودند.
- **اثر بر داده:** ندارد.
- **تست:** admin-web: typecheck، lint، format، 607 test و build سبز. API contracts: 586 passed، 5 skipped. بررسی‌های static سبز.

## Phase 4/5 — ظرفیت آزاد و فعال‌سازی بسته (2026-12-26)

- **خطای اصلاح‌شده (`18821a5c`):** پنل مدیریت «ظرفیت آزاد» را فقط از اکانت‌های Melorin می‌ساخت و کاربران پنل، رزروها و
  مقدار نامعلوم را نادیده می‌گرفت. اکنون همهٔ صفحه‌ها از `capacity_info` سرور (همان قاعدهٔ checkout) استفاده می‌کنند.
  admin-web: typecheck، lint، format، 610 test و build سبز.
- **تغییر:** روشن‌کردن بستهٔ خاموش بدون محصول فهرست‌شده یا مقصد معتبر، `409 BUNDLE_NOT_READY` است. مقصد ناسالم یا پر مانع
  نیست (فقط تا رفع مشکل عرضه نمی‌شود). تست: allocation و قراردادهای بسته، 58 passed.

## Phase 6 — تمدید بدون مقصد پیش از پرداخت رد می‌شود (2026-12-26)

- **خطای اصلاح‌شده:** اکانتی که مقصد یا پنل ندارد، تمدیدش پولی برداشت می‌کرد و بعد در worker برای بررسی دستی کنار گذاشته
  می‌شد. اکنون `renewal.eligibility` آن را پیش از برداشت با `ACCOUNT_NOT_RENEWABLE` رد می‌کند (پس از بررسی مهلت تمدید).
- **اثر بر داده:** ندارد.
- **تست:** کل unit/service/contracts/http/adapters: 4081 passed، 65 skipped و ۳ شکست از همین تغییر (ترتیب قاعده و دادهٔ
  تست بدون مقصد)؛ پس از اصلاح، فایل‌های تمدید و جداسازی فروشگاه 40 passed. بررسی‌های static سبز.

## Phase 6 — اختصاص دستی بدون مقصد رد می‌شود (2026-12-26)

- **خطای اصلاح‌شده:** `manual_assign` وقتی پنل چند مقصد فعال (یا هیچ) داشت و مدیر مقصدی نداده بود، اکانت بی‌مقصد می‌ساخت که
  قابل تمدید نبود. اکنون `422 DESTINATION_REQUIRED` است و چیزی ساخته نمی‌شود.
- **اثر بر داده:** ندارد.
- **تست:** manual_assign، mediator و pasarguard admin: 45 passed. ruff، mypy، lint-imports، `check_*`، `gen_* --check` سبز.

## Phase 8/9 — آزمون کانال‌ها و تمرین migration (2026-12-26)

- **تغییر:** تست انتخاب مقصد برای ربات نمایندگی (هستهٔ خرید مشترک)؛ قالب‌بندی `PanelSection.tsx` (CI را رد می‌کرد).
- **تمرین migration:** کلون backup دیتابیس نصب (۸۵ جدول، شمارش برابر با اصلی) در PostgreSQL تستی: ارتقا `0006 → 0009`، برگشت
  تا `0005` و ارتقای دوباره بدون خطا؛ هیچ ردیفی کم نشد. تنها مقصد موجود `legacy` (Target خالی) است و فروخته نمی‌شود.
- **تست:** PostgreSQL (integration + concurrency): 129 passed، 3 skipped. admin-web: lint، typecheck، 610 test و build؛
  store-web: lint، typecheck، format، test و build؛ api-client سبز. telegram bundles: 12 passed.

## Phase 5 — پیش‌نمایش مسیر خرید در فرم بسته (2026-12-26)

- **تغییر:** `SalesPath.tsx` در فرم بسته، مراحل خرید مشتری را از روی همان فرم نشان می‌دهد؛ عضویت خاموش، سقف فروش مقصد در
  بسته و سقف خود بسته مانند checkout حساب می‌شوند. راهنمای «نام دلخواه» اصلاح شد: طبق کد هسته اختیاری است، نه اجباری.
- **تست پذیرش:** پرداخت ناموفق هیچ جایی را رزرو نگه نمی‌دارد (سناریوی ۱۲).
- **اثر بر داده:** ندارد.
- **تست:** admin-web: typecheck، lint، prettier، 618 test و build سبز؛ تست رزرو: 8 passed.

## Phase 9 — رفع شکست `postgres-lane` و ثبت گزارش (2026-12-27)

- **خطا:** دادهٔ تست پیوند مقصد را پیش از خود مقصد درج می‌کرد و برای سفارشی که وجود نداشت جا رزرو می‌کرد؛ SQLite کلید خارجی
  را در این تست‌ها بررسی نمی‌کند. کد محصول تغییر نکرد (`d8a747c9`).
- **تست:** ۳۱ فایل مرتبط روی PostgreSQL: 536 passed و 8 failed (همه در `test_target_selection_db.py`)؛ آن فایل پس از اصلاح
  10 passed. دو فایل رزرو دیگر 15 passed؛ فایل‌های تغییرکرده روی SQLite 127 passed. نتیجهٔ CI هنوز تأیید نشده است.
- **گزارش نهایی:** [sales-destination-redesign-report.md](sales-destination-redesign-report.md).

## پاک‌سازی نام‌های باقی‌مانده‌ی Server و آزمون پنل واقعی (2026-12-27)

- **تغییر:** نام‌های باقی‌مانده‌ی Server در API (`DestinationsFromTargets`، `DESTINATION_NOT_ON_PANEL`) و پنل ادمین (`DestinationForm.tsx` و نمادها) به Destination تغییر کرد؛ کلاینت API و مستندات بازتولید شد.
- **اثر بر داده:** ندارد.
- **آزمون پنل واقعی PasarGuard** (روی کلون دیتابیس، کد محصول `f6513eaa`): خرید و تمدید `completed`، رزرو `consumed`، اکانت فقط در گروه همان مقصد؛ اکانت آزمایشی پس از آزمون از پنل حذف شد.
- **تست:** `pytest -m "not integration"`: 4014 passed، 65 skipped، 1 شکست محیطی (`git` در container تست نبود)؛ admin-web: lint، typecheck، format، test و build سبز؛ api-client سبز.

## Phase 9 — بازبینی مستقل: سفارش تمدید با اتصال دستی بسته نمی‌شود (2026-12-27)

- **خطا (از v0.5.0، در بازطراحی مانده بود):** `POST /admin/orders/{id}/attach-account` سفارش تمدید را هم می‌پذیرفت؛ اکانت دومی برای
  همان مشتری ثبت می‌شد و سفارش می‌توانست به مقصد دیگری برود. اکنون `409 ATTACH_NOT_FOR_RENEWAL` است، فهرست سفارش‌ها `kind`
  دارد و پنل فرم اتصال دستی را برای تمدید نشان نمی‌دهد.
- **اثر بر داده:** ندارد (این نصب سفارشی ندارد).
- **تست:** ابتدا تست تازه با پاسخ 200 شکست خورد؛ پس از اصلاح `test_admin_ops_http` و `test_destination_reservation_db`: 49 passed؛
  admin-web: typecheck، lint، format و 618 test سبز؛ ruff سبز.
- **بررسی پنل واقعی (فقط خواندن):** هر ۴۸ گروه PasarGuard مقدار `total_users` دارند؛ مقصد گروهی با منبع ظرفیت `panel` قابل سنجش است.

## Phase 9 — بازبینی: تمپلیت پنل اکانت را از مقصدش جابه‌جا می‌کرد (2026-12-27)

- **خطا (از v0.5.0، در بازطراحی مانده بود):** تمدید پیش‌خرید و «تغییر پلن» مدیر، User Template پاسارگارد را روی اکانت
  اعمال می‌کردند و پنل گروه‌های اکانت را با گروه‌های تمپلیت جایگزین می‌کرد؛ اکانت از مقصد رزروشده‌اش خارج می‌شد.
- **اصلاح:** فقط حجم و مدت (و در تغییر پلن، سقف دستگاه) فرستاده می‌شود؛ مشخصات پیش‌خرید هنگام ثبت سفارش در آن ذخیره
  می‌شود. وصل‌بودن پکیج به تمپلیت فقط مجوز مدیر برای این دو عمل است. تغییر پلن مانند تمدید مصرف را صفر می‌کند.
- **اثر بر داده:** ندارد (این نصب سفارش و اکانتی ندارد).
- **تست:** کل `pytest -m "not integration"`: 4024 passed، 58 skipped؛ mypy، lint-imports، ruff و `check_*`/`gen_*` سبز؛ admin-web:
  typecheck، lint، prettier و 618 test سبز.
- **آزمون پنل واقعی** (سطح آداپتر، بدون نوشتن در دیتابیس): اکانت موقت در یک گروه ساخته شد؛ پس از صف‌کردن، شروع پکیج بعدی
  و تغییر پلن در همان گروه ماند و حجم/مدت تازه اعمال شد؛ اکانت از پنل حذف شد.
- **commit:** `b2a3b3d9`، Push **موفق**. api، worker، backup و admin_web دوباره build شدند و سالم‌اند (schema `0009`).

## Phase 9 — بازبینی: اکانت تمام‌شده‌ی ملورین «خارج از Melorin» شمرده می‌شد (2026-12-27)

- **خطا:** `outside_melorin` برابر `panel_users` منهای اکانت‌های فعال بود؛ اکانت منقضی، تمام‌حجم یا معلقی که خود ملورین
  فروخته، «خارج از Melorin» نشان داده می‌شد. اکنون همه‌ی اکانت‌هایی که هنوز روی پنل‌اند (`on_panel_counts`) کم می‌شوند.
- **اثر بر ظرفیت و داده:** ندارد؛ `used` و قاعده‌ی فروش تغییر نکرده‌اند.
- **تصمیم باز (مالک):** با منبع ظرفیت `panel`، `total_users` گروه منقضی‌ها و تمام‌حجم‌ها را هم می‌شمارد، ولی منبع `melorin`
  فقط اکانت‌های فعال را. روی پنل واقعی (فقط خواندن، 2026-12-27): ۲۴۵ کاربر؛ ۸۹ active، ۶ on_hold، ۱۲۷ expired، ۲۳ limited.
  در ۴۸ گروه مجموع `total_users` برابر ۲۷۱ و مجموع active+on_hold برابر ۲۳۶ است (هر گروه ۵ تا ۶ در برابر ۳ تا ۶)؛ ۳ کاربر
  عضو هر ۴۸ گروه‌اند. تا تصمیم مالک رفتار محافظه‌کارانه‌ی فعلی می‌ماند.
- **تست:** کل `pytest -m "not integration"`: 4025 passed، 58 skipped؛ mypy، lint-imports، ruff و `check_*`/`gen_*` سبز.

## Phase 9 — انتخاب مقصد و توزیع: بازبینی، استقرار و تست واقعی (2026-12-27)

- روش «کمترین اکانت فعال» (`least_active`، migration ‏`0010`، ستون `destinations.remote_active`): `d5593383`. انتخاب مقصد و روش توزیع در فرم بسته: `b219f39e`.
- اصلاحات بازبینی:
  - بسته‌ای که به نمایندگان بسته است در checkout رد می‌شود (`c78b08cf`)؛ دکمهٔ بازگشت ربات (`cd4894d7`).
  - پاسخ کند پنل شمارش همهٔ گروه‌ها را از بین نمی‌برد (`dddfe978`) و سقف زمان دارد (`45d87400`)؛ سلامت هر پنل جدا commit می‌شود (`2b0d0db7`).
  - اگر Core مقصد را رد کند، وب و ربات انتخاب دوباره می‌دهند (`01562513`، `9e02b713`)؛ دو گزینهٔ هم‌نام نمایش داده نمی‌شود (`f924a29f`).
  - صفحه‌بندی مقصدها در ربات (`6da9d478`)؛ هشدار مقایسهٔ ناهمگون در `least_active` (`17430ef1`).
- استقرار: imageها از `17430ef1`، پیش از آن backup (`pre-deploy-20261227T095740Z.dump`)، schema ‏`0010`، بدون ERROR در لاگ چند دقیقهٔ اول.
- تست واقعی پس از استقرار (کلون تازهٔ دیتابیس نصب + پنل واقعی PasarGuard): **53 مورد، 0 خطا**؛ 42 اکانت موقت از پنل حذف شد.
  پوشش: `least_active` (پشت‌سرهم، پس از job سلامت، ۶ خرید هم‌زمان، شمارش نامعلوم)، `fill_first`، `least_fill`، `round_robin`،
  دستی و خودکار، آخرین جا بین دو بسته، تمدید، refund، مقصد غیرفعال/پر/مسدود/کهنه، ربات اصلی و ربات نمایندگی.
- حد این تست: ربات‌ها با کلاینت ساختگی تلگرام اجرا شدند (Core و پنل واقعی). رابط مرورگر وب‌سایت روی پنل واقعی آزموده نشده (vitest و web-e2e در CI).
- migration: رفت‌وبرگشت `0005 → 0010 → 0005 → 0010` روی کپی backup پیش از بازطراحی موفق بود.
- CI روی `17430ef1` سبز.

## Phase 9 — بازبینی پیکربندی زنده پس از ساخت مقصدها (2026-12-27، فقط خواندنی)

- دیتابیس نصب (`0010`): ۴۸ مقصد گروهی، ظرفیت هرکدام ۱۰ (منبع `panel`)، همه فعال و سالم؛ هر ۴۸ عضو بستهٔ `STAR` (خودکار، `least_active`).
- تابع‌های مشترک فروش (`sellable_bundles`، `plan_sale`، `select_allocation`) داخل تراکنش read-only روی همین داده اجرا شد:
  فروشگاه اصلی `STAR` را با دو پکیج عرضه می‌کند و هر ۴۸ مقصد واجد فروش‌اند. فروشگاه نمایندگی روی این نصب ثبت نشده و آزموده نشد.
- خرید واقعی روی دیتابیس زنده انجام نشد (سفارش و اکانت همچنان صفر).
- اثر تصمیم باز «منقضی/تمام‌حجم»: مجموع جای آزاد اکنون ۲۰۹ است؛ اگر این اکانت‌ها شمرده نشوند ۲۴۵ می‌شود.
- پیش از فروش واقعی: قیمت دو پکیج ۳۰ و ۱۰ تومان (مقدار آزمایشی) است؛ آخرین backup زمان‌بندی‌شده موفق ولی `local only` است.
- کد تغییر نکرد؛ CI روی `6279ed60` سبز و PR #270 باز و بدون تعارض است.

## Phase 9 — بازبینی: پکیج «پنهان» در بسته هنوز فروخته می‌شد (2026-12-27)

- **خطا (از v0.5.0):** خاموش‌کردن نمایش پکیج در بسته (`bundle_products.is_listed=false`) آن را فقط از فهرست‌ها برمی‌داشت؛ دکمهٔ
  قدیمی ربات، صفحهٔ باز وب‌سایت یا درخواست مستقیم API آن را می‌خرید. اکنون checkout با `422 PRODUCT_NOT_IN_BUNDLE` رد می‌کند،
  چه بسته نام برده شود و چه از بستهٔ پیش‌فرض پکیج برسد. تمدید اکانت موجود تغییر نکرده است.
- **اثر بر داده:** ندارد.
- **تست:** تست تازه ابتدا شکست خورد (`DID NOT RAISE`) و پس از اصلاح سبز شد؛ `pytest -m "not integration"`: 4050 passed، 62 skipped؛
  ربات‌ها 173؛ admin-web 623؛ ruff، mypy، lint-imports و `check_*`/`gen_*` سبز.

## Phase 9 — بازبینی: اتصال دستی اکانت زمان تکمیل و سابقه نداشت (2026-12-27)

- **خطا (از v0.5.0):** `POST /admin/orders/{id}/attach-account` سفارش را `completed` می‌کرد ولی `completed_at` و ردیف سابقهٔ
  وضعیت ثبت نمی‌شد؛ گزارش‌هایی که فروش را با زمان تکمیل می‌شمارند آن را نمی‌دیدند. اکنون هر دو ثبت می‌شوند.
- **تغییر داده نشد (تصمیم مالک):** این مسیر هنوز `order.completed` و `order.delivery` منتشر نمی‌کند؛ پس پورسانت/امتیاز،
  webhook و پیام تحویل به مشتری ندارد.
- **اثر بر داده:** ندارد (این نصب سفارشی ندارد).
- **تست:** تست تازه ابتدا شکست خورد (`completed_at` خالی)؛ پس از اصلاح `test_admin_ops_http` و `test_destination_reservation_db`:
  51 passed؛ ruff و mypy سبز.
