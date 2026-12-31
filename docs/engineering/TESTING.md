# آزمایش

معیارهای انتشار: `docs/20-TESTING-QUALITY-RELEASE.md`. دروازه‌ها: `.github/workflows/ci.yml` (روی GitHub اجرا می‌شود).

## علت قرمزشدن drillهای CI

این دو job گاهی قرمز می‌شوند و لاگشان بدون ورود به GitHub خوانده نمی‌شود؛ annotationها بدون token خوانده می‌شوند:

```bash
curl -s https://api.github.com/repos/archerhabibi/melorin/commits/<sha>/check-runs   # id و نتیجهٔ هر job
curl -s https://api.github.com/repos/archerhabibi/melorin/check-runs/<id>/annotations
```

دو علت دیده‌شدهٔ `backup-restore-move` که از کد نیست و از Docker روی runner است (2026-12-30):

- `failed to bind host port for 0.0.0.0:443 … address already in use` هنگام بالاآمدن دوبارهٔ Caddy.
- `failed to mkdir …_api_storage/_data/storage: file exists` هنگام شروع هم‌زمان سرویس‌ها روی volume تازه.

## نصب زنده (بدون باقی‌گذاشتن داده)

```bash
cd /opt/melorin
# برداشتن و ثبت دوبارهٔ دامنهٔ نماینده (rollback می‌شود)
docker exec -i melorin-api-1 python - < scripts/live_smoke_reseller_domain.py
# تنظیمات مالک داخل ربات نماینده؛ داده می‌نویسد (دستور دقیق در سرتیتر اسکریپت)
docker exec -i -w /app -e SMOKE_STORE_SLUG=<slug> -e OWNER_TELEGRAM_ID=<id> -e OTHER_TELEGRAM_ID=<id> melorin-telegram_reseller-1 python - < scripts/live_e2e_reseller_owner.py
# §6، §7، §8، §10 و رد درخواست ناشناس در API
docker exec -i melorin-api-1 python - < scripts/live_smoke_rollback.py
# §9؛ شناسهٔ تلگرام یک مشتری موجود را بدهید (چیزی به تلگرام فرستاده نمی‌شود)
docker exec -i -e SMOKE_TELEGRAM_ID=<id> melorin-telegram_main-1 python - < scripts/live_smoke_start.py
# خرید و مرجوعی واقعی روی پنل: داده می‌نویسد و می‌ماند، پیام تلگرام می‌فرستد و یک نوبت مرجوعی خودکار مصرف می‌کند
docker exec -i -e E2E_USER_ID=<users.id> -e E2E_CONFIRM=writes-real-data melorin-api-1 python - < scripts/live_e2e_return.py
# صف تأیید مدیر از مسیر HTTP پنل (رد، تلاش مجدد، تأیید) پس از پرشدن سهمیهٔ خودکار: دو خرید واقعی؛ اکانتِ ردشده روی پنل می‌ماند
docker exec -i -e E2E_USER_ID=<users.id> -e E2E_CONFIRM=writes-real-data melorin-api-1 python - < scripts/live_e2e_return_queue.py
# کسر جزئی با مصرف واقعی، سه مرحله: خرید، ترافیک، مرجوعی (دستور دقیق در سرتیتر هر اسکریپت)
docker exec -i -e E2E_PHASE=buy -e E2E_USER_ID=<users.id> -e E2E_CONFIRM=writes-real-data melorin-api-1 python - < scripts/live_e2e_return_partial.py
python3 scripts/live_e2e_traffic.py <xray binary> <vpn_accounts.id> <MiB>
docker exec -i -e E2E_PHASE=return -e E2E_ACCOUNT_ID=<vpn_accounts.id> -e E2E_CONFIRM=writes-real-data melorin-api-1 python - < scripts/live_e2e_return_partial.py
# اصلاح دستی کیف پول از مسیر پنل: دو تراکنش +1000 و -1000 و رویداد audit آن‌ها می‌ماند، موجودی به مقدار اول برمی‌گردد
docker exec -i -e E2E_CONFIRM=writes-real-data -e E2E_USER_ID=<users.id> -e E2E_ADMIN_ID=<users.id> melorin-api-1 python - < scripts/live_e2e_wallet_adjust.py
# backup و تمرین restore روی دیتابیس موقت
melorin backup now
melorin backup verify <NAME> --drill --identity secrets/backup/age-identity.txt
```

`/start` با شناسهٔ مشتری، آخرین زمان ورود همان مشتری را در Core به‌روز می‌کند.

**مجموعهٔ pytest را هرگز به دیتابیس نصب وصل نکنید.** `scripts/check_secrets.sh` را روی `/opt/melorin` اجرا نکنید.

## آزموده‌نشده روی نصب زنده

- کلیک روی دکمه‌های تأیید/رد/تلاش مجدد در مرورگر و ورود واقعی مدیر (routeهای HTTP آن‌ها روی نصب زنده با جایگزینی ورود پاس شدند).
- ادامهٔ خرید در مرورگر (فقط تست خودکار وب).
- کسر دستی هم‌زمان (در CI روی PostgreSQL پوشش دارد).
