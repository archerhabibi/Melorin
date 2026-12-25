# دفتر پیشرفت: منوی ترمینال v2

## وضعیت (2026-12-25)
- برنچ `feat/terminal-menu-v2` از `ff62bd8d` (= `main` = `v0.4.0`) جدا شده است.
- گام 5 در چهار تکه: 5الف (انجام شد)، 5ب Services، 5ج Settings و Web panel، 5د Backups.
- 5الف: `scripts/lib/menu.sh` با منوی اصلی، سربرگ وضعیت، Logs، Update، Move server و Danger zone؛ `melorin.sh` حالا `ui.sh` را source می‌کند.
- رفع شد: Ctrl-C روی پرسش `[Y/n]` لغو نمی‌شد و Enter بعدی (یا Ctrl-D) آپدیت را شروع می‌کرد.
- 5ب: صفحهٔ Services در `menu.sh` (Stop با تایپ STOP، Repair به‌جای «1) Install» روی نصب موجود).
- 5ج: صفحه‌های Settings و Web panel در `menu.sh`؛ `banner` حذف شد. خاموش‌کردن IP allowlist تأیید می‌خواهد؛ Ctrl-C پرسش‌های نصب را لغو می‌کند.
- 5د: صفحه‌های Backups و Backup key در `menu.sh`. Move و Export فقط زیر «Move server». همهٔ پرسش‌های backup/restore/move از `bk_ask` می‌گذرند (Ctrl-C لغو می‌کند).
- CI از 5الف تا 5ج قرمز بود: shellcheck روی `melorin.sh` (SC2034)؛ رفع شد (`38841371`). پیش از push: `docker run koalaman/shellcheck:v0.10.0 -S warning melorin.sh get.sh scripts/lib/*.sh` (در کانتینر pytest، shellcheck نیست و آن تست skip می‌شود).

## گام‌ها
- [x] 1. ماتریس پوشش (`COVERAGE.md`)
- [x] 2. `scripts/test_menu.sh` + CI
- [x] 3. باگ هشدار آپدیت دروغین
- [x] 4. `scripts/lib/ui.sh`
- [x] 5. صفحه‌ها
- [ ] 6. CLI، help، get.sh، مستندات
- [ ] 7. گزارش نهایی و انتظار برای «برو»

## قدم بعدی
گام 6: CLI، help، get.sh، مستندات.
pytest را روی این سرور کامل و موازی اجرا نکن (سایت زنده است): کانتینر جدا با `-d --cpus 0.75`، و دستورهای MCP کوتاه (دستور طولانی رابط را می‌بندد).
برای گام 6: ارجاع‌های «menu N» بیرون از `melorin.sh` (کتابخانه‌ها، `get.sh`، مستندات، راهنمای پنل ادمین).
برای گام 6: `docker compose restart` فایل `.env` را دوباره نمی‌خواند، ولی `domain_cmd.sh` و `backup_move.sh` برای اعمال تغییر `melorin restart` را پیشنهاد می‌کنند (باگ از `v0.4.0`).
