# دفتر پیشرفت: منوی ترمینال v2

## وضعیت (2026-12-26)
- **کار تمام شده و منتشر شده است: `v0.5.0`** (بخش «انتشار» در پایین). بخش‌های قدیمی‌تر تاریخچه‌اند.
- آخرین: آزمون واقعی روی runner سبز و نصب زنده روی `1d77492f` (پایین صفحه).
- برنچ `feat/terminal-menu-v2` از `ff62bd8d` (= `main` = `v0.4.0`) جدا شده است.
- گام 5 در چهار تکه: 5الف (انجام شد)، 5ب Services، 5ج Settings و Web panel، 5د Backups.
- 5الف: `scripts/lib/menu.sh` با منوی اصلی، سربرگ وضعیت، Logs، Update، Move server و Danger zone؛ `melorin.sh` حالا `ui.sh` را source می‌کند.
- رفع شد: Ctrl-C روی پرسش `[Y/n]` لغو نمی‌شد و Enter بعدی (یا Ctrl-D) آپدیت را شروع می‌کرد.
- 5ب: صفحهٔ Services در `menu.sh` (Stop با تایپ STOP، Repair به‌جای «1) Install» روی نصب موجود).
- 5ج: صفحه‌های Settings و Web panel در `menu.sh`؛ `banner` حذف شد. خاموش‌کردن IP allowlist تأیید می‌خواهد؛ Ctrl-C پرسش‌های نصب را لغو می‌کند.
- 5د: صفحه‌های Backups و Backup key در `menu.sh`. Move و Export فقط زیر «Move server». همهٔ پرسش‌های backup/restore/move از `bk_ask` می‌گذرند (Ctrl-C لغو می‌کند).
- CI از 5الف تا 5ج قرمز بود: shellcheck روی `melorin.sh` (SC2034)؛ رفع شد (`38841371`). پیش از push: `docker run koalaman/shellcheck:v0.10.0 -S warning melorin.sh get.sh scripts/lib/*.sh` (در کانتینر pytest، shellcheck نیست و آن تست skip می‌شود).
- `b3a171ef`: گزارش‌ها (فهرست بکاپ، Containers، هشدارهای کلید) در ترمینال باریک خوانا شدند.
- گام 6 (`bd41c55d`، `b7c77511`): دستور `melorin apply`، restart تک‌سرویس، help تازه، جدول منو در مستندات؛ CI روی `b7c77511` سبز.

## گام‌ها
- [x] 1. ماتریس پوشش (`COVERAGE.md`)
- [x] 2. `scripts/test_menu.sh` + CI
- [x] 3. باگ هشدار آپدیت دروغین
- [x] 4. `scripts/lib/ui.sh`
- [x] 5. صفحه‌ها
- [x] 6. CLI، help، get.sh، مستندات
- [x] 7. گزارش نهایی؛ اکنون در انتظار «برو»

## گام 7 (انجام شد)
- `7b3862da`: لغو پرسش‌های Move و Backup key دیگر `OK Finished` / `FAILED` نشان نمی‌دهد؛ تست کنش‌هایی که فقط رد شده بودند یا اجرا نشده بودند.
- `d774dfc7`: صفحهٔ Containers روی سرور واقعی ناخوانا بود (digest ایمیج‌ها)؛ حالا جدول سه‌ستونه.
- آزمون زندهٔ فقط‌خواندنی از یک کپی موقت با guard روی docker: `version`، `status`، `doctor`، منوی اصلی (80 و 50 ستون)، Containers و Health check. کپی پاک شد.
- **در کپی آزمایشی هرگز `secrets` نصب زنده را symlink یا mount نکن:** گزینهٔ حذف کلید از راه link کلید واقعی را پاک می‌کند.
- محدودیت شناخته‌شده: پس از تغییر اندازهٔ پنجره، سربرگ تا رسم دوبارهٔ صفحه اندازهٔ قبلی را دارد.

