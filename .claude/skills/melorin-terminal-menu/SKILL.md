---
name: melorin-terminal-menu
description: ادامهٔ بازطراحی کامل منوی مدیریت ترمینال ملورین (melorin.sh) روی برنچ feat/terminal-menu-v2. هر وقت صحبت از منوی ملورین، منوی ترمینال، «ادامه بده»، melorin.sh یا این برنچ شد، پیش از هر کاری این را کامل بخوان.
---

# بازطراحی منوی ترمینال ملورین

## مشخصات سرور
خصوصی است و در ریپو نیست. روی سرور توسعه، پیش از هر کاری این را بخوان:
`/root/.claude/skills/melorin-terminal-menu/SKILL.md`

## درخواست صاحب پروژه (عین متن)
> ریپو زیر واسه خودمه https://github.com/archerhabibi/Melorin
> منوی مدیریت تعاملی ترمینال را دوباره به بهترین و عالی ترین و بروزترین شکل ممکن طراحی، design و اجرا کن و مطمین شو تمام آنها بدرستی کار میکنند.
> پروژه ملورین هنوز release شده ولی کاربری ندارد، پس breaking change و بازطراحی کامل آزاد است.
> در گیت هاب یک برنچ جدید بساز و هر گام و پیشرفت کوچک را به آن پوش کن.

برنچ `feat/terminal-menu-v2` ساخته شده است (مبدأ: `ff62bd8d` = `v0.4.0`). برنچ دیگری نساز.

## قانون‌های سخت
1. بدون «برو»ی صریح صاحب پروژه: هیچ تغییری روی نصب زنده، هیچ merge، هیچ tag یا release.
2. `/opt/melorin` نصب زنده است و دستور `melorin` به آن لینک است. آنجا ویرایش، checkout، fetch یا اجرای منو و `melorin update` ممنوع.
3. **خطر اصلی:** `docker-compose.yml` مقدار `name: melorin` دارد. هر کپی از `melorin.sh` با docker واقعی همان سرویس زنده را کنترل می‌کند (Stop سایت را می‌خواباند، Uninstall دیتابیس را پاک می‌کند).
4. `do_uninstall` مسیرهای ثابت `/usr/local/bin/melorin` و `/etc/cron.d/melorin-ops-watch` را پاک می‌کند، حتی از کپی تستی.
5. پس منو فقط داخل کانتینر دورریختنی (بدون docker socket) با `docker` جعلی، یا در CI، اجرا شود.
6. هیچ رمز، توکن، IP یا دامنهٔ واقعی در commit یا خروجی نیاید. ریپو عمومی است.
7. push به این برنچ فقط CI را اجرا می‌کند؛ deploy فقط از `main` است.

## شروع هر نشست
1. این فایل و `PROGRESS.md` کنارش را بخوان.
2. وضعیت را راستی‌آزمایی کن: `git fetch`، `git status`، `git log --oneline origin/main..HEAD`، نتیجهٔ CI آخرین commit. اگر با `PROGRESS.md` نمی‌خواند، واقعیت git ملاک است.
3. اول به فارسی بگو کجای کار هستیم و قدم بعدی چیست، بعد ادامه بده.

## نقشهٔ کد فعلی
- `melorin.sh`: منو (`main_menu`)، زیرمنوها (`service_menu`، `web_panel`، `edit_env`)، `menu_update`، `do_uninstall`، `do_doctor` و dispatch دستورها.
- `scripts/lib/`: `common.sh`، `version.sh`، `backup_cli.sh` (`backup_menu` و زیرمنوهای restore و key)، `backup_keys.sh`، `backup_domains.sh`، `backup_pause.sh`، `domain_cmd.sh`، `move_kit.sh`، `backup_move.sh`.
- دستورها: menu، install، update [--latest]، version، status، doctor، panel، backup، restore، resume، export، move، domain، restart، logs، help.
- وابسته‌ها: `get.sh` (منو و آرگومان‌ها را صدا می‌زند)، `.github/workflows/release.yml` (`melorin.sh` را منتشر می‌کند)، راهنمای پنل ادمین در `apps/admin-web/src/help/`.
- تست‌ها: `scripts/test_{deploy,backup_cli,version,move}.sh` و در `apps/api/tests`: `contracts/test_one_line_installer.py`، `service/test_admin_telegram_id.py` و `test_referral_coupon_store_scope.py`. بعضی متن یا تابع‌ها را مستقیم از `melorin.sh` می‌خوانند؛ با جابه‌جایی کد آگاهانه به‌روزشان کن، assertion را حذف نکن.

