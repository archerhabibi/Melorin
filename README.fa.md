# Melorin (ملورین)

[English](README.md)

پلتفرم فروش و مدیریت VPN: فروشگاه اصلی، فروشگاه نمایندگان، ربات‌های تلگرام، پنل ادمین و API مرکزی (FastAPI، PostgreSQL، Redis؛ فرانت React). معماری Modular Monolith. **نسخهٔ 0.5.0.**

## شروع سریع

پیش‌نیاز: Docker با Compose v2 (پروداکشن) یا Python 3.12 + Node 22 + PostgreSQL + Redis (توسعه).

پروداکشن (سرور تازهٔ Ubuntu 22.04+ / Debian 12+ با ۴ گیگ رم؛ با root یا با کاربر دارای sudo اجرا کنید: نصاب خودش sudo می‌خواهد). ابتدا رکورد A هر دو دامنه (فروشگاه و ادمین) را به آی‌پی سرور بدهید (نصاب آن‌ها را بررسی می‌کند)، سپس یک خط:

```bash
bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh)
```

این دستور جدیدترین **release** را نصب می‌کند (نه `main` متحرک)، پروژه را در `/opt/melorin` می‌گذارد، دستور `melorin` را می‌سازد و منو را باز می‌کند: گزینهٔ **1) Install** را بزنید. در پایان نصاب رمز یک‌بارمصرف ادمین و seed مربوط به TOTP را چاپ می‌کند؛ همان لحظه هر دو را ذخیره کنید. نصب بدون سؤال (اتوماسیون، cloud-init) و بررسی فقط‌خواندنی سرور:

```bash
export MAIN_BOT_TOKEN='123456:ABC...'   # اختیاری؛ توکن را هرگز روی خط فرمان نگذارید
bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh) \
  install --domain shop.example.com --admin-domain admin.example.com --email you@example.com --yes
bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh) doctor   # فقط بررسی: هیچ جزء ملورینی نصب نمی‌کند
```

نصب تکرارپذیر (برای پروداکشن پیشنهاد می‌شود): یک release مشخص را پین کنید و پیش از اجرا checksum آن را تأیید کنید؛ اگر تأیید شکست بخورد چیزی اجرا نمی‌شود. نخستین نسخه `v0.1.0` است؛ وقتی نسخهٔ جدیدتری آمد tag را عوض کنید:

```bash
TAG=v0.1.0; B=https://github.com/archerhabibi/Melorin/releases/download/$TAG; ( cd "$(mktemp -d)" && curl -fsSLO "$B/get.sh" -O "$B/SHA256SUMS" && sha256sum -c --ignore-missing SHA256SUMS && bash get.sh --ref "$TAG" )
```

برای پین‌کردن دقیق commit هم، `--commit <SHA کامل ۴۰ حرفی>` را اضافه کنید (برای `v0.1.0` برابر `651b3267bb899c2d19b3d38885bcf9c3f349f7ae` است). همهٔ پرچم‌ها (`install --yes`، `doctor`، `--external-proxy`، `--ref`، `--commit`): docs/18.

توسعه / از روی clone:

```bash
git clone https://github.com/archerhabibi/Melorin.git && cd Melorin
sudo bash melorin.sh install        # production install from a clone (docs/18)
# development
cd apps/api && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
alembic upgrade head && pytest -q
```

## انتقال به سرور جدید

```bash
# سرور قدیمی
melorin export                      # یک فایل رمزشده + کد انتقال (یک بار نشان داده می‌شود)
# سرور جدید (می‌تواند خالی باشد)، بعد از کپی فایل
bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh) move /root/melorin-transfer-XXXX.kit
```

بعد DNS را به سرور جدید ببرید و `melorin resume` را بزنید. فایل انتقال ندارید؟ `move root@OLD-SERVER` همه‌چیز را با SSH می‌آورد. جزئیات: [docs/18](docs/18-OPERATIONS-DEPLOYMENT-DR.md).