## پس از گام 7
- `984835a0`: پس از نصب ناموفق، پیام به گزینه‌ای اشاره می‌کند که واقعاً در منو هست.
- `977b8732`: روی نصبی که جلوتر از release است، پرسش Update می‌گوید شاخه دنبال می‌شود.
- 2026-12-26: پیام شکست Update (که همین برنچ آورده بود) همیشه می‌گفت پشتیبان پیش از آپدیت در Backups هست، حتی وقتی build شکسته و پشتیبانی گرفته نشده بود. رفع شد (`UPDATE_BACKUP_TAKEN`)، با تست. روی سرور: `test_menu.sh` (63/63) و shellcheck. در sandbox جدا: چهار تست shell دیگر و سه فایل pytest مرتبط.

## Update ناتمام (رفع شد، 2026-12-26)
- پیش‌تر: اگر Update پس از checkout شکست می‌خورد، سربرگ `up to date` نشان می‌داد ولی کانتینرها نسخهٔ قبلی بودند.
- حالا `var/update-unfinished` تا پایان موفق update / repair / deploy می‌ماند؛ سربرگ، `version` و `doctor` می‌گویند و Update اجرای دوباره را پیشنهاد می‌دهد. پیام rollback در تلاش دوم هم commit اولیه را نام می‌برد.
- برگرداندن خودکار checkout عمداً انجام نشد: build نیمه‌کاره بعضی ایمیج‌ها را عوض کرده و برگرداندن کد وضعیت را یک‌دست نمی‌کند.
- آزموده با stub: `test_menu.sh` (64/64)، چهار تست shell دیگر در کانتینر، shellcheck. خط پاک‌کردن یادداشت در `install_server.sh` و `deploy.sh` تست جدا ندارد.

## آزمون واقعی روی runner دورریختنی (2026-12-26)
- workflow تازه `e2e-server.yml`: job `menu` (`scripts/e2e_menu.py`: نصب، کنش‌های اصلی، update، uninstall) و job `backup-restore-move` (`E2E_FULL=1`).
- روی `1d77492f` هر دو job و CI سبز (run 51890841690). شکست اول در `secrets_init` از مالکیت فایل‌ها در کپی آزمون بود، نه از نصب.
- ردیف‌های `COVERAGE.md` به‌روز شدند.

## نصب زنده (2026-12-26، با «برو»ی صاحب پروژه)
- `git checkout --detach 1d77492f` (فقط اسکریپت‌های host؛ بدون build و restart)؛ در `var/ops-log.md` ثبت شد.
- `version` درست؛ منوی اصلی، Containers و فهرست بکاپ‌ها در 50 ستون درست؛ کانتینرها healthy.
- PR #269 (این برنچ به `main`) هنگام آخرین بررسی باز بود و merge نشده.

## انتشار (2026-12-26، با درخواست صاحب پروژه)
- `303c9dda` نسخه را `0.5.0` کرد؛ PR #269 با merge commit `a363864a` وارد `main` شد.
- CI، `Real server drill` و `Deploy` روی `a363864a` سبز؛ tag `v0.5.0` روی همان commit و release منتشر شد (`get.sh`، `melorin.sh`، `SHA256SUMS`؛ checksum درست).
- نصب زنده روی `v0.5.0` است؛ `version` و سربرگ منو درست.

## قدم بعدی
کار تازه‌ای برای این برنچ نمانده است. برای تغییر بعدی از `main` شروع کن؛ merge / tag / release و نصب زنده همچنان «برو»ی تازه می‌خواهند.
هنوز `real` آزموده نشده: نصب از راه `get.sh`، دامنه و TLS و توکن ربات واقعی روی نصب تازه، update از یک release به release بعدی، و ردیف‌های باقی‌ماندهٔ `COVERAGE.md`.
pytest را روی این سرور کامل و موازی اجرا نکن (سایت زنده است)، و دستورهای MCP را کوتاه نگه دار.
