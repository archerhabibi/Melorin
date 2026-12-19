# TODO — باقی‌ماندهٔ اجرای گزارش ممیزی (تا v0.1.0؛ برنچ تاریخی `fix/report-implementation` ادغام شده است)

مورد باز غیرمسدودکنندهٔ انتشار: M-06 (جزئیات در همین فایل، دستهٔ مربوط).

ترتیب دسته‌ها: امنیت/پایداری > باگ/مالی > معماری > تست/CI > مستندات.
هر دسته یک commit و یک push. وضعیت: `[x]` انجام شد، `[ ]` باقی‌مانده، `[~]` بخشی/نیازمند محیط واقعی.

## دسته ۱ — امنیت و پایداری (M-04, M-11)
- [x] M-04 Rate limiter محلی: سقف تعداد کلید + پاک‌سازی دوره‌ای + `time.monotonic()`
- [x] M-11 Health: `rate_limit` در production هنگام قطع Redis برابر `fail_closed`

## دسته ۲ — مالی / باگ (M-10, M-03)
- [x] M-10 جدول `refund_operations` (state machine، idempotency key یکتا، lease، تلاش، audit)
- [x] M-10 `refund_payment` دو‌فازی: commit قبل از Gateway، فراخوانی Gateway بیرون از تراکنش، فاز نهایی با ledger reversal یک‌بار
- [x] M-10 job بازیابی (lease منقضی → ادامه/manual_review)
- [x] M-03 تفکیک Refund واقعی Gateway از جبران دستی (manual_review به‌جای 500/NotImplemented)
- [x] تست‌ها: refund تکراری، شکست gateway، crash پس از gateway، lease

## دسته ۳ — معماری (M-06, M-12)
- [x] M-06 (ترنسپورت) همهٔ درخواست‌های admin-web از `@melorin/api-client` عبور می‌کنند: متد جدید `raw` (bearer + یک refresh مشترک روی 401، بدن verbatim)، `authFetch` فقط wrapper آن است و ۶۷ فایلِ `call` بدون تغییر رفتار روی همان سوارند؛ تست‌های api-client و admin-web سبز.
- [~] M-06 (تایپ endpoint-به-endpoint) ~۲۱۰ call-site با مسیر پویا/الگوی `call(path, init)` هنوز مسیر literal ندارند تا schema بدنه را چک کند؛ ratchet جلوی افزایش را می‌گیرد و تست `call-paths-contract` تضمین می‌کند هر مسیر literal هنوز در OpenAPI وجود دارد (drift-guard). store-web: فراخوانی‌های خام `fetch` فقط bootstrap احراز هویت (google/email/handoff/refresh) هستند و عمداً ماندند.
- [x] M-12 ADR-R1 (refund، commission، FX، identity)

## دسته ۴ — تست / CI (M-05, M-01, M-02)
- [x] M-05 حذف `continue-on-error` از web-e2e (روی CI سبز: ۲۴ passed)
- [x] M-01 STATUS.md از سورس بازتولید می‌شود (`gen_docs --check` پاس)
- [x] M-02 `gen_docs.py` پیام روشن «وابستگی‌ها را نصب کنید» می‌دهد؛ import اپ عمداً می‌ماند چون فهرست route از OpenAPI زنده خوانده می‌شود
- [x] CI quality: `npm audit` به runtime=high / dev=critical (ADR-R2) برای picomatch بدون نسخهٔ اصلاح‌شده

## دسته ۵ — مستندات
- [x] CHANGELOG.md (خلاصه) + ورودی تاریخ‌دار docs/06 + ADR-R1/R2 + docs/15 + STATUS
- [x] README.md / README.fa.md: baseline، refund، گیت کیفیت

## باقی‌مانده (نیازمند محیط واقعی یا تصمیم کسب‌وکاری)
- M-06 فقط تایپ‌کردن literal هر endpoint (بالا) — PRهای کوچک endpoint-by-endpoint.
- M-07 پروفایل dev/prod در Compose: عمداً تغییر نکرد (`integration_smoke.sh` وجود prometheus/alertmanager را الزامی می‌داند؛ تغییر رفتار پیش‌فرض نیازمند تصمیم محصول است). استک کامل روی سرور واقعی با موفقیت بالا آمد.
- M-08 تست Provider واقعی (Sanaei, PasarGuard, Telegram, Zarinpal sandbox, S3): نیازمند کلید/پنل/sandbox.
- M-09 علت دقیق شکست Deploy #128: باید از لاگ همان run خوانده شود؛ پیش‌بررسی SSH/secrets اضافه شد تا از این پس علت در لاگ روشن باشد.
- Reconciliation فعال refund با درگاه (استعلام وضعیت): نیازمند API واقعی درگاه؛ فعلاً `manual_review`.

## انجام‌شده روی سرور واقعی (2026-11-18)
- [x] `tests/postgres` (۱۲ passed، شامل migration baseline و تست جدید هم‌زمانی refund)
- [x] Docker Compose از دیتابیس خالی + `scripts/e2e_smoke.py` ALL PASSED
- [x] load probe: 74 rps، p95 984ms، خطا ۰
