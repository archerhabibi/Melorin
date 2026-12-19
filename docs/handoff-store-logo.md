# HANDOFF — لوگوی فروشگاه (Store Logo Branding)

> برنچ: `feat/store-logo-branding` (از `main`) · هدف: لوگو و favicon قابل‌تنظیم برای فروشگاه اصلی و هر نماینده.
> این فایل بعد از هر گام به‌روز می‌شود. **توکن/رمز در آن ننویسید.**

## شروع کار هر نفر / هوش مصنوعی بعدی

```bash
cd /opt/melorin-dev                      # کلون توسعه (نه /opt/melorin که چک‌اوت دیپلوی‌شده است)
. /root/.config/melorin/env.sh           # GIT_ASKPASS برای push (توکن در فایل root-only، نه در remote)
git fetch --all && git checkout feat/store-logo-branding && git pull --ff-only
cat docs/handoff-store-logo.md && git log --oneline -20
```

- `/opt/melorin` = استک زنده (Docker compose، پروژهٔ `melorin`). روی آن برنچ نسازید و فایل ردیابی‌شده را دست نزنید
  (`CONTRIBUTING.md` §2: ویرایش سروری جلوی `git pull --ff-only` را می‌گیرد).
- تست backend: `cd apps/api && /opt/melorin-dev/.venv/bin/pytest -q -m "not integration" tests/http/test_store_logo_http.py`
- گیت‌های CI که باید قبل از push سبز باشند: `ruff check`, `ruff format --check`, `lint-imports`, `mypy`,
  `python scripts/gen_api_client.py --check`, `python scripts/gen_docs.py --check`, `alembic check`، و برای وب:
  `npm run lint && npm run typecheck && npm run format:check && npm test && npm run build`.

## یافته‌های بررسی کد (قبل از طراحی)

| موضوع | وضعیت فعلی |
|---|---|
| مدل فروشگاه | `Store` در `kernel/models/stores.py`؛ ستون JSON `branding` (آزاد، بدون اعتبارسنجی، و `PATCH /reseller/branding` همه‌چیز را در آن می‌نویسد) |
| پردازش تصویر | `core/imaging.py` (Pillow): decode کامل، حذف EXIF/ICC، تبدیل sRGB، سقف پیکسل، خروجی WebP؛ فقط برای تصویر محصول |
| ذخیره‌سازی | `core/storage.py` (`LocalStorage`، نام تصادفی، ضدّ path-traversal) + جدول `file_objects` (`purpose`, `store_id`) |
| الگوی سرو عمومی با کش | `modules/catalog/images.py`: ETag + `Cache-Control: immutable` با `?v=<version>` |
| کنترل دسترسی | ادمین: `AdminUser` (`/api/v1/admin/...`)، نماینده: `OwnerCtx` (`/stores/{id}/reseller/...`، فقط مالک همان فروشگاه) |
| نمایش در سایت | `store-web/src/landing.tsx` `Logo()` = مربع گرد با `storeMonogram(name)`؛ `storeBrand.tsx` عنوان صفحه را می‌گذارد؛ **favicon وجود ندارد** (`index.html` بدون `<link rel=icon>`) |
| دامنه → فروشگاه | `GET /stores/by-domain/{host}` یا `/stores/main` → `StoreOut` (عمومی) |
| مسیر Caddy | `/api/*` → API؛ بقیه (از جمله `/favicon.ico`) → nginx فروشگاه |

## طراحی (تصمیم‌ها)

1. **جدول مستقل `store_logos`** (یک ردیف به ازای هر فروشگاه، `store_id` یکتا و FK با `ON DELETE CASCADE`)، نه کلید داخل JSON `branding`:
   ایزولیشن ساختاری است و `PATCH /reseller/branding` نمی‌تواند آن را بنویسد/پاک کند.
2. ستون **`stores.logo_version`** (nullable) برای نمایش ارزان در `StoreOut` بدون کوئری اضافه؛ هم‌زمان با ردیف لوگو در یک تراکنش تغییر می‌کند.
3. **فرمت‌ها**: PNG / JPG / WebP. **SVG رد می‌شود** (پیام روشن فارسی) چون sanitize امنِ SVG ریسک XSS دارد و نمایش خروجی رستری کافی است.
   محتوای واقعی با Pillow decode می‌شود (نه پسوند/Content-Type)؛ حداکثر ۵ مگابایت (`MELORIN_MAX_UPLOAD_BYTES`).
