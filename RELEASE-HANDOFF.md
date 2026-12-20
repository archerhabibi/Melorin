---
name: melorin-release
description: ادامهٔ کار بازبینی، اصلاح و انتشار نخستین release ملورین (Melorin) روی سرور از طریق MCP؛ هر گام کوچک روی برنچ release/v0.1.0-prep پوش می‌شود و در پایان تگ vX.Y.Z زده می‌شود. هر نفر یا هوش مصنوعی بعدی اول این فایل را کامل بخواند.
---

# HANDOFF — بازبینی و انتشار نخستین release ملورین

> برنچ: `release/v0.1.0-prep` (از `main`) · ریپو: `github.com/archerhabibi/Melorin` (عمومی تا انتشار؛ طبق گفتهٔ مالک بعداً کاملاً خصوصی می‌شود؛ نام قبلی `melorin-py` بود و آدرس قدیمی redirect می‌شود) · هدف: آماده‌سازی و انتشار نخستین release.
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
   **توجه:** چون `deploy.yml` بعد از هر CI سبز روی `main` خودکار اجرا می‌شود، merge به `main` خودش استک زنده را هم به‌روز می‌کند (backup، migrate، health-check، rollback خودکار). پس «go» برای merge یعنی «go» برای deploy هم؛ مایگریشن `0005_upstream_bot_ops` همان لحظه روی دیتابیس زنده اجرا می‌شود.
