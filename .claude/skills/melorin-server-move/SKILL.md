---
name: melorin-server-move
description: ادامه‌ی کار «انتقال/ریستور ملورین روی سرور جدید با یک دستور» و «نمایش نسخه‌ی نصب‌شده و نسخه‌ی قابل آپدیت». هر وقت کار درباره‌ی restore، move، export، update یا نسخه در منوی melorin است، اول این را بخوان.
---

# درخواست مالک (۲۰۲۶-۱۲-۲۳)
ریپو: https://github.com/archerhabibi/Melorin (مال خود مالک)

1. ریستور روی سرور جدید هنوز سخت و گیج‌کننده است (مالک نتوانست). باید به راحت‌ترین و بهترین شکل ممکن طراحی و اجرا شود.
2. نسخه‌ی فعلی روی سرور و نسخه‌ی موجود برای آپدیت در منو نشان داده شود.
3. ملورین release شده ولی کاربری ندارد: breaking change و بازطراحی کامل آزاد است.
4. برنچ جدید در گیت‌هاب؛ هر گام کوچک پوش شود.
5. این درخواست به‌صورت prompt/skill نوشته شود تا نفر یا هوش مصنوعی بعدی از روی سرور ادامه دهد.

# محیط
- سرور قدیمی/توسعه: 91.107.175.247 (دسترسی MCP). کد توسعه: /opt/melorin-dev . /opt/melorin نصب واقعی است؛ دست نزن.
- سرور جدید مالک: 91.107.245.95 (از MCP در دسترس نیست).
- برنچ کار: feat/one-command-move (از feat/easier-move که دو کامیت جلوتر از main است).
- پوش: روی سرور credential گیت‌هاب نیست. با توکن مالک: `bash /root/push-move-branch.sh` . توکن را در فایل ننویس.

# ریشه‌ی گیر کردن مالک (بررسی‌شده در کد)
- نصب از release، `REPO_REF=v0.1.0` را در var/install-mode می‌نویسد و `melorin update` فقط وقتی سراغ تگ جدیدتر می‌رود که REF یک branch باشد. پس نصب‌های release هیچ‌وقت آپدیت نمی‌شوند.
- سرور جدید روی v0.1.0 مانده: ریستورش کلید سرور قدیمی را نمی‌پرسد و `move` ندارد. نسخه هم جایی دیده نمی‌شد.
- فایل `/root/age-identity-old.txt` کنار بکاپ بود ولی ابزار سراغش نرفت.

# طراحی
- `melorin update`: همیشه جدیدترین release (مگر نصب pin شده با `get.sh --ref/--commit`)، بدون downgrade؛ REF جدید ذخیره می‌شود.
- بنر منو / `melorin version` / status: نسخه‌ی نصب‌شده و آخرین release (کش یک‌ساعته، timeout کوتاه).
- `melorin restore --from FILE` بدون `--identity`: کلیدها خودکار پیدا و امتحان می‌شوند.
- `melorin move [root@OLD | FILE]`: روی سرور خالی هم کار می‌کند (خودش نصب می‌کند)، تنظیمات .env قابل‌حمل را می‌آورد، یک تأیید می‌گیرد.
- `melorin export`: روی سرور قدیمی یک فایل رمزشده با passphrase (بکاپ + کلید + تنظیمات) برای وقتی SSH بین دو سرور ممکن نیست.
- بسته‌ی انتقال (kit): tar با پوشه‌ی melorin-kit/{melorin-*.mbk.age, age-identity.txt, settings.env, kit.info}.

# پیشرفت (بعد از هر گام به‌روز کن)
- [x] ۱. نسخه و اصلاح update (scripts/lib/version.sh، scripts/test_version.sh؛ `melorin version`، `update --latest`)
- [ ] ۲. پیدا کردن خودکار کلید در restore
- [ ] ۳. kit، export و move
- [ ] ۴. منو و get.sh
- [ ] ۵. مستندات و CHANGELOG
- [ ] ۶. تست end-to-end روی «سرور جدید» شبیه‌سازی‌شده

# تست
`bash scripts/test_backup_cli.sh && bash scripts/test_deploy.sh && shellcheck -x melorin.sh get.sh scripts/lib/*.sh`
پیش از شروع این کار دو تست اول سبز بودند.