4. **خروجی‌ها**: PNG مربع شفاف با اندازهٔ `32 / 64 / 128 / 180 / 512` (favicon=32، apple-touch=180، کارت/ورود=512)؛ `fit` = `contain` (پیش‌فرض) یا `cover`.
   نام فایل روی دیسک تصادفی (`LocalStorage.put`)؛ فایل آپلودشده هرگز ذخیره نمی‌شود.
5. **API**
   - عمومی: `GET /api/v1/stores/{store_id}/logo/{size}?v=` (size ∈ 32/64/128/180/512) و `GET /api/v1/site/icon?size=` (بر اساس Host؛ بدون لوگو = SVG حرف اول)؛ `StoreOut.logo`.
   - ادمین (فروشگاه اصلی): `GET/PUT/DELETE /api/v1/admin/stores/main/logo` (زیر ناحیهٔ `resellers` در `admin_access`، هم‌راستا با `PATCH /admin/stores/main`).
   - نماینده (فروشگاه خودش): `GET/PUT/DELETE /api/v1/stores/{store_id}/reseller/logo`.
6. **فرانت**: `Logo()` لوگو را نشان می‌دهد و بدون لوگو همان حرف اول؛ favicon پویا (لوگو یا SVG حرف اول)؛ صفحهٔ ورود و کارت هیرو؛ پنل نماینده و پنل ادمین با پیش‌نمایش زنده و تم تیره/روشن.
7. **ربات**: لوگوی همان فروشگاه فقط جایی که منطقی است (پیام خوشامد)، با fallback امن.

## چک‌لیست پیشرفت

- [x] گام ۱ — بررسی کد، طراحی، این فایل
- [x] گام ۲ — مدل + migration `0004_store_logos` + `core/imaging.process_logo` (ruff/format/mypy/lint-imports سبز؛ `alembic upgrade/check/downgrade` روی Postgres واقعی تأیید شد)
- [x] گام ۳ — `modules/catalog/logos.py` + endpointهای ادمین/نماینده/عمومی + `tests/http/test_store_logo_http.py` (۲۳ تست، ایزولیشن دو نماینده + اصلی) — روی SQLite و PostgreSQL سبز
- [x] گام ۴ — OpenAPI + `packages/api-client` (`schema.d.ts` با Docker/node:22) + `docs/API.md`/`STATUS.md`؛ `gen_api_client --check` و `gen_docs --check` سبز
- [ ] گام ۵ — store-web: `Logo`، favicon پویا، ورود، کارت‌ها، تنظیمات نماینده (پیش‌نمایش زنده)
- [ ] گام ۶ — admin-web: بخش لوگوی فروشگاه اصلی
- [ ] گام ۷ — ربات تلگرام
- [ ] گام ۸ — تست روی سرور با Docker (اصلی + یک نماینده)
- [ ] گام ۹ — مستندات + PR

## مشکلات باز / نکات

- `fit` (contain/cover) فقط موقع آپلود اعمال می‌شود (اصل فایل ذخیره نمی‌شود)؛ تغییر fit یعنی آپلود دوباره. پیش‌نمایش زنده در فرانت باید همین را نشان دهد.
- حذف کامل یک فروشگاه: ردیف `store_logos` با CASCADE پاک می‌شود ولی فایل‌های `file_objects` (purpose=`store_logo`) را باید همان کد حذف فروشگاه پاک کند؛ هنوز مسیر حذف فروشگاه بررسی نشده.
- روی هاست `npm` نصب نیست؛ برای api-client/وب از `docker run node:22-alpine` (همان digest Dockerfile) استفاده کن.
- فراخوان‌های MCP طولانی (> ~۲ دقیقه) گاهی Bad Gateway می‌دهند: تست سنگین را با `nohup` در پس‌زمینه اجرا و با poll کوتاه بخوان (نمونه: `/root/logo-runs/run_pg.sh`).
- تست PG: متغیر `TEST_PG_URL` (نه `MELORIN_DATABASE_URL`) لاین PostgreSQL را روشن می‌کند؛ پایگاه موقت `mig-pg` روی `127.0.0.1:55432`.

