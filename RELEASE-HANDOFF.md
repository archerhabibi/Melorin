---
name: melorin-release
description: ادامهٔ کار بازبینی، اصلاح و انتشار نخستین release ملورین (melorin-py) روی سرور از طریق MCP؛ هر گام کوچک روی برنچ release/v0.1.0-prep پوش می‌شود و در پایان تگ vX.Y.Z زده می‌شود. هر نفر یا هوش مصنوعی بعدی اول این فایل را کامل بخواند.
---

# HANDOFF — بازبینی و انتشار نخستین release ملورین

> برنچ: `release/v0.1.0-prep` (از `main`) · ریپو: `github.com/archerhabibi/melorin-py` (عمومی) · هدف: آماده‌سازی و انتشار نخستین release.
> این فایل بعد از هر گام به‌روز و همراه همان commit پوش می‌شود. **توکن/رمز/مقدار `.env` را هرگز در فایل، لاگ، commit یا پاسخ ننویس.**

## درخواست مالک (خلاصه)

مالک می‌خواهد ملورین را release و منتشر کند. قبل از آن، کل پروژه باید بازبینی شود و هر چه لازم است اصلاح شود. مالک این‌ها را گفته است:

- کار روی سرور با ابزار MCP انجام شود. روی سرور هر چیزی را می‌شود نصب یا حذف کرد؛ Docker نصب است و باید از آن استفاده شود.
- ملورین هنوز release نشده و کاربر ندارد: breaking change و بازطراحی کامل **تا لحظهٔ زدن تگ** آزاد است.
- روی GitHub یک برنچ جدید ساخته شود و **هر گام و پیشرفت کوچک** همان لحظه روی آن پوش شود.
- هر نفر یا هوش مصنوعی بعدی باید بتواند کار را از روی سرور و همین فایل ادامه بدهد.

## قواعد (حتماً رعایت شود)

1. **توکن:** پوش با `GIT_ASKPASS` از فایل root-only انجام می‌شود (پایین ببین). آن فایل را `cat` نکن، در remote ننویس.
2. **`upstream_bot` و `sanaei`:** adapterهای پنل `upstream_bot` و `sanaei` را هرگز حذف نکن (تصمیم صریح مالک، audit T16). «بازطراحی آزاد» این دو را شامل نمی‌شود.
3. **استک زنده `/opt/melorin`:** چک‌اوت دیپلوی‌شده است. روی آن برنچ نساز، فایل ردیابی‌شده را ویرایش نکن، `.env` و `secrets/` آن را چاپ نکن. کار توسعه فقط در `/opt/melorin-dev`.
4. **نیازمند «go» صریح مالک در گفتگو** (قبلش آماده کن، بعد یک‌بار بپرس): merge به `main`، push تگ `vX.Y.Z` (انتشار عمومی و غیرقابل‌برگشت‌تر از بقیه)، و به‌روزرسانی استک زنده به `main`. همچنین حذف برنچ‌های ریموت و force-push ممنوع مگر با تأیید مالک.
5. هر گام: یک commit کوچک با پیام Conventional Commits (قالب `.gitmessage`) + `git push` + تیک‌زدن چک‌لیست پایین. گام خراب‌شده را با یادداشت در «مشکلات باز» ثبت کن، پنهانش نکن.
6. تا آخرِ کار فقط ادعایی بنویس که اجرا و دیده‌ای (دستور + نتیجه). ادعای «تست شد» بدون اجرا ممنوع.

## شروع کار هر نفر / هوش مصنوعی بعدی

هر فراخوانی `run_command` یک شل جدید است؛ `env.sh` را در همان فراخوانی بخوان.

```bash
cd /opt/melorin-dev
. /root/.config/melorin/env.sh                 # GIT_ASKPASS برای push
git fetch --all --prune
git checkout release/v0.1.0-prep && git pull --ff-only
cat RELEASE-HANDOFF.md && git log --oneline -15
```

یادداشت‌های محیط (از جلسه‌های قبل):