## باگ‌هایی که باید رفع شوند (از روی کد و سرور دیده شده)
1. **هشدار آپدیت دروغین:** کلونی که روی commit نسخهٔ `v0.4.0` است ولی تگ آن را ندارد، `v0.3.0+39` و `UPDATE AVAILABLE: v0.4.0` نشان می‌دهد (`ver_latest` از remote می‌خواند، `ver_base` از تگ‌های محلی). راه پیشنهادی: مقایسهٔ HEAD با commit تگ remote (`refs/tags/X^{}`). تست در `test_version.sh`.
2. در Service، Web panel و Edit .env پیام `Invalid choice` بلافاصله با `clear` پاک می‌شود.
3. رقم فارسی و عربی در انتخاب منو پذیرفته نمی‌شود (`fold_digits` هست ولی اعمال نشده).
4. ناهماهنگی: `q` در بعضی منوها کار می‌کند و در بعضی نه؛ Enter خالی در منوی اصلی از برنامه خارج می‌شود؛ منوی Backups ظاهر متفاوتی دارد.

## طراحی هدف (پیشنهاد؛ با دلیل می‌توانی بهترش کنی)
- Bash خالص بدون وابستگی تازه، چون روی سرور خام و هنگام بازیابی هم باید کار کند.
- متن رابط انگلیسی (فرض: ترمینال‌ها فارسی راست‌به‌چپ را بد نشان می‌دهند).
- حرکت با ↑↓ یا j/k و Enter، میان‌بر عدد و حرف، `q`/Esc برای بازگشت؛ در همهٔ صفحه‌ها یکسان.
- حالت ساده برای `TERM=dumb` و `MELORIN_PLAIN=1`؛ پشتیبانی `NO_COLOR`؛ جایگزین ASCII؛ خوانا در 80×24 و عرض حدود 50 (موبایل). بازگرداندن وضعیت ترمینال هنگام خروج.
- سربرگ کوتاه: وضعیت (running / degraded / stopped)، دامنه‌ها، نسخه، سن آخرین بکاپ. رسم صفحه منتظر شبکه نماند (cache).

```
 Melorin v0.4.0   ● running   up to date
 store example.com · admin admin.example.com · backup 3h ago

 Overview    1 Status & health   2 Logs
 Manage      3 Services          4 Settings       5 Web panel
 Protect     6 Update            7 Backups        8 Move server
 Help        9 Doctor            d Danger zone    q Quit
```

- کار مخرب (uninstall، restore، stop، move): اول بگو چه می‌شود، تأیید تایپی، پیش‌فرض «نه». Uninstall از فهرست اصلی به Danger zone برود.
- پس از هر کار: OK یا FAIL و قدم بعدی. Ctrl-C به منو برگردد.
- ساختار: ابزارهای رسم و ورودی در `scripts/lib/ui.sh`، صفحه‌ها در `scripts/lib/menu.sh`، `melorin.sh` برای dispatch.
- breaking change آزاد است، ولی `get.sh`، نصب بدون پرسش، cron، `help` و مستندات باید هماهنگ بمانند.
- پس از Update منو با کد تازه دوباره اجرا می‌شود (`exec bash "$SELF"`)؛ این رفتار نشکند.

## ترتیب کار
هر گام: پیاده‌سازی، تست، به‌روزرسانی `PROGRESS.md`، commit، push.
1. ماتریس پوشش: همهٔ صفحه‌ها، گزینه‌ها و دستورها (`COVERAGE.md`).
2. `scripts/test_menu.sh`: کانتینر دورریختنی، docker جعلی که فراخوانی‌ها را ثبت می‌کند، راننده با pty پایتون یا tmux. اول رفتار فعلی را ثبت کن؛ به CI اضافه کن.
3. باگ نسخه.
4. `ui.sh`.
5. صفحه‌ها یکی‌یکی: اصلی، Services، Settings، Web panel، Backups، Move، Update، Doctor، Danger zone.
6. CLI، `help`، `get.sh`، مستندات (هر ارجاع به شمارهٔ گزینهٔ قدیمی).
7. گزارش نهایی و انتظار برای «برو».

قالب commit طبق `CONTRIBUTING.md`.

## تعریف «تمام شد»
- هر ردیف `COVERAGE.md` تست دارد و معلوم است «با stub» آزموده شده یا «واقعی».
- `shellcheck` تمیز، تست‌های shell و pytest مرتبط سبز، CI سبز.
- uninstall، restore، move و update واقعی فقط روی سرور یا VM دورریختنی و با اجازهٔ صاحب پروژه. چیزی را که فقط با stub دیده‌ای «کار می‌کند» گزارش نده.
