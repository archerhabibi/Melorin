# تغییرات branch نسبت به `main` (v0.6.0)

تغییرنامهٔ رسمی مخزن `CHANGELOG.md` در ریشه است.

- اصلاح دستی کیف پول مشتری در فروشگاه اصلی.
- ادامهٔ خرید پس از تأیید شارژ (ربات و وب).
- مهلت تمدید قابل تنظیم؛ پیش‌فرض ۳۰ روز، صفر یعنی بدون مهلت.
- `/start` فقط یک پیام می‌فرستد.
- مرجوعی با بازپرداخت جزئی و صف تأیید مدیر؛ migration `0011_account_return_refund`.
- `scripts/live_smoke_rollback.py` و `scripts/live_smoke_start.py` برای آزمایش نصب زنده.
- داشبورد `/start` دیگر تگ HTML را به‌صورت متن نشان نمی‌دهد.
- `scripts/live_e2e_return.py`: خرید و مرجوعی واقعی روی نصب زنده.
- `scripts/live_e2e_return_queue.py`: رد و تأیید مدیر در صف مرجوعی، روی پنل واقعی.
- `scripts/live_e2e_return_partial.py` و `scripts/live_e2e_traffic.py`: کسر جزئی با مصرف واقعی، روی پنل واقعی.
- رفع باگ: «تلاش مجدد» مرجوعی در پنل مدیر چیزی ثبت نمی‌کرد (commit نداشت)؛ اکنون ثبت و audit می‌شود.
- `scripts/live_e2e_return_queue.py` تأیید، رد و تلاش مجدد را از routeهای HTTP پنل مدیر اجرا می‌کند.
- CI: اگر drillهای `menu` یا `backup-restore-move` قرمز شوند، آخرین مرحله و انتهای خروجی (پاک‌شده از راز) به‌صورت annotation عمومی نوشته می‌شود (`scripts/ci_annotate_failure.py`).