7. **تگ باید روی commit سبز CI باشد:** `release.yml` (از #225) می‌پرسد برای همان SHA یک run موفق از CI (push) هست. commitهایی که workflow `Changelog` با `GITHUB_TOKEN` به `main` می‌فرستد CI نمی‌خورند؛ تگ را روی merge commit سبز بزن، نه روی commit تغییرنامه.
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

## پرامپت تحویل (برای نفر / هوش مصنوعی بعدی)

این را عیناً به نفر یا هوش مصنوعی بعدی بده (ریپو در ۲۰۲۶-۱۲-۱۹ از `melorin-py` به `Melorin` تغییر نام داده است):

```
تو ادامه‌دهندهٔ آماده‌سازی و انتشار نخستین release پروژهٔ ملورین (github.com/archerhabibi/Melorin) هستی.
از طریق MCP به سرور وصلی (root، Docker نصب است). اول این را اجرا کن:
cd /opt/melorin-dev && . /root/.config/melorin/env.sh && git fetch --all --prune && git checkout release/v0.1.0-prep && git pull --ff-only && cat RELEASE-HANDOFF.md
بعد چک‌لیست R1 تا R11 را به ترتیب ادامه بده. هر گام کوچک را commit و push کن و چک‌لیست را به‌روز کن.
قواعد داخل فایل الزامی است.
```

اگر جایی (اسکریپت، یادداشت، حافظه) هنوز `melorin-py` دیده شد، به `Melorin` اصلاحش کن؛ استثنا: مستندات تاریخی زیر `audit/` و `docs/audits/` و نام پوشهٔ محلی `/root/melorin-py` در `scripts/harden_host.sh`.

## وضعیت در لحظهٔ شروع (۲۰۲۶-۱۲-۱۹)

| مورد | وضعیت |
|---|---|
| `main` | `c05ffc44` (merge PR #260، لوگوی فروشگاه). CI و Changelog روی آن سبز |
| استک زنده `/opt/melorin` | detached روی `c05ffc44` (`main`) از طریق Deploy دستی ۲۰۲۶-۱۲-۱۹ ۱۷:۴۷ UTC؛ ۱۲ کانتینر healthy، مایگریشن `0004_store_logos` اعمال شده. **`0005_upstream_bot_ops` (از #225) فقط با deploy بعد از release/merge اعمال می‌شود** |
| workflow `Deploy` | **درست شد (۲۰۲۶-۱۲-۱۹).** secretهای `DEPLOY_HOST`، `DEPLOY_USER`، `DEPLOY_SSH_KEY`، `DEPLOY_KNOWN_HOSTS` در GitHub ست‌اند (مقدارشان را هرگز چاپ نکن). کلید `github-actions-deploy` در `/root/.ssh/authorized_keys` با `restrict,command="/usr/local/sbin/melorin-deploy-gate.sh"` محدود است: فقط `true` و دقیقاً دستور deploy همان commit را رد می‌کند، نه شل. اجرای دستی run 50519410583 روی `c05ffc44` سبز شد. **از این پس هر CI سبزِ push روی `main` خودکار روی استک زنده deploy می‌کند.** اگر `DEPLOY_IMAGE_REGISTRY` روشن شود، allow-list اسکریپت gate باید برای `docker login` گسترش یابد |
| نسخه | `apps/api/pyproject.toml` = `0.1.0` (نسخهٔ canonical)؛ پکیج‌های وب `1.0.0` (private و بی‌اثر روی release) |
| تگ/Release | هیچ release نیست؛ فقط دو تگ تاریخی `docs-history-2026-10-22` و `pre-cleanup-2026-10-22` |
| PR باز | ۲۷ تا (بعد از #260). #225 و #261 در برنچ release ادغام شده‌اند (بسته‌شدنشان با merge همین برنچ به `main` خودکار است). #219 (مشخصات، ۴۵ فایل docs) فعلاً کنار است. Dependabot: هنوز دست نخورده (major‌ها: react, vite 8, eslint 10, node 25, redis py 8 و redis 8-alpine, prometheus 3, lucide 1.x, cryptography 51, ruff 0.17, actions setup-node/python 7) |
| ریپو | عمومی؛ ۱۶۸ برنچ ریموت؛ فایل `LICENSE` ندارد |
| مکانیزم انتشار | `release.yml`: با push تگ `vX.Y.Z` اجرا می‌شود، `scripts/check_release_version.py` تگ را با `pyproject.toml` تطبیق می‌دهد، سپس `get.sh`، `melorin.sh` و `SHA256SUMS` را منتشر می‌کند. `deploy.yml` فقط بعد از CI سبز روی `main` اجرا می‌شود |

## چک‌لیست پیشرفت

نسخهٔ پیش‌فرض `v0.1.0` است (همان `pyproject.toml`، README و PR #261). اگر مالک نسخهٔ دیگری خواست، `pyproject.toml` را بالا ببر و `python scripts/gen_api_client.py` و `python scripts/gen_docs.py` را دوباره بزن.

- [x] R0 — بررسی وضعیت سرور/ریپو، ساخت برنچ، این فایل
- [x] D0 — **Deploy درست شد** (secretها، کلید محدود، run دستی سبز). نتیجه در جدول بالا
- [x] R1 — **پایهٔ سبز:** همهٔ دروازه‌های `ci.yml` را روی برنچ محلی اجرا کن (backend، وب با Docker، `postgres-lane`، `web-e2e`) و نتیجه را همین‌جا بنویس *(نتیجه: CI روی `ac8db0d4` و `2895629e` کاملاً سبز؛ جزئیات در «گزارش گام‌ها»)*
- [~] R2 — **بازبینی کد (مسیرهای پرخطر اول):** *(مرور خودکار + بازبینی عمیق بخش اول انجام شد، بدون یافتهٔ تازه؛ بخش‌های نپوشیده در «گزارش گام‌ها» ۲۰۲۶-۱۲-۲۰ فهرست شده‌اند)* پول/کیف پول/refund/reconciliation، احراز هویت و نشست، دسترسی نماینده و ادمین (ایزولیشن فروشگاه‌ها)، webhookها، backup/restore. منابع: `audit/FINAL-REPORT.md`، `audit/BUG-REGISTRY.md`، `audit/PRELAUNCH-ARCHITECTURE-REVIEW.fa.md`، `docs/21-ROADMAP-TECHNICAL-DEBT.md` (بخش‌های Audit items و Cannot be verified here)، `docs/audits/`. هر یافته: بازتولید، اصلاح در commit جدا، تست
- [x] R3 — **امنیت پیش از عمومی‌شدن** *(انجام شد؛ جزئیات در «گزارش گام‌ها»؛ یک مورد باز برای مالک: روشن‌بودن Private vulnerability reporting)*: ریپو عمومی است. تاریخچهٔ git را با gitleaks (ایمیج Docker، پیکربندی `.gitleaks.toml`) اسکن کن؛ `.env.example` و پیش‌فرض‌ها (رمز/کلید/CORS/debug) را بررسی کن؛ `SECURITY.md` را با واقعیت تطبیق بده؛ `npm audit` و `pip-audit` را اجرا کن. یافتهٔ واقعی در تاریخچه یعنی «ایست» و اطلاع به مالک (چرخاندن کلید لازم است، نه فقط حذف فایل)
- [~] R4 — **آخرین پنجرهٔ breaking change:** بعد از تگ، مایگریشن‌های Alembic و قرارداد API باید سازگار بمانند. همین حالا نام‌گذاری‌ها، مسیرهای API، متغیرهای محیطی و زنجیرهٔ مایگریشن (`0001`…`0004`) را مرور و اگر لازم است اصلاح کن (`alembic upgrade head` روی دیتابیس خالی، `alembic check`، downgrade تا baseline). تغییر قرارداد یعنی `gen_api_client.py` و `gen_docs.py` را دوباره بزن
- [~] R5 — **PRهای باز** *(#225 و #261 ادغام شدند؛ #219 فعلاً کنار؛ Dependabot: #149 و #103 اعمال شدند؛ بقیه عمداً دست‌نخورده)*: #261 را وارد برنچ کن (rebase/cherry-pick) یا ببند؛ #225 و #219 را بخوان و تصمیم (ادغام/کنار گذاشتن) را با دلیل ثبت کن؛ Dependabot: patch/minor را گروهی روی همین برنچ اعمال و تست کن؛ major را فقط اگر همهٔ دروازه‌ها سبز ماند. هر PR Dependabot که دست نخورد، در گزارش بیاید
- [~] R6 — **مستندات انتشار:** `CHANGELOG.md` (از «Unreleased» به نسخه و تاریخ)، README (حذف «Unreleased» و مثال نصب با تگ)، `docs/20-TESTING-QUALITY-RELEASE.md` (چک‌لیست release)، `TODO.md` (سرتیتر کهنه است: مربوط به `fix/report-implementation`؛ به‌روز کن یا موارد باز را به docs/21 ببر)، `python scripts/gen_docs.py` برای `STATUS.md`/`API.md`
- [x] R7 — **مجوز (LICENSE):** *(نهایی شد: دارندهٔ حق `archerhabibi`؛ مجوز اختصاصی «همهٔ حقوق محفوظ»؛ ریپو بعد از انتشار کاملاً خصوصی می‌شود؛ پیامد توزیع در «تصمیم‌های منتظر مالک»)*  ریپو عمومی است ولی `LICENSE` ندارد. انتخاب مجوز تصمیم مالک است؛ بپرس و بنویس. بدون مجوز، پیش‌فرض قانونی «همهٔ حقوق محفوظ» است
- [ ] R8 — **تمرین نصب تمیز:** از commit دقیق برنچ، روی پروژهٔ compose جدا و پورت‌های غیر ۸۰/۴۴۳ نصب کن (`scripts/install_verify.sh`، `make migration-smoke integration-smoke e2e-restore`). سناریوهای اصلی: ساخت پنل، محصول، خرید و تمدید با کارت‌به‌کارت، ورود تلگرام، لوگوی فروشگاه، backup و restore. بعد از تمرین، پروژهٔ آزمایشی را با `docker compose -p NAME down -v` پاک کن
- [ ] R9 — **گزارش و «go»:** PR از `release/v0.1.0-prep` به `main` باز کن، CI سبز شود، گزارش کوتاه فارسی بده (چه شد، چه ماند، تصمیم‌های مالک)، و منتظر «go» بمان
- [ ] R10 — **برش release (بعد از go):** merge، سپس `git tag -a vX.Y.Z` روی `main`، push تگ، تماشای `release.yml`، بررسی اینکه release سه فایل (`get.sh`، `melorin.sh`، `SHA256SUMS`) دارد و `sha256sum -c` پاس می‌شود، و `get.sh --ref vX.Y.Z` روی نصب آزمایشی کار می‌کند
- [ ] R11 — **بعد از انتشار (با تأیید مالک):** استک زنده را به تگ/`main` ببر (`melorin update` یا workflow)، `melorin doctor` بزن، ثبت در `var/ops-log.md`

## مشکلات باز / تصمیم‌های منتظر مالک

مالک باید این‌ها را تأیید یا تصمیم بگیرد (بیشترشان از ارزیابی #261 است):

- **GitHub Token افشاشده** در مکالمهٔ قبلی: لغو آن را مالک تأیید کند. توکن فعلی روی سرور (`/root/.config/melorin/gh_token`) فقط برای push این برنچ است؛ بعد از release بچرخانده شود.
- **Endpoint عمومی MCP (X-01)** *(بررسی‌شده ۲۰۲۶-۱۲-۱۹)*: سرور MCP این میزبان «Server MCP Manager» (`github.com/archerhabibi/MCP`، برنچ `add-installer`) است؛ ریپوی دومِ مالک (`ubuntu-mcp-oneclick`) فقط‌خواندنی و بدون شل است و اینجا استفاده نمی‌شود. روی این میزبان دیدم: `server-mcp` و `server-mcp-tunnel` فعال‌اند؛ برنامه فقط روی `127.0.0.1:8008` گوش می‌دهد (دسترسی فقط از Cloudflare Tunnel، نه از پورت‌های ۸۰/۴۴۳ که دست Caddy است)؛ `server.env` و `tunnel.env` مجوز `0600 root` دارند و `audit.jsonl` موجود است. طبق README احراز هویت یک توکن مخفی (حداقل ۴۰ نویسه) در مسیر URL با مقایسهٔ ثابت‌زمان است؛ محتوای فایل‌های توکن را نخواندم. **ریسک باقی‌مانده:** هر کس آدرس کانکتور را داشته باشد root دارد (توکن در URL است، نه هدر)، و وجود لایهٔ دوم (Cloudflare Access یا محدودیت IP) از این سرور قابل راستی‌آزمایی نیست. تصمیم مالک: افزودن Cloudflare Access روی هاست‌نیم و چرخاندن توکن بعد از release.
- **تاریخچهٔ git (R-02):** شناسه‌های عملیاتی قدیمی در تاریخچه ثبت شده‌اند؛ تصمیم دربارهٔ بازنویسی تاریخچه با مالک است (force-push ممنوع تا تأیید). gitleaks سِرّ واقعی پیدا نکرد.
- **LICENSE (تصمیم مالک، ۲۰۲۶-۱۲-۱۹):** دارندهٔ حق `archerhabibi`؛ مجوز اختصاصی «همهٔ حقوق محفوظ»؛ ریپو بعد از انتشار **کاملاً خصوصی** می‌شود. **پیامد توزیع:** با ریپوی خصوصی، `get.sh`/`melorin.sh` از `raw.githubusercontent.com` و فایل‌های release بدون توکن برای کاربران ناشناس دانلود نمی‌شوند و Actions/branch protection سقف‌های پلن را دارند. قبل از خصوصی‌کردن کانال توزیع تصمیم گرفته شود (مثلاً ریپوی عمومی جدا فقط برای release، یا توزیع با توکن/لینک امضاشده). تا آن موقع ریپو را خصوصی نکن.
- **Staging/محیط:** `MELORIN_ENV=production` روی میزبانی با برچسب Staging ثبت شده؛ نقش واقعی محیط روشن شود.
- **پرداخت/Providerها:** دامنهٔ Providerهای نسخهٔ اول و آزمون واقعی/Sandbox (زرین‌پال) مشخص شود.
- **Backup/عملیات:** آزمون off-site/S3، بازیابی روی میزبان جدا و ارسال موفق Alert هنوز اثبات نشده.
- **Branch protection:** Required Checks (`quality`, `postgres-lane`, `web-e2e`) تأیید شود.
- **ریپو rename:** انجام شد (۲۰۲۶-۱۲-۱۹) به `archerhabibi/Melorin`. هرگز ریپوی دیگری با نام `melorin-py` نساز (redirect می‌شکند).
- تأیید شمارهٔ نسخه (پیش‌فرض `0.1.0`) و «go» برای merge، تگ و استقرار زنده.

- **SECURITY.md و گزارش آسیب‌پذیری:** متن می‌گوید گزارش از مسیر Security → Advisories → Report a vulnerability انجام شود. روشن‌بودن این قابلیت در GitHub از این سرور راستی‌آزمایی نشد (نیاز به توکن با دسترسی ادمین؛ توکن فعلی فقط برای push این برنچ مجاز شده). مالک در Settings → Code security تأیید کند. با خصوصی‌شدن ریپو، در دسترس‌بودن این قابلیت به پلن وابسته است.

## گزارش گام‌ها

(هر گام یک خط: تاریخ، چه شد، commit، دستور و نتیجهٔ تأیید)

- ۲۰۲۶-۱۲-۱۹ — R0: برنچ ساخته شد؛ این فایل نوشته شد. هنوز هیچ کد برنامه‌ای تغییر نکرده.
- ۲۰۲۶-۱۲-۱۹ — D0: Deploy درست شد (جلسهٔ قبلی). تأییدشده در این جلسه: secretهای GitHub (فقط نام‌ها)، کلید محدود در `authorized_keys`، `/usr/local/sbin/melorin-deploy-gate.sh`، run 50519410583 موفق روی `c05ffc44`، ۱۲ کانتینر healthy.
- ۲۰۲۶-۱۲-۱۹ — R5/R4: #225 (`audit/financial-reliability-hardening`) ادغام شد، commit `d59e6206`. مایگریشن آن از `0002` به `0005_upstream_bot_ops` (down_revision `0004_store_logos`) تغییر شماره یافت؛ `release.yml` هم pin جدید checkout و هم گیت «CI سبز روی همین SHA» را دارد. `ruff check apps/api`، `ruff format --check` سبز.
- ۲۰۲۶-۱۲-۱۹ — R3: `gitleaks git --log-opts=--all` روی ۱۶۲۳ commit: ۵ مورد، همه false positive؛ commit `69a08463` (`.gitleaksignore`).
- ۲۰۲۶-۱۲-۱۹ — R7: `LICENSE` اختصاصی + متادیتا + بخش License در READMEها، commit `07a3ab71`.
- ۲۰۲۶-۱۲-۱۹ — rename: لینک‌های نصب‌کننده و docs به `archerhabibi/Melorin`، commit `3bcd03a3` (خود rename در GitHub در گام بعدی انجام شد).
- ۲۰۲۶-۱۲-۱۹ — باگ ops: `scripts/ops_watch.sh` هر ۵ دقیقه «new container» ثبت می‌کرد (کانتینرهای یک‌بارمصرف بدون healthcheck)؛ رفع شد، commit `6cc8f2a7`. ورودی‌های نویز قبلی در `/opt/melorin/var/ops-log.md` (۱۷:۵۰ تا ۱۸:۲۰ UTC) خودشان ماندند؛ پاک نشد.
- ۲۰۲۶-۱۲-۱۹ — R5: #261 ادغام شد، commit `2eb845e4`؛ #219 عمداً کنار گذاشته شد.
- ۲۰۲۶-۱۲-۱۹ — R1 در جریان: `pytest -n 2 -m "not integration"` با Postgres واقعی روی `d59e6206`؛ لاگ `/root/release-runs/r1-backend.log` (درصد پیشرفت را از `tail` همان لاگ بخوان؛ سرور کند است و کل اجرا بیش از یک ساعت می‌شود). نتیجه اینجا ثبت می‌شود.
- ۲۰۲۶-۱۲-۱۹ — rename انجام شد: `archerhabibi/melorin-py` → `archerhabibi/Melorin` با API (PATCH). تأیید: نام جدید resolve می‌شود، `git ls-remote` روی آدرس قدیمی همان `main` را می‌دهد، secretهای Deploy (چهار نام) و branch protection `main` سالم‌اند، هیچ run فعالی نبود. `remote origin` در `/opt/melorin-dev` به آدرس جدید رفت. `/opt/melorin` (استک زنده) عمداً دست نخورد؛ remote آن در R11 اصلاح شود (redirect تا آن موقع کار می‌کند). `melorin-deploy-gate.sh` نام ریپو را هاردکد ندارد.
- ۲۰۲۶-۱۲-۱۹ — R7 نهایی: دارندهٔ حق `archerhabibi` در `LICENSE`.
- ۲۰۲۶-۱۲-۱۹ — R1 (یافتهٔ CI): CI روی هر commit برنچ بعد از ادغام #225 قرمز بود؛ تنها علت یک تست: `tests/contracts/test_code_hygiene.py::test_broad_except_exception_count_only_ratchets_down` (۱۰۷ در برابر سقف ۱۰۴). سه `except Exception` تازه در `upstream_bot/state.py` (journal پایدار) بودند؛ به `except (SQLAlchemyError, OSError)` محدود شدند (سقف بالا نرفت). تست‌های hygiene + upstream_bot محلی: ۹۱ پاس، ۳ skip (نیاز به `MELORIN_REDIS_URL`). `ruff check/format` تمیز. لاگ‌های CI قبلی: `/root/release-runs/ci-*.log`. توجه: اجرای کامل بک‌اند روی `/opt/melorin-dev` (commit `d59e6206`) همین یک شکست را در پایان خواهد داشت؛ بعد از pull فقط همان تست و CI را دوباره بزن.
- ۲۰۲۶-۱۲-۱۹ — R1 (CI دور دوم، run `50527218982`): `web-e2e` و `postgres-lane` سبز. `quality-suite` در گام `pytest -m integration` شکست خورد: ۱۲ تست backup/restore با «relation orders does not exist» چون مایگریشن `0005_upstream_bot_ops` ستون به `orders` اضافه می‌کند ولی seed تست (`tests/postgres/_backup_env.py`) جدول `orders` نداشت (همان الگوی 0002..0004). رفع: `create table orders (id uuid primary key);` به seed اضافه شد و شمار جدول‌ها در `test_backup_drill_postgres.py` از ۶ به ۷ رفت. محلی با Postgres واقعی: کل `-m integration` ۶۴ پاس/۶ skip، سه فایل restore ۲۳ پاس، drill ۷ پاس. **توجه:** گام‌های بعد از integration در آن run اجرا نشدند (skip بعد از شکست): telegram tests، compose، docker build، npm audit/lint/typecheck/test/build، bundle budget، migration smoke؛ نتیجهٔ آن‌ها از CI دور سوم می‌آید. اجرای کامل بک‌اند محلی روی `d59e6206`: ۳۹۱۷ پاس و فقط همان شکست hygiene که با `8b52e962` رفع شده.
- ۲۰۲۶-۱۲-۱۹ — R4 (بخش مایگریشن): روی Postgres واقعی (`mig-pg`) و دیتابیس خالی: `alembic upgrade head` تا `0005_upstream_bot_ops`، یک head، `alembic check` بدون drift، `downgrade 0001_initial_baseline` و دوباره `upgrade head` همه موفق. مرور نام‌گذاری مسیرهای API و متغیرهای محیطی هنوز مانده.
- ۲۰۲۶-۱۲-۱۹ — R5 (تریاژ، ۲۲ PR Dependabot از ۲۷ PR باز؛ نظر: بسته‌های major فعلاً نه): پیشنهاد اعمال روی برنچ فقط **#149** (`python-multipart` 0.0.32→0.0.34) و **#103** (`tzdata` 2025.2→2026.6، فقط دادهٔ منطقهٔ زمانی). **#252** (گروه ۱۷ بستهٔ پایتون: fastapi 0.143→0.168، uvicorn 0.34→0.57، sqlalchemy 2.0→2.1، pydantic 2.10→2.14، alembic 1.14→1.20، …) و **#248** (react/@types/react) به‌خاطر حجم و ریسک بعد از release در یک چرخهٔ جدا. major (نادیده تا بعد از release): eslint/@eslint/js 9→10 (#105 #106 #159)، vite 7→8 (#246 #251)، @vitejs/plugin-react 5→6 (#115)، lucide-react 0.468→1.77 (#156)، node 22→25 (#239 #241؛ 25 LTS نیست)، redis-py 5→8 (#255)، cryptography 50→51 (#256؛ فقط اگر pip-audit بخواهد)، httpx 0.28→0.29 (#223 #224 #253)، ruff 0.9→0.17 (#254)، actions/setup-python 5→7 و setup-node 4→7 (#155 #236)، ایمیج‌ها prometheus 2→3 (#235)، alertmanager 0.27→0.35 (#234)، redis 7→8 (#238). تکراری‌ها: #105/#106، #223/#224/#253، #239/#241، #246/#251. بقیه: #65 (changelog خودکار، فقط `docs/CHANGE_LOG.md`) و #219 (مشخصات docs) بعد از release؛ #225 خودش بعد از merge برنچ release به `main` merged می‌شود.
- ۲۰۲۶-۱۲-۱۹ — Branch protection (تأیید با API): `main` فقط check الزامی `quality` دارد که همهٔ lane‌ها (`quality-suite`, `postgres-lane`, `web-e2e`) را الزامی می‌کند؛ `enforce_admins` روشن، force-push و حذف ممنوع، review الزامی ۰ (مالک تنها). این مورد از «مشکلات باز» بسته می‌شود.
- ۲۰۲۶-۱۲-۱۹ — R6 (بخش اول): `CHANGELOG.md` (بخش `[0.1.0] - 2026-12-19`، تاریخ در R9 با روز تگ هماهنگ شود؛ ۵ بخش `[Unreleased]` به ورودی‌های تاریخ‌دار زیر آن رفت و خط یتیم api-client جابه‌جا شد)، `README.md`/`README.fa.md` (نسخه، مثال `TAG=v0.1.0`، یادداشت baseline)، `SECURITY.md` (سیاست نسخه‌های پشتیبانی)، `TODO.md` (سرتیتر کهنه). گاردهای `gen_docs --check`، `check_release_matrix`، `check_quality_config`، `check_ops_p0`، `check_g001_g010`، `check_frontend_contracts` و ۱۴ تست مرتبط سبز. مانده: `docs/20-TESTING-QUALITY-RELEASE.md` (بخش «ارزیابی فعلی انتشار» هنوز می‌گوید Deploy شکست خورده و انتشار به تعویق افتاده؛ بعد از CI سبز نهایی به‌روز شود) و `STATUS.md`/`API.md` اگر لازم شد.
- ۲۰۲۶-۱۲-۱۹ — R1 (نتیجه): CI دور سوم، run `50533654456` روی `ac8db0d4`: `postgres-lane`، `quality-suite`، `web-e2e` و `quality` همه success. دور چهارم، run `50534355051` روی `2895629e` (فقط docs): هر چهار job success. دروازه‌های وب (lint/typecheck/test/build) را CI اجرا کرد؛ در این جلسه جدا با Docker محلی اجرا نشد. هر commit بعدی باید دوباره CI سبز بگیرد (R9).
- ۲۰۲۶-۱۲-۱۹ — R3 (audit وابستگی‌ها): `pip-audit` در ایمیج `python:3.12-slim-bookworm` (همان pin Dockerfile) با `-r apps/api/requirements.txt` و `requirements-dev.txt` و `--no-deps`: «No known vulnerabilities found» برای هر دو. `npm audit --package-lock-only` روی admin-web و store-web، هم کامل و هم `--omit=dev`: «found 0 vulnerabilities» در هر چهار اجرا. نکته: هر دو فایل requirements با هش قفل شده‌اند (۱۳۰۰ و ۱۹۱۲ خط `--hash=`، خروجی pip-compile)؛ هشدار pip-audit دربارهٔ هش، عمومی است و به این پروژه مربوط نیست. لاگ: `/root/release-runs/r3-audit.log`. ایمیج `node:22-alpine` (با tag، نه digest) فقط برای audit روی هاست pull شد.
- ۲۰۲۶-۱۲-۱۹ — R3 (پیش‌فرض‌های `.env.example`): همهٔ مقادیر `MELORIN_*` همان فایل را به قواعد `_NON_DEV_RULES`/`_HOSTED_RULES` دادم؛ فقط کلید Fernet و `BOT_SERVICE_SECRET` رد می‌شدند. placeholderهای JWT secret (۳۳ نویسه)، توکن metrics (۳۳) و health (۳۲)، رمز دیتابیس و رمز ادمین بوت‌استرپ (۳۵) از گارد طول رد می‌شدند، یعنی کپی‌کردن فایل با اصلاح همان دو مقدار، سرویس را با JWT secret عمومی بالا می‌آورد. رفع، commit `0419abb3`: هر مقدار دارای نشانهٔ قالب (`replace-`، `change-me`، `changeme`، `dev-insecure`، `generate-with`) ضعیف حساب می‌شود (`is_placeholder_value` در `core/config.py`؛ در قاعدهٔ DB، قاعدهٔ رانرها و `cli.py bootstrap` هم). تست: ۱۴۶ پاس (قواعد config با تست drift روی مقادیر واقعی `.env.example`، cli/bootstrap، hygiene، install/migration regressions)؛ `ruff check/format` تمیز. `scripts/e2e_backup_restore.sh` همهٔ این مقادیر را تصادفی می‌کند، پس اثری نمی‌گیرد.
- ۲۰۲۶-۱۲-۱۹ — R3 (سازگاری با استک زنده، فقط شمارش بدون چاپ مقدار): در `/opt/melorin/.env` مقادیر JWT/BOT_SERVICE/MAIN_BOT/RESELLER_BOT/METRICS/HEALTH/DATABASE_URL همه ≥۳۲ نویسه‌اند و هیچ‌کدام نشانهٔ قالب ندارند؛ `BOOTSTRAP_ADMIN_PASSWORD` در `.env` زنده تنظیم نیست. پس deploy همین گارد بعد از merge شکست نمی‌خورد.
- ۲۰۲۶-۱۲-۱۹ — R3 (`SECURITY.md`): متن با واقعیت ریپو سازگار است، به‌جز راستی‌آزمایی‌نشدن Private vulnerability reporting (بخش «مشکلات باز»). R3 بسته شد: یافتهٔ واقعیِ سِرّ در تاریخچه نبود، پس «ایست» لازم نشد.
- ۲۰۲۶-۱۲-۱۹ — R2 (مرور خودکار، ناقص): در `apps/api/melorin` گشتم: `verify=False`/`CERT_NONE`/`check_hostname=False` نبود؛ `shell=True`، `pickle`، `yaml.load`، `os.system` نبود (`eval` فقط اسکریپت Lua رِدیس است)؛ `random` فقط در `adapters/mock.py` (mock در hosted ممنوع است)؛ SQL رشته‌ای فقط در `backup/restore.py` با `_quote` درست (`"` دوبل می‌شود) و نام دیتابیس از config. `/metrics`، `/health` تفصیلی و `worker/metrics_server.py` با `safe_equal` محافظت شده‌اند، و `core/channel.py`، `domain/webhook.py` و `pasarguard/events.py` از `hmac.compare_digest` استفاده می‌کنند. یافتهٔ تازه‌ای نبود. این مرور جایگزین بازبینی عمیق پول/کیف پول، auth، ایزولیشن فروشگاه‌ها و webhookها نیست و آن‌ها هنوز انجام نشده‌اند.
- ۲۰۲۶-۱۲-۱۹ — CI: runهای `50536227152` (`0419abb3`) و `50536441382` (`d08bd46f`) هر چهار job success. `docs/20-TESTING-QUALITY-RELEASE.md` بازنویسی شد (commit `aa788e37`؛ گاردهای `check_*` و `gen_docs --check` قبل از commit پاس شدند).
- ۲۰۲۶-۱۲-۲۰ — R5 (وابستگی‌ها): `python-multipart` 0.0.32→0.0.34 (#149) و `tzdata` 2025.2→2026.6 (#103) روی همین برنچ، با روال رسمی `scripts/lock_requirements.sh` (`uv` در venv جدا `/tmp/uvenv`)، نه با commit خود Dependabot: شاخهٔ #149 قفل را پهن‌تر بازنویسی می‌کرد و شاخهٔ #103 فقط `.in`/`pyproject` را عوض می‌کرد و `requirements.txt` را قدیمی می‌گذاشت. تأیید: `lock_requirements.sh --check` قبل از تغییر و بعد از آن «lock files are current»؛ مقایسهٔ برنامه‌نویسی‌شدهٔ `(نام، نسخه، هش‌ها)` قبل/بعد: ۴۹ بستهٔ `requirements.txt` و ۷۳ بستهٔ `requirements-dev.txt`، فقط همین دو بسته فرق دارند (هرکدام ۲ هش)؛ lockهای تلگرام تغییری نکردند. نویز کامنتی: diff `requirements.txt` حدود ۱۶۰ خط است ولی فقط کامنت‌های `# via` است؛ lock قبلی بازماندهٔ یک compile دستی با `-c /tmp/constraints.txt` داشت و روال رسمی آن را تمیز می‌کند (تعداد خطوط `--hash=` هر دو سو ۱۳۰۰). تست محلی با همین دو نسخه در `.venv`: ۱۷۷ پاس (آپلود/multipart و رسید/OCR/پیامک بانکی/کیف پول/گزارش‌ها/ادمین‌ops و گاردهای release/quality/install)؛ لاگ `/root/release-runs/r5-deps-tests.log`. تأیید کامل با CI روی همین commit. همچنان دست‌نخورده (عمداً): #252 (گروه ۱۷ بستهٔ پایتون)، #248 و همهٔ major‌ها (فهرست در ورودی تریاژ بالا).
- ۲۰۲۶-۱۲-۲۰ — R2 (بازبینی عمیق، بخش اول؛ فقط خواندن کد، بازتولید پویا نشد، پس commit کدی ندارد): **پوشش‌داده‌شده:** `wallet/service.py` (کلید idempotency، ترتیب ثابت قفل V-29، reversal یک‌بار DB-003، `ledger_audit`)، `orders/service/payment.py` و `refund.py`، `payments/service.py` (`mark_succeeded`، `finalize_refund`/`refund_payment` سه‌مرحله‌ای، `handle_callback`) با `zarinpal.verify_callback`، شارژ دستی نماینده (`reseller/routes/customers.py`)، توکن webhook پیامک بانکی (`bank_sms/authentication.py` + route)، کلید API نمایندگان (`core/channel.api_channel`، `reseller/api_keys.py`)، دانلود بک‌آپ با ticket امضاشده، `internal/identity/telegram/status`، `core/deps.auth_session`. روش پوشش route عمومی: فهرست ۵۵ عملیات بدون `security` در OpenAPI از خود اپ (نه از روی grep) و بازبینی دستی پنج مورد حساس‌تر؛ نامزدهای IDOR (تیکت، ابزار VPN) با ردیابی تا بررسی مالکیت. **نتیجه:** یافتهٔ تازه‌ای نبود. مشاهدهٔ کوچک (نه باگ تأییدشده، بازتولید نشد): `reseller/api_keys.rotate` برای کلیدِ `disabled` هم کلید جدیدِ `active` می‌سازد (status ثابت است)؛ اگر قصد طراحی این نیست، مالک تصمیم بگیرد. **نپوشیده‌ها (هنوز باز):** ledgerهای referral و loyalty، consolidation حساب‌ها، provisional credit، panelops/reconciliation، مسیرهای ادمین (جز دانلود بک‌آپ)، فرانت‌اند، کد adapterهای پنل. این بخش‌ها «بازبینی‌شده» حساب نمی‌شوند؛ تضمین آن‌ها فقط همان تست‌های موجود CI است (ماتریس authz روی همهٔ عملیات bearer، `test_store_isolation`).
- ۲۰۲۶-۱۲-۲۰ — R8 (در جریان، بخش e2e بک‌آپ/ریستور): commit `e2db4b91` (حالت `E2E_EXTERNAL_PROXY=1` برای اجرای e2e کنار استک زنده) از جلسهٔ قبل بود و در این فایل ثبت نشده بود. اجرای کامل `E2E_FULL=1 E2E_EXTERNAL_PROXY=1 COMPOSE_PARALLEL_LIMIT=1` روی `e2db4b91` + اصلاح زیر: «E2E FULL OK» (backup→damage→restore؛ `--keep-previous` با `--commit` و با `--rollback`؛ بستهٔ خراب و بستهٔ امضاشده با کلید بیگانه رد شد و چیزی تغییر نکرد؛ ریستور روی «سرور جدید» با کلیدهای age/امضا و MELORIN_ENCRYPTION_KEY/JWT_SECRET دیگر). بعد از اجرا هیچ کانتینر/volume/network/دایرکتوری tmp آزمایشی نماند و ۱۲ کانتینر استک زنده دست‌نخورده و healthy ماندند. لاگ: `/root/release-runs/r8-e2e-restore-full.log`. اجرای قبلی همین گام شکست خورده بود (`FAIL: --keep-previous: the restore is not reported as pending (swapped)`)، روی `restore --status | grep -q` زیر `pipefail`؛ **علت اثبات نشد**: فرضیه SIGPIPE است (grep -q زود می‌بندد)، ولی probe جداگانه همان شکل قدیمی را در اجرای بعدی بدون شکست رد کرد (`PIPESTATUS=0 0`)، یعنی بازتولید نشد. اصلاح (خروجی `--status` اول در متغیر گرفته می‌شود و در شکست همان متن چاپ می‌شود) در هر دو حالت بی‌ضرر است و commit شد؛ اگر این گام دوباره شکست خورد، متن چاپ‌شده علت واقعی را نشان می‌دهد. اسکریپت موقت diag به `/root/release-runs/e2e_backup_restore.diag.sh` رفت (commit نشد). **مانده در R8:** همین e2e روی commit نهایی (وابستگی‌ها بعد از آن اجرا عوض شدند)، `scripts/install_verify.sh`، `make migration-smoke integration-smoke` و سناریوهای اصلی.
