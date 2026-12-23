---
name: melorin-server-move
description: ادامه‌ی کار «ریستور/انتقال آسان ملورین روی سرور جدید» و «نمایش نسخه‌ی نصب‌شده و نسخه‌ی قابل آپدیت». هر وقت کار درباره‌ی restore، move، export، update یا نسخه در منوی melorin است، پیش از هر کاری این فایل را کامل بخوان و از چک‌لیست ادامه بده.
---

# پرامپت تحویل (برای نفر / هوش مصنوعی بعدی)

```
تو ادامه‌دهنده‌ی کار «ریستور آسان روی سرور جدید» در ملورین هستی (github.com/archerhabibi/Melorin).
از MCP به سرور قدیمی/توسعه وصلی (root، Docker). اول این را اجرا کن:
cd /opt/melorin-dev && . /root/.config/melorin/env.sh && git fetch --all --prune &&
git checkout feat/easy-restore && git pull --ff-only && cat .claude/skills/melorin-server-move/SKILL.md
بعد از اولین مورد باز چک‌لیست ادامه بده. هر گام کوچک را جدا commit و push کن و همین فایل را به‌روز کن.
```

# درخواست مالک (۲۰۲۶-۱۲-۲۳)

1. ریستور روی سرور جدید سخت و گیج‌کننده است (مالک نتوانست). باید به راحت‌ترین و بهترین شکل طراحی و اجرا شود.
2. نسخه‌ی نصب‌شده روی سرور و نسخه‌ی موجود برای آپدیت در منوی `melorin` نشان داده شود.
3. کاربری وجود ندارد: breaking change و بازطراحی کامل آزاد است.
4. برنچ جدید در GitHub؛ هر گام کوچک همان لحظه پوش شود.
5. درخواست به‌صورت prompt/skill نوشته شود تا نفر بعدی از روی سرور ادامه دهد (همین فایل).

# محیط

- سرور قدیمی/توسعه (MCP، hostname `formeltes`): `/opt/melorin` = استک زنده (ajd4r.ir)، **دست نزن**.
  کار توسعه در `/opt/melorin-dev`. بک‌آپ خروجی مالک در `/root/melorin-export/`.
- سرور جدید مالک (`91.107.245.95`، shop.88promax.ir) از MCP در دسترس نیست.
- پوش: `. /root/.config/melorin/env.sh` (GIT_ASKPASS). توکن را `cat` نکن و جایی ننویس. اگر رد شد از مالک توکن بخواه.
- `docker-compose.yml` مقدار `name: melorin` دارد و image tag ها مشترک‌اند: **هیچ نصب آزمایشی را روی همان Docker میزبان
  اجرا نکن** (volume و image استک زنده را خراب می‌کند). «سرور جدید» آزمایشی = کانتینر privileged با Docker داخلی:
  `/root/rehearsal/` (`Dockerfile`, `up.sh`, `up.log`؛ کانتینر `newsrv`). پایان کار: `docker rm -f newsrv; docker volume rm newsrv_docker`.
- نصب آزمایشی بدون توکن ربات و ریستور همیشه با `--start-paused` (دیتابیس توکن ربات نماینده دارد؛ دو poller = خطای 409 روی سایت زنده).

# ریشه‌ی گیر کردن مالک (تأیید‌شده)

- سرور جدید روی **v0.1.0** بود (از روی متن منو در اسکرین‌شات)؛ بک‌آپ با **v0.2.0** گرفته شده بود.
- منوی ریستور v0.1.0 کلید سرور قدیمی را اصلاً نمی‌پرسد ← همیشه `identity_mismatch`. `move` هم ندارد.
- نصب از release مقدار `REPO_REF=vX.Y.Z` را در `var/install-mode` می‌نویسد و کد قدیمی `update` فقط وقتی REF یک
  branch باشد سراغ تگ جدیدتر می‌رود. یعنی `melorin update` روی v0.1.0/v0.2.0 **کاری نمی‌کند** (و بعد از آپدیت دستی
  می‌تواند **downgrade** کند). راه عبور از نسخه‌ی قدیمی:
  `sed -i 's/^REPO_REF=.*/REPO_REF=main/' /opt/melorin/var/install-mode && melorin update`
- نسخه هیچ‌جای منو دیده نمی‌شد.
- کلید درست در `/root/age-identity-old.txt` کنار بک‌آپ بود و ابزار سراغش نرفت.

# طراحی

اصل: **یک فایل، یک دستور، بدون دانستن مفهوم «کلید».**

- `melorin update`: همیشه جدیدترین release (مگر نصب pin‌شده با `get.sh --ref/--commit`)، بدون downgrade.
- بنر منو / `melorin version` / status / doctor: نسخه‌ی نصب‌شده و آخرین release.
- `melorin restore --from FILE` بدون `--identity`: اگر کلید همین سرور باز نکرد، کلیدهای کنار فایل و `/root` خودکار امتحان شوند.
- `melorin export` (سرور قدیمی): یک فایل `melorin-transfer-*.kit` رمزشده با رمز عبور
  (بک‌آپ + کلید + تنظیمات قابل‌حمل `.env` مثل توکن ربات).
- `melorin move FILE.kit | root@OLD` (سرور جدید): اگر نصب نیست خودش نصب می‌کند، ریستور paused، تنظیمات را می‌نشاند.

# پیشرفت (بعد از هر گام به‌روز کن)

- [x] ۱. نسخه و اصلاح update (`scripts/lib/version.sh`، `scripts/test_version.sh`، `melorin version`، `update --latest`)
- [x] ۱ب. دریافت بک‌آپ و کلید از سرور قدیمی با SSH داخل `melorin move` (روی سرور نصب‌شده)
- [ ] ۲. پیدا کردن خودکار کلید در restore
- [ ] ۳. kit، export و move از فایل kit
- [ ] ۴. منو و get.sh (`get.sh move` روی سرور خالی)
- [ ] ۵. مستندات و CHANGELOG
- [ ] ۶. تست end-to-end روی «سرور جدید» آزمایشی
- [ ] ۷. PR به `main`؛ merge و تگ release فقط با «go» مالک (merge به `main` خودکار روی استک زنده deploy می‌شود)

# تست

`bash scripts/test_backup_cli.sh && bash scripts/test_version.sh && bash scripts/test_deploy.sh`
و shellcheck: `docker run --rm -v "$PWD":/mnt koalaman/shellcheck:stable -x melorin.sh get.sh scripts/lib/*.sh`