- روی هاست `npm`/`node`/`gh`/`jq` نیست. وب: `docker run --rm -v "$PWD":/w -w /w/apps/<app> node:22-alpine sh -c "npm ci && npm run lint && npm run typecheck && npm run format:check && npm test && npm run build"`. برای GitHub از `git` و `python3` (`urllib` روی API عمومی) استفاده کن.
- پایتون: `/opt/melorin-dev/.venv/bin/` (ruff, pytest, mypy, lint-imports). تست PostgreSQL: متغیر `TEST_PG_URL` و کانتینر موقت `mig-pg` روی `127.0.0.1:55432`.
- فراخوانی MCP طولانی (بیش از حدود ۲ دقیقه) گاهی Bad Gateway می‌دهد: کار سنگین را با `nohup ... > /root/release-runs/NAME.log 2>&1 &` اجرا کن و با poll کوتاه بخوان.
- منابع سرور محدود است (حدود ۳٫۷ گیگ RAM، ۲۶ گیگ دیسک آزاد). چند build سنگین را هم‌زمان اجرا نکن. پورت‌های ۸۰ و ۴۴۳ دست Caddy زنده است؛ هر آزمایش نصب باید نام پروژهٔ compose و پورت جدا داشته باشد.
- مرجع دروازه‌های کیفیت: `.github/workflows/ci.yml` (jobهای `quality-suite`, `web-e2e`, `postgres-lane`, `quality`) و `make guards`, `make quality-gate`, `make migration-smoke`, `make integration-smoke`, `make e2e-restore`.

## وضعیت در لحظهٔ شروع (۲۰۲۶-۱۲-۱۹)

