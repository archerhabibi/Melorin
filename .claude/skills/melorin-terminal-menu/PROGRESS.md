# دفتر پیشرفت: منوی ترمینال v2

## وضعیت (2026-12-25)
- برنچ `feat/terminal-menu-v2` از `ff62bd8d` (= `main` = `v0.4.0`) جدا شده است.
- گام 5 در چهار تکه: 5الف (انجام شد)، 5ب Services، 5ج Settings و Web panel، 5د Backups.
- 5الف: `scripts/lib/menu.sh` با منوی اصلی، سربرگ وضعیت، Logs، Update، Move server و Danger zone؛ `melorin.sh` حالا `ui.sh` را source می‌کند.
- رفع شد: Ctrl-C روی پرسش `[Y/n]` لغو نمی‌شد و Enter بعدی (یا Ctrl-D) آپدیت را شروع می‌کرد.
- 5ب: صفحهٔ Services در `menu.sh` (Stop با تایپ STOP، Repair به‌جای «1) Install» روی نصب موجود).
- Settings، Web panel و Backups هنوز شکل قدیم را دارند (و `banner` تا حذف آن‌ها می‌ماند).

## گام‌ها
- [x] 1. ماتریس پوشش (`COVERAGE.md`)
- [x] 2. `scripts/test_menu.sh` + CI
- [x] 3. باگ هشدار آپدیت دروغین
- [x] 4. `scripts/lib/ui.sh`
- [ ] 5. صفحه‌ها (5الف و 5ب انجام شدند)
- [ ] 6. CLI، help، get.sh، مستندات
- [ ] 7. گزارش نهایی و انتظار برای «برو»

## قدم بعدی
5ج: صفحه‌های Settings و Web panel در `menu.sh`، سپس 5د: Backups و حذف `banner`.
برای گام 6: ارجاع‌های «menu N» بیرون از `melorin.sh` (کتابخانه‌ها، `get.sh`، مستندات، راهنمای پنل ادمین).
برای گام 6: `docker compose restart` فایل `.env` را دوباره نمی‌خواند، ولی `domain_cmd.sh` و `backup_move.sh` برای اعمال تغییر `melorin restart` را پیشنهاد می‌کنند (باگ از `v0.4.0`).