نصب کامل، استقرار، پشتیبان‌گیری و توسعهٔ محلی: [docs/18-OPERATIONS-DEPLOYMENT-DR.md](docs/18-OPERATIONS-DEPLOYMENT-DR.md). مهاجرت پایه: [docs/19-DATABASE-MIGRATIONS.md](docs/19-DATABASE-MIGRATIONS.md).

## نکات نصب

- سرور پیشنهادی: 4 GB RAM (بودجهٔ حافظهٔ compose برابر 3584 MiB). با پراکسی خارجی: `EXTERNAL_PROXY=true` و `127.0.0.1:18080`: `docker compose -f docker-compose.yml -f docker-compose.external.yml up -d --build`.
- مراحل دستی: `alembic upgrade head` سپس Admin bootstrap (ساخت اولین ادمین) و افزودن پنل‌ها/روش‌های پرداخت در Admin panel؛ ابزارهای اختیاری (S3، ورود Google/Telegram) در اسناد زیر.

- پایگاه داده: baseline مهاجرت (`0001_initial_baseline`) در دورهٔ پیش از انتشار درجا ویرایش می‌شد؛ دیتابیس توسعهٔ ساخته‌شده قبل از v0.1.0 را از نو و با `alembic upgrade head` روی پایگاه خالی بسازید. از v0.1.0 به بعد baseline دوباره ویرایش نمی‌شود و هر تغییر طرح، یک مایگریشن جدیدِ روبه‌جلو است.
- استرداد (Refund): استرداد درگاه یک گردش پایدار است (ثبت عملیات ← تماس با درگاه بدون قفل ← معکوس‌سازی دفتر کل). `refund_recovery_job` موارد نیمه‌کاره را ترمیم می‌کند و روش‌های بدون استرداد خودکار (کارت‌به‌کارت) به `manual_review` می‌روند. جزئیات: [docs/15](docs/15-PAYMENTS-WALLET-FINANCE.md).
- گیت کیفیت: `make guards`. `npm audit` برای وابستگی‌های runtime روی `high` و برای ابزار توسعه روی `critical` مسدودکننده است (ADR-R2 در [docs/06](docs/06-ARCHITECTURE-DECISIONS.md)). E2E مرورگر یک job اجباری CI است.

## مستندات

همهٔ اسناد مرجع دوزبانه‌اند (ابتدا فارسی، سپس انگلیسی). نقطهٔ شروع: [docs/00-DOCUMENTATION-INDEX.md](docs/00-DOCUMENTATION-INDEX.md).

- [Index / فهرست](docs/00-DOCUMENTATION-INDEX.md)
- [Product / محصول](docs/01-PRODUCT-OVERVIEW.md)
- [Architecture / معماری](docs/05-SYSTEM-ARCHITECTURE.md)
- [Admin UI / پنل ادمین](docs/09-ADMIN-UI-ARCHITECTURE.md)
- [API](docs/11-API-CONTRACTS.md)
- [Security / امنیت](docs/12-SECURITY-AUTHORIZATION.md)
- [Operations / عملیات](docs/18-OPERATIONS-DEPLOYMENT-DR.md)
- [Database / پایگاه داده](docs/19-DATABASE-MIGRATIONS.md)
- [Testing / تست](docs/20-TESTING-QUALITY-RELEASE.md)
- [Roadmap & debt / نقشه راه](docs/21-ROADMAP-TECHNICAL-DEBT.md)

فایل‌های `docs/STATUS.md` و `docs/API.md` تولیدشده‌اند (`make docs`).

## مشارکت

[CONTRIBUTING.md](CONTRIBUTING.md). نسخهٔ کامل قبلی README در [docs/01-PRODUCT-OVERVIEW.md](docs/01-PRODUCT-OVERVIEW.md) حفظ شده است.

## مجوز

اختصاصی و **با حفظ همهٔ حقوق** (متن کامل در [LICENSE](LICENSE)، متن انگلیسی معتبر است). کد برای خواندن عمومی است ولی متن‌باز نیست و خواندنش هیچ حقی برای استفاده، کپی، تغییر، میزبانی یا بازتوزیع نمی‌دهد. استفاده فقط با مجوز کتبی جداگانه از مالک ممکن است. وابستگی‌های شخص ثالث مجوز خودشان را دارند.
