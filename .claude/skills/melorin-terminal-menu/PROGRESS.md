# دفتر پیشرفت: منوی ترمینال v2

## وضعیت (2026-12-25)
- برنچ `feat/terminal-menu-v2` از `ff62bd8d` (= `main` = `v0.4.0`) جدا شده است.
- تست منو (`scripts/test_menu.sh` + `scripts/menu_driver.py`) در CI است؛ فعلاً دو رفتار منوی `v0.4.0` را ثبت می‌کند.
- باگ هشدار آپدیت دروغین رفع شده است (`scripts/lib/version.sh`، تست در `test_version.sh`).
- راستی‌آزمایی محلی: `test_version.sh` 21/21 و `test_menu.sh` 2/2 سبز.

## گام‌ها
- [x] 1. ماتریس پوشش (`COVERAGE.md`)
- [x] 2. `scripts/test_menu.sh` + CI (چارچوب؛ پوشش هر صفحه همراه گام 5 کامل می‌شود)
- [x] 3. باگ هشدار آپدیت دروغین
- [ ] 4. `scripts/lib/ui.sh`
- [ ] 5. صفحه‌ها
- [ ] 6. CLI، help، get.sh، مستندات
- [ ] 7. گزارش نهایی و انتظار برای «برو»

## قدم بعدی
گام 4.
