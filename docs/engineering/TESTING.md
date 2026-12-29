# آزمایش

معیارهای انتشار: `docs/20-TESTING-QUALITY-RELEASE.md`. دروازه‌ها: `.github/workflows/ci.yml` (روی GitHub اجرا می‌شود).

## نصب زنده (بدون باقی‌گذاشتن داده)

```bash
cd /opt/melorin
# §6، §7، §8، §10 و رد درخواست ناشناس در API
docker exec -i melorin-api-1 python - < scripts/live_smoke_rollback.py
# §9؛ شناسهٔ تلگرام یک مشتری موجود را بدهید (چیزی به تلگرام فرستاده نمی‌شود)
docker exec -i -e SMOKE_TELEGRAM_ID=<id> melorin-telegram_main-1 python - < scripts/live_smoke_start.py
# backup و تمرین restore روی دیتابیس موقت
melorin backup now
melorin backup verify <NAME> --drill --identity secrets/backup/age-identity.txt
```

`/start` با شناسهٔ مشتری، آخرین زمان ورود همان مشتری را در Core به‌روز می‌کند.

**مجموعهٔ pytest را هرگز به دیتابیس نصب وصل نکنید.** `scripts/check_secrets.sh` را روی `/opt/melorin` اجرا نکنید.

## آزموده‌نشده روی نصب زنده

- اجرای واقعی مرجوعی (غیرفعال‌کردن، خواندن مصرف، بازپرداخت و حذف روی پنل).
- ادامهٔ خرید در مرورگر (فقط تست خودکار وب).
- کسر دستی هم‌زمان (در CI روی PostgreSQL پوشش دارد).