| مورد | وضعیت |
|---|---|
| `main` | `c05ffc44` (merge PR #260، لوگوی فروشگاه). CI و Changelog روی آن سبز |
| استک زنده `/opt/melorin` | detached روی `50783046` (کد برنامه با `main` یکی است؛ فقط docs فرق دارد)، ۱۲ کانتینر healthy، مایگریشن `0004_store_logos` اعمال شده |
| workflow `Deploy` | روی `main` **شکست می‌خورد** در گام «بررسی پیکربندی و دسترسی SSH» (jobهای `prepare` سبز، `deploy` قرمز). احتمالاً secretهای SSH در تنظیمات GitHub ست نیست؛ این کار مالک است. لاگ run را بخوان و فقط در گزارش بنویس |
| نسخه | `apps/api/pyproject.toml` = `0.1.0` (نسخهٔ canonical)؛ پکیج‌های وب `1.0.0` (private و بی‌اثر روی release) |
| تگ/Release | هیچ release نیست؛ فقط دو تگ تاریخی `docs-history-2026-10-22` و `pre-cleanup-2026-10-22` |
| PR باز | ۲۸ تا. مهم: #261 (آمادگی release و شواهد staging)، #225 (سخت‌سازی تطبیق مالی و بازیابی upstream bot)، #219 (مشخصات معماری/API). بقیه Dependabot (چند major: react, vite 8, eslint 10, node 25, redis 8, prometheus 3, lucide 1.x, cryptography 51) |
| ریپو | عمومی؛ ۱۶۸ برنچ ریموت؛ فایل `LICENSE` ندارد |
| مکانیزم انتشار | `release.yml`: با push تگ `vX.Y.Z` اجرا می‌شود، `scripts/check_release_version.py` تگ را با `pyproject.toml` تطبیق می‌دهد، سپس `get.sh`، `melorin.sh` و `SHA256SUMS` را منتشر می‌کند. `deploy.yml` فقط بعد از CI سبز روی `main` اجرا می‌شود |

## چک‌لیست پیشرفت

نسخهٔ پیش‌فرض `v0.1.0` است (همان `pyproject.toml`، README و PR #261). اگر مالک نسخهٔ دیگری خواست، `pyproject.toml` را بالا ببر و `python scripts/gen_api_client.py` و `python scripts/gen_docs.py` را دوباره بزن.

- [x] R0 — بررسی وضعیت سرور/ریپو، ساخت برنچ، این فایل
- [ ] R1 — **پایهٔ سبز:** همهٔ دروازه‌های `ci.yml` را روی برنچ محلی اجرا کن (backend، وب با Docker، `postgres-lane`، `web-e2e`) و نتیجه را همین‌جا بنویس
- [ ] R2 — **بازبینی کد (مسیرهای پرخطر اول):** پول/کیف پول/refund/reconciliation، احراز هویت و نشست، دسترسی نماینده و ادمین (ایزولیشن فروشگاه‌ها)، webhookها، backup/restore. منابع: `audit/FINAL-REPORT.md`، `audit/BUG-REGISTRY.md`، `audit/PRELAUNCH-ARCHITECTURE-REVIEW.fa.md`، `docs/21-ROADMAP-TECHNICAL-DEBT.md` (بخش‌های Audit items و Cannot be verified here)، `docs/audits/`. هر یافته: بازتولید، اصلاح در commit جدا، تست
- [ ] R3 — **امنیت پیش از عمومی‌شدن:** ریپو عمومی است. تاریخچهٔ git را با gitleaks (ایمیج Docker، پیکربندی `.gitleaks.toml`) اسکن کن؛ `.env.example` و پیش‌فرض‌ها (رمز/کلید/CORS/debug) را بررسی کن؛ `SECURITY.md` را با واقعیت تطبیق بده؛ `npm audit` و `pip-audit` را اجرا کن. یافتهٔ واقعی در تاریخچه یعنی «ایست» و اطلاع به مالک (چرخاندن کلید لازم است، نه فقط حذف فایل)
- [ ] R4 — **آخرین پنجرهٔ breaking change:** بعد از تگ، مایگریشن‌های Alembic و قرارداد API باید سازگار بمانند. همین حالا نام‌گذاری‌ها، مسیرهای API، متغیرهای محیطی و زنجیرهٔ مایگریشن (`0001`…`0004`) را مرور و اگر لازم است اصلاح کن (`alembic upgrade head` روی دیتابیس خالی، `alembic check`، downgrade تا baseline). تغییر قرارداد یعنی `gen_api_client.py` و `gen_docs.py` را دوباره بزن
- [ ] R5 — **PRهای باز:** #261 را وارد برنچ کن (rebase/cherry-pick) یا ببند؛ #225 و #219 را بخوان و تصمیم (ادغام/کنار گذاشتن) را با دلیل ثبت کن؛ Dependabot: patch/minor را گروهی روی همین برنچ اعمال و تست کن؛ major را فقط اگر همهٔ دروازه‌ها سبز ماند. هر PR Dependabot که دست نخورد، در گزارش بیاید
- [ ] R6 — **مستندات انتشار:** `CHANGELOG.md` (از «Unreleased» به نسخه و تاریخ)، README (حذف «Unreleased» و مثال نصب با تگ)، `docs/20-TESTING-QUALITY-RELEASE.md` (چک‌لیست release)، `TODO.md` (سرتیتر کهنه است: مربوط به `fix/report-implementation`؛ به‌روز کن یا موارد باز را به docs/21 ببر)، `python scripts/gen_docs.py` برای `STATUS.md`/`API.md`
- [ ] R7 — **مجوز (LICENSE):** ریپو عمومی است ولی `LICENSE` ندارد. انتخاب مجوز تصمیم مالک است؛ بپرس و بنویس. بدون مجوز، پیش‌فرض قانونی «همهٔ حقوق محفوظ» است
- [ ] R8 — **تمرین نصب تمیز:** از commit دقیق برنچ، روی پروژهٔ compose جدا و پورت‌های غیر ۸۰/۴۴۳ نصب کن (`scripts/install_verify.sh`، `make migration-smoke integration-smoke e2e-restore`). سناریوهای اصلی: ساخت پنل، محصول، خرید و تمدید با کارت‌به‌کارت، ورود تلگرام، لوگوی فروشگاه، backup و restore. بعد از تمرین، پروژهٔ آزمایشی را با `docker compose -p NAME down -v` پاک کن
- [ ] R9 — **گزارش و «go»:** PR از `release/v0.1.0-prep` به `main` باز کن، CI سبز شود، گزارش کوتاه فارسی بده (چه شد، چه ماند، تصمیم‌های مالک)، و منتظر «go» بمان
- [ ] R10 — **برش release (بعد از go):** merge، سپس `git tag -a vX.Y.Z` روی `main`، push تگ، تماشای `release.yml`، بررسی اینکه release سه فایل (`get.sh`، `melorin.sh`، `SHA256SUMS`) دارد و `sha256sum -c` پاس می‌شود، و `get.sh --ref vX.Y.Z` روی نصب آزمایشی کار می‌کند
- [ ] R11 — **بعد از انتشار (با تأیید مالک):** استک زنده را به تگ/`main` ببر (`melorin update` یا workflow)، `melorin doctor` بزن، ثبت در `var/ops-log.md`

## مشکلات باز / تصمیم‌های منتظر مالک

- secretهای SSH برای workflow `Deploy` (و در صورت نیاز `DEPLOY_IMAGE_REGISTRY`)؛ تا ست نشود Deploy قرمز می‌ماند و این مانع release نیست.
- انتخاب `LICENSE` (R7) و تأیید شمارهٔ نسخه (پیش‌فرض `0.1.0`).
- تأیید «go» برای merge، تگ و استقرار زنده.

## گزارش گام‌ها

(هر گام یک خط: تاریخ، چه شد، commit، دستور و نتیجهٔ تأیید)

- ۲۰۲۶-۱۲-۱۹ — R0: برنچ ساخته شد؛ این فایل نوشته شد. هنوز هیچ کد برنامه‌ای تغییر نکرده.
