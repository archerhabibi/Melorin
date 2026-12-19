# سند معماری سیستم ملورین

> **پایه‌ی کد:** `main` در کامیت `d35107cf` · **وضعیت سند:** نسخه‌ی ۱ · **زبان:** فارسی (نام کد و مسیرها انگلیسی)
> **قالب:** برچسب‌های `[IMPL]` `[PART]` `[TARGET]` `[OPEN]` و شناسه‌ها طبق [`README.md`](README.md) این پوشه.
> **مخاطب:** معمار، توسعه‌دهنده‌ی جدید، مسئول استقرار و بازبین امنیتی.

این سند می‌گوید ملورین **از چه ساخته شده، اجزا چطور به هم وصل‌اند، مرزها کجاست و چرا** — همه‌ی ادعاها با مسیر فایل ثبت شده‌اند. جزئیات هر ماژول در `modules/NN-*.md` است؛ این سند فقط ساختار کلان و قراردادهای مشترک را شرح می‌دهد.

---

## ۱. هدف و دامنه

ملورین یک **پلتفرم فروش و مدیریت VPN** است: یک فروشگاه اصلی (`Store.kind == "main"`)، چند فروشگاه نمایندگی (`"reseller"`)، ربات‌های تلگرام، پنل ادمین، وب‌سایت مشتری و یک API مرکزی. مطابق `README.md` پروژه **منتشر نشده** و کاربر ندارد؛ بنابراین هر تغییر شکستن‌پذیر در معماری مجاز است و در بخش [۱۳](#۱۳-شکاف‌ها-و-معماری-هدف) پیشنهاد شده است.

**تصمیم بنیادین:** ملورین یک **Modular Monolith** است (نه میکروسرویس). یک کدبیس Python (`apps/api/melorin`) در سه نقش اجرا می‌شود — HTTP API، Worker، Backup — و روی یک PostgreSQL مشترک کار می‌کنند. ربات‌ها و front‌endها فرایندهای جدا هستند که **فقط از طریق HTTP API** با هسته حرف می‌زنند.

---

## ۲. نمای کلان (Context و Containers)

```mermaid
flowchart LR
    subgraph actors["بازیگران"]
        C["مشتری (وب / ربات)"]
        R["نماینده (Reseller)"]
        A["ادمین پلتفرم"]
        X["سیستم بیرونی\n(API key نماینده)"]
    end

    subgraph edge["لبه"]
        CADDY["Caddy / پراکسی بیرونی\nTLS + مسیریابی بر اساس Host"]
    end

    subgraph clients["کلاینت‌ها"]
        SW["store-web\n(React + nginx)"]
        AW["admin-web\n(React + nginx)"]
        TM["telegram-main\n(ربات اصلی)"]
        TR["telegram-reseller\n(ناظر ربات‌های نمایندگان)"]
    end

    subgraph core["هسته (یک ایمیج api)"]
        API["api\nFastAPI/uvicorn"]
        WRK["worker\nARQ cron + poll_tick"]
        BKP["backup\nجاب‌های پشتیبان"]
    end

    PG[("PostgreSQL 16")]
    RD[("Redis 7\nrate-limit، قفل جاب،\nضربان worker")]

    subgraph ext["سرویس‌های بیرونی"]
        PNL["پنل‌های VPN\n(PasarGuard و …)"]
        GW["درگاه‌های پرداخت"]
        TG["Telegram Bot API"]
        OCR["OCR رسید\n(vision / tesseract)"]
        SMTP["SMTP"]
        S3["S3 / مقصد آف‌سایت"]
    end

    PROM["Prometheus + Alertmanager"]

    C --> CADDY
    R --> CADDY
    A --> CADDY
    X --> CADDY
    CADDY --> SW
    CADDY --> AW
    CADDY --> API
    SW --> API
    AW --> API
    TM --> API
    TR --> API
    TM --> TG
    TR --> TG
    API --> PG
    API --> RD
    WRK --> PG
    WRK --> RD
    BKP --> PG
    BKP --> S3
    WRK --> PNL
    API --> PNL
    API --> GW
    GW -- "callback" --> API
    PNL -- "webhook" --> API
    WRK --> TG
    API --> OCR
    WRK --> OCR
    WRK --> SMTP
    API --> SMTP
    PROM --> API
    PROM --> WRK
```

### ۲.۱ جدول containerها (از `docker-compose.yml`)

| سرویس | نقش | سقف حافظه | وابستگی شروع | health check |
|---|---|---|---|---|
| `postgres` (16-alpine) | پایگاه‌داده‌ی تراکنشی | 768m | — | `pg_isready` |
| `redis` (7-alpine) | شمارنده‌ی rate-limit، قفل جاب، ضربان worker | 256m | — | `redis-cli ping` |
| `migrate` | یک‌بار: `alembic upgrade head` | 256m | postgres سالم | خروج موفق |
| `secrets_init` | یک‌بار: تولید رازهای اولیه | 16m | — | خروج موفق |
| `api` | FastAPI؛ تنها نقطه‌ی ورود دامنه | 768m | postgres، redis، migrate | `GET /health/live` |
| `worker` | outbox + جاب‌های زمان‌بندی‌شده | 512m | postgres، redis، migrate | کلید Redis `melorin:worker:last_tick` |
| `backup` | پشتیبان‌گیری (فرایند جدا از worker) | 256m | + secrets_init | `PING` به Redis |
| `store_web` | وب‌سایت مشتری/فروشگاه | 64m | api سالم | `wget /` |
| `admin_web` | پنل ادمین | 64m | api سالم | `wget /` |
| `telegram_main` | ربات اصلی | 192m | api سالم | `scripts/telegram_healthcheck.py` |
| `telegram_reseller` | یک فرایند؛ یک حلقه‌ی long-poll برای هر ربات نماینده | 256m | api سالم | `scripts/telegram_healthcheck.py` |
| `caddy` (پروفایل `local-proxy`) | TLS و مسیریابی | 128m | — | `GET /health/live` |
| `prometheus`، `alertmanager` | جمع‌آوری متریک و هشدار | 64m (alertmanager) | api سالم | `/-/ready` |

- **بودجه‌ی حافظه:** مجموع سقف سرویس‌های بلندمدت **۳۵۸۴ MiB** است (کامنت ابتدای فایل compose)؛ میزبان توصیه‌شده ۴ GB RAM است (`README.md`).
- **شبکه:** یک bridge به نام `backend` با زیرشبکه‌ی `${MELORIN_SUBNET:-172.28.0.0/16}`؛ این زیرشبکه به‌طور پیش‌فرض در `trusted_proxy_ips` هم هست (بخش ۶.۳).
- همه‌ی ایمیج‌ها با digest سنجاق شده‌اند (`scripts/pin_images.py`، workflow `pin-images.yml`).
- نصب با `melorin.sh install` / `get.sh` و گزینه‌ی `EXTERNAL_PROXY=true` برای پشت پراکسی بیرونی (`docker-compose.external.yml`، bind روی `127.0.0.1:18080`).

---

## ۳. معماری لایه‌ای بک‌اند

بسته‌ی `melorin` (حدود ۴۰ هزار خط در `modules` + ۱۱ هزار خط در core/domain/kernel/worker/channels) به لایه‌هایی تقسیم شده که **با ابزار Import Linter در CI اجبار می‌شوند** (`apps/api/pyproject.toml`، بخش `[tool.importlinter]`).

```mermaid
flowchart TB
    subgraph L5["تحویل (Delivery)"]
        APP["app.py (ترکیب روترها)"]
        WRKP["worker/ (ARQ، runner)"]
        CHN["channels/telegram (آداپتر)"]
        CLI["cli.py"]
    end
    subgraph L4["ماژول‌های ویژگی (پشته‌ی بدون چرخه)"]
        direction TB
        M1["admin"]
        M2["reports"]
        M3["reseller"]
        M4["orders | payments | identity"]
        M5["panelops"]
        M6["catalog | referral | loyalty | tickets"]
        M7["vpn_accounts | wallet | webhooks | notifications | eventcenter | broadcast | channel_gate"]
        M8["panel_integrations"]
        M1 --> M2 --> M3 --> M4 --> M5 --> M6 --> M7 --> M8
    end
    CORE["core/ (امنیت، deps، UoW، outbox، rate-limit، …)"]
    KERNEL["kernel/ (مدل‌های ORM، Base)"]
    DOMAIN["domain/ (قوانین خالص، بدون I/O)"]

    L5 --> L4
    L4 --> CORE
    CORE --> KERNEL
    KERNEL --> DOMAIN
    CORE --> DOMAIN
```

### ۳.۱ قراردادهای اجباری

| قرارداد (`name` در pyproject) | معنا | وضعیت |
|---|---|---|
| `domain is pure` | `melorin.domain` هیچ‌چیز از `core/kernel/modules/worker/channels/app/cli` را import نمی‌کند | `[IMPL]` |
| `kernel is the bottom layer` | `kernel` فقط به `domain` وابسته است | `[IMPL]` |
| `core imports only kernel and domain` | `core` به هیچ ماژول/worker/channel وابسته نیست | `[IMPL]` |
| `feature modules form an acyclic stack` | هر لایه فقط به لایه‌های پایین‌تر import می‌کند (جدول بالا) | `[IMPL]` |
| `catalog.allocation is a one-way stack` | `sale/reseller_prices → routing → offers` | `[IMPL]` |
| `panelops reaches vpn_accounts only through ports` | panelops فقط از `sync/notices/reconcile/issues/freshness/renewal` استفاده می‌کند، نه روتر/inquiry/returns و … | `[IMPL]` |
| `admin routers never build provider adapters` | ادمین adapter/session پنل نمی‌سازد؛ از سرویس‌های panelops استفاده می‌کند | `[IMPL]` |
| `channels are adapters` | `channels` هرگز admin/reseller/reports/worker/app/cli را import نمی‌کند | `[IMPL]` |

### ۳.۲ مسئولیت هر لایه

| لایه | مسیر | مسئولیت | نمونه |
|---|---|---|---|
| **domain** | `melorin/domain/` (۳۰ ماژول) | قوانین کسب‌وکار **خالص**، قطعی و بدون I/O | `order_state.py` (ماشین حالت)، `pricing.py`، `ledger.py`، `coupon.py`، `commission.py`، `bank_sms.py`، `receipt_text.py`، `admin_access.py`، `messaging_policy.py` |
| **kernel** | `melorin/kernel/models/` (۱۶ فایل) | مدل‌های ORM و `Base`/mixinها؛ قرارداد نام‌گذاری قیود (`NAMING`) | `identity.py`، `orders.py`، `payments.py`، `wallet.py`، `vpn.py`، `stores.py`، `system.py` |
| **core** | `melorin/core/` (۴۰+ فایل) | زیرساخت مشترک: امنیت، احراز هویت/مجوز، کانال، scope، UoW، outbox، rate-limit، متریک، سلامت | بخش ۴ |
| **modules** | `melorin/modules/*` | مورد‌کاربردها و سرویس‌ها + روتر HTTP هر ویژگی | [`modules/`](modules/) |
| **channels** | `melorin/channels/telegram/` | آداپتر Telegram (ورود وب با ربات، OIDC، Bot API، اعتماد دستگاه) | ماژول ۱۹ |
| **worker** | `melorin/worker/` | تحویل outbox، جاب‌های cron، پشتیبان | بخش ۷ |

> **قانون درونی:** ماژول‌های هم‌لایه یکدیگر را import نمی‌کنند مگر با `|` در یک لایه (مثلاً `orders | payments | identity`). این یعنی orders نمی‌تواند payments را import کند — ارتباط آن‌ها از راه ساختار داده/outbox یا لایه‌ی بالاتر است.

---

## ۴. هسته‌ی مشترک (`core/`)

| فایل | مسئولیت | نکته‌ی معماری |
|---|---|---|
| `config.py` | `Settings` با پیشوند `MELORIN_`؛ **قوانین ایمنی بوت** | جدول‌محور؛ نقض قانون ⇒ فرایند بالا نمی‌آید (بخش ۶.۱) |
| `security.py` | هش scrypt، JWT HS256، TOTP، توکن مات، مقایسه‌ی زمان‌ثابت | پارامترهای KDF همراه هش ذخیره می‌شود؛ `needs_rehash` |
| `deps.py` | وابستگی‌های FastAPI: `current_auth`، `AdminUser`، `StoreCtx`، `OwnerCtx`، `api_access(scope)` | تنها نقطه‌ی تصمیم دسترسی |
| `channel.py` | **اتصال نشست به فروشگاه** (site / bot / admin / api) | هسته‌ی ایزولاسیون چندفروشگاهی |
| `scope.py` | `StoreScope`/`OwnerScope`: شرط‌های `where` و قفل ردیف | ردیفِ بیرون از scope ⇒ ۴۰۴ |
| `uow.py`، `db.py` | `unit_of_work`، `get_session`، موتور async | commit صریح؛ rollback خودکار |
| `events.py` | **Transactional Outbox**: `emit`، `PAYLOAD_SCHEMA` | `dedup_key` یکتا + SAVEPOINT |
| `errors.py` | `AppError`، قالب خطای یکسان، نگاشت خطای DB به 422/503 | |
| `ratelimit.py` | پنجره‌ی لغزان دوسطلی در Redis؛ سیاست قطع Redis | fail-closed در staging/production |
| `middleware.py` | `CorrelationMiddleware`، `SecurityHeadersMiddleware` | `X-Request-ID`، `traceparent` |
| `metrics.py`، `otlp.py`، `tracing.py`، `logging.py` | متریک Prometheus، span OTLP، لاگ ساخت‌یافته | |
| `health.py` | probeهای DB/Worker و ساخت `checks` | |
| `crypto.py` | Fernet/MultiFernet برای رازهای ذخیره‌شده | چرخش کلید بدون توقف |
| `audit.py` | `record` (AuditEvent) و `security_event` | در همان تراکنش تغییر |
| `flags.py`، `settings_store.py` | فلگ اضطراری و تنظیمات قابل‌ویرایش (DB) | |
| `integrations.py`، `storage.py`، `email.py`، `admin_telegram.py` | پیکربندی یکپارچگی‌ها، ذخیره‌ی فایل، ایمیل، پیام ادمین | |
| `limits.py` | سقف عددی ورودی‌ها (`MAX_MONEY=10**13`، `MAX_DAYS=36500` …) | تست قرارداد: عدد بدون سقف در OpenAPI ممنوع |

---

## ۵. ترکیب برنامه‌ی HTTP (`app.py`)

1. **میدلورها (ترتیب از داخل به بیرون):** `CorrelationMiddleware` → `CORSMiddleware` → `SecurityHeadersMiddleware` (بیرونی‌ترین، تا پاسخ‌های preflight و خطا هم هدر امنیتی بگیرند).
2. **۲۵ روتر** زیر پیشوند `/api/v1` (auth، telegram web/OIDC، me، identity-link، notifications، catalog، wallet، payments، orders، vpn، vpn-tools، panel-webhook، reseller، internal bots، reseller-api، reports، referral، loyalty، tickets، admin، button-styles، event-center ادمین و نماینده).
3. **خارج از `/api/v1`:** `/health/live`، `/healthz`، `/health/ready`، `/health`، `/metrics`، `/openapi-version`.
4. **مستندات:** `/docs`، `/redoc`، `/openapi.json` فقط در `env=development`.
5. **`/metrics`:** خارج از توسعه فقط با `Authorization: Bearer <MELORIN_METRICS_TOKEN>`؛ همان لحظه‌ی scrape گیج‌های وابستگی، worker، شاخص‌های کسب‌وکار و پنل را از DB تازه می‌کند و خطا در آن‌ها scrape را نمی‌شکند.
6. **`/health/ready`:** `ready = db.ok and redis_ok and worker_ok` (۲۰۰ یا ۵۰۳)؛ جزئیات فقط در dev یا با هدر `X-Melorin-Health-Token`.

### ۵.۱ آمار سطح API (از `packages/api-client/openapi.json`)

| شاخص | مقدار |
|---|---|
| عملیات (method+path) | **۴۴۹** |
| مسیر یکتا | ۴۰۰ |
| schema | ۲۲۶ |
| عملیات برچسب `admin` | ۲۱۲ (≈۴۷٪) |
| عملیات برچسب `reseller` / `reseller-api` | ۶۶ / ۵ |
| مسیرهای زیر `/stores/{store_id}` (صفحه‌ی مشتری و نماینده) | ۱۱۱ |

سه «صفحه‌ی» دسترسی در یک API: **مشتری** (`/stores/{store_id}/…`)، **نماینده/پنل** (`OwnerCtx`) و **ادمین** (`/admin/…` + `AdminUser`)، به‌علاوه‌ی **API ماشینی نماینده** (`/reseller-api/v1/stores/{store_id}/…` با هدر `X-API-Key`) و **سرویس ربات** (`X-Bot-Secret`).

---

## ۶. معماری امنیت و چندفروشگاهی (خلاصه)

جزئیات کامل در `03-security-tenancy-and-authorization.md` و `modules/01-*`؛ اینجا فقط اصول معماری.

### ۶.۱ بوت امن (fail-closed)

`Settings.validate_runtime_security` در `config.py` دو جدول قانون دارد؛ نقض اولین قانون ⇒ `ValueError` و عدم راه‌اندازی:

- **هر محیط غیر توسعه:** کلید Fernet معتبر، CORS فقط `http(s)` مطلق و بدون `*`، و `public_api_url` حتماً **HTTPS**.
- **staging و production:** رمز پیش‌فرض DB ممنوع؛ `jwt_secret` ≥ ۳۲ نویسه و غیرپیش‌فرض؛ `bot_service_secret` تنظیم‌شده؛ `main_bot_secret` و `reseller_bot_secret` (در صورت وجود) ≥ ۳۲ و **متمایز از هم و از رمز مشترک**؛ `metrics_token`/`health_token`؛ `allow_mock_providers=false`؛ Redis و rate-limit هماهنگ اجباری؛ `backup_recipient_file` (پشتیبان‌ها همیشه رمزنگاری‌اند).

### ۶.۲ اتصال نشست به فروشگاه

هر توکن دسترسی دو claim دارد: `chn` ∈ {`site`,`bot`,`admin`} و `sid` (فروشگاه). **Core** — نه کلاینت — این جفت را از واقعیت‌های قابل‌راستی‌آزمایی تعیین می‌کند:

| کانال | منبع حقیقت |
|---|---|
| `site` | هاست مؤثر درخواست باید `Store.domain` یکی از فروشگاه‌ها یا هاست‌های فروشگاه اصلی باشد؛ `X-Forwarded-Host` فقط از پراکسی معتمد |
| `bot` | راز runner (ثابت‌زمان) + فروشگاهِ فعال، `bot_enabled` و نوع مجاز آن runner |
| `admin` | فقط ورود رمز+TOTP یا Google+TOTP پنل ادمین؛ بدون `sid` (سراسری) |
| `api` | کلید API (هش‌شده) که هنگام ساخت به **یک** فروشگاه بسته شده؛ `store_id` مسیر فقط باید با آن **موافق** باشد |

مقایسه‌ی `sid` با مسیر **پیش از هر کوئری** انجام می‌شود تا فروشگاه ناموجود و بیگانه پاسخ یکسان بدهند. توکن بدون اتصال معتبر ⇒ `SESSION_UNBOUND`.

### ۶.۳ پراکسی معتمد و IP مشتری

`trusted_proxy_ips` (پیش‌فرض: loopback و `172.28.0.0/16`). `X-Forwarded-For/Host/Proto` فقط وقتی پذیرفته می‌شود که peer مستقیم داخل این شبکه باشد. نصب با پراکسی خارجی **باید** CIDR دقیق را بدهد (کامنت `config.py`).

### ۶.۴ rate limit و قطع Redis

پنجره‌ی لغزان وزن‌دار دو سطلی (`rl:{key}:{bucket}`)؛ IPv6 به `/64` فشرده می‌شود. اگر Redis قطع باشد: در development شمارنده‌ی محلی کراندار؛ در staging/production **fail-closed با ۵۰۳** `DEPENDENCY_UNAVAILABLE` (نه ۴۲۹) — یعنی ورود برای همه تا بازگشت Redis ممکن نیست ولی نشست‌های صادرشده کار می‌کنند. این تصمیم آگاهانه است (docstring `ratelimit.py`) و هشدار `MelorinRedisUnavailable` دارد.

---

## ۷. معماری ناهمگام: Outbox و Worker

### ۷.۱ الگو

```mermaid
sequenceDiagram
    autonumber
    participant UC as مورد‌کاربرد (API)
    participant DB as PostgreSQL
    participant W as worker.poll_tick (هر ۲ ثانیه)
    participant H as handler موضوع (topic)
    participant EC as eventcenter.rules.tap
    participant EXT as سرویس بیرونی

    UC->>DB: تغییر داده + INSERT outbox_events (همان تراکنش)
    UC->>DB: COMMIT
    W->>DB: بازیابی claimهای منقضی (>۱۰ دقیقه) به pending
    W->>DB: SELECT … FOR UPDATE SKIP LOCKED (۲۰ ردیف) → processing
    W->>H: handler(payload + event_id)
    H->>EXT: اثر جانبی (پنل / تلگرام / وبهوک)
    W->>EC: tap (انتشار در Event Center، داخل SAVEPOINT)
    alt موفق
        W->>DB: status=processed
    else خطا
        W->>DB: status=pending، attempts+1، available_at += backoff
    end
```

### ۷.۲ ویژگی‌های پیاده‌شده

- **atomicity:** `events.emit(session, …)` فقط ردیف را به نشست فراخوان اضافه می‌کند؛ با تغییر دامنه **در یک تراکنش** commit می‌شود `[IMPL]`.
- **dedup:** ستون `dedup_key` یکتاست؛ درج در `begin_nested()` انجام می‌شود تا رقابت دو emitter تراکنش اصلی (که معمولاً مالی است) را نشکند `[IMPL]`.
- **اجاره (lease):** ردیف `processing` با `locked_at` بیش از ۱۰ دقیقه به `pending` برمی‌گردد (worker کشته‌شده) `[IMPL]`.
- **backoff:** `min(1800, 2^min(attempts,8))` ثانیه؛ اگر استثنا `retry_after` داشته باشد (Telegram 429) هرگز زودتر و حداکثر `3600` `[IMPL]`.
- **همزمانی:** `TICK_CONCURRENCY = 8` با Semaphore؛ هر event در نشست جدا و با `get(..., with_for_update=True)` بازخوانی می‌شود `[IMPL]`.
- **خطای SQL:** متن خطا (که ممکن است پارامتر داشته باشد) ذخیره نمی‌شود؛ فقط `Database error: <نوع>` `[IMPL]`.
- **اعتبارسنجی payload:** `PAYLOAD_SCHEMA` برای ۲۰ topic؛ هنگام emit فقط لاگ و شمارنده‌ی `melorin_outbox_payload_invalid_total`؛ تست AST (`tests/contracts/test_event_payload_schema.py`) هر `emit()` را با جدول می‌سنجد `[PART]`.

### ۷.۳ فهرست topicها و handlerها (`core/events.py` ↔ `worker/runner.py`)

| Topic | handler | اثر |
|---|---|---|
| `order.paid` | `_on_order_paid` | `provisioning.provision_order` (ساخت اکانت روی پنل) |
| `order.completed` | `_on_order_completed` | تسویه‌ی پاداش‌ها (referral سپس loyalty) + webhook |
| `order.delivery` | `_on_order_delivery` | `orders.delivery.deliver_order` |
| `order.refunded` | `_on_order_refunded` | **برگشت** پاداش‌ها (ترتیب معکوس) + webhook |
| `provisioning.failed` | `_on_provisioning_failed` | webhook (اطلاع ادمین از مسیر Event Center) |
| `payment.succeeded/failed` | `_webhook_only` | فقط fan-out به webhook نماینده |
| `payment.awaiting_review`، `vpn.expired`، `vpn.near_expiry` | — (تعریف‌شده؛ payload آزاد) | فقط tap Event Center |
| `wallet.changed`، `reseller.debt` | `_webhook_only` | webhook |
| `notification.send` | `_on_notify` | ساخت `Notification` + DM تلگرام (با dedup) + webhook |
| `admin.alert` | `_on_admin_alert` | DM به همه‌ی ادمین‌های فعال (فقط kindهای DM طبق `messaging_policy`) |
| `eventcenter.send`، `ticket.updated` | `_on_event_center` | لاگ؛ ارسال تلگرام را `rules.tap` صف می‌کند |
| `eventcenter.deliver` | `event_center.deliver` | ارسال به مقصد گروه/کانال |
| `vpn.revoke` | `revoke_account` | ابطال روی پنل → `REVOKED` |
| `vpn.renewal_rollback` | `rollback_renewal` | بازگرداندن تمدید ریفاند‌شده (حالت `queue` یا مستقیم) |
| `payments.receipt_ocr` | `ocr_job.run` | خواندن رسید خارج از درخواست آپلود |

> topic ناشناخته **بی‌صدا ack می‌شود**؛ فقط هنگام `emit` لاگ `unknown_topic` می‌خورد.

**ترتیب تسویه‌ی پاداش** (`domain/order_rewards.py`): در تکمیل سفارش `referral` سپس `loyalty`؛ در ریفاند ترتیب معکوس — «تنها سیاست انباشت».

### ۷.۴ جاب‌های زمان‌بندی‌شده (`worker/arq_app.py`)

همه با `@tracked_job` (`worker/wrap.py`) پیچیده شده‌اند: **قفل Redis** `SET NX EX` با نام جاب (fail-closed اگر وضعیت قفل نامعلوم باشد)، متریک `melorin_job_runs_total{job,outcome}`، هیستوگرام مدت، گیج `…last_success_timestamp`، و شمارنده‌ی خطای هر آیتم (`melorin_job_item_failures_total`). `job_timeout=120` و `max_tries=1`؛ پشتیبان‌های طولانی در کانتینر جدای `backup` اجرا می‌شوند.

| جاب | زمان (UTC) | هدف |
|---|---|---|
| `poll_tick` | هر ۲ ثانیه | claim و پردازش outbox + تحویل webhook؛ ضربان `last_tick` (TTL ۱۵ ثانیه) |
| `panel_event_job` | ثانیه‌های ۳،۱۳،… (هر ۱۰ ثانیه) | پردازش رویدادهای ورودی پنل |
| `bulk_operation_job` | ۴ بار در دقیقه | اجرای عملیات گروهی |
| `bank_sms_reconcile_job` | ثانیه‌ی ۳۰ هر دقیقه | تطبیق پیامک بانکی با پرداخت‌ها |
| `receipt_grace_job` | ثانیه‌ی ۱۰ هر دقیقه | مهلت رسید کارت‌به‌کارت |
| `refund_recovery_job` | هر ۱۰ دقیقه | ترمیم ریفاندهای نیمه‌کاره |
| `payment_inquiry_reconcile_job` | هر ۱۵ دقیقه | استعلام پرداخت‌های نامعلوم |
| `panel_health_job` | هر ۲ دقیقه | سلامت پنل‌ها |
| `reseller_auto_verify_job` | هر ۲ دقیقه | تأیید خودکار درخواست نمایندگی |
| `expiry_job` | هر ۵ دقیقه | انقضای اکانت‌ها |
| `identity_auto_link_job` | هر ۱۰ دقیقه | ادغام خودکار هویت |
| `near_expiry_job` | هر ۱۵ دقیقه | هشدار نزدیک‌انقضا |
| `panel_admin_sync_job` | هر ۱۵ دقیقه | همگام‌سازی ادمین‌های پنل |
| `store_governance_job` | هر ۱۵ دقیقه | همگام‌سازی مصرف/وضعیت/تعداد کاربر ادمین هر فروشگاه از پنل PasarGuard (PG-12) |
| `telegram_login_gc_job` | هر ۳۰ دقیقه | پاکسازی ورودهای تلگرامی |
| `reseller_identity_recheck_job` | هر ۳۰ دقیقه | بازبررسی هویت فروشگاه‌های تأییدشده |
| `reconciliation_job` | دقیقه‌ی ۱۰ هر ساعت | تطبیق اکانت‌ها با پنل |
| `panel_settings_drift_job` | دقیقه‌ی ۲۵ هر ساعت | انحراف تنظیمات پنل |
| `privacy_retention_job` | ۰۳:۰۰ | نگهداشت/حذف داده (حریم خصوصی) |
| `panel_event_purge_job` | ۰۳:۲۰ | پاکسازی رویدادهای پنل |
| `store_digest_job` | ۱۷:۰۰ | خلاصه‌ی فروشگاه |
| `daily_report_job` | ۲۰:۳۰ (= ۰۰:۰۰ تهران) | گزارش شبانه‌ی Event Center |
| `ledger_audit_job` | ۲۰:۵۰ (= ۰۰:۲۰ تهران) | **ممیزی فقط‌خواندنی دفتر مالی**؛ لاگ error یعنی پول جمع نمی‌شود |

---

## ۸. معماری داده

| موضوع | واقعیت کد |
|---|---|
| موتور | PostgreSQL 16 (production)؛ پیش‌فرض dev `sqlite+aiosqlite` — **تفاوت dev/prod** (بخش ۱۳) |
| شناسه‌ها | `UUID` (`IdMixin`)؛ زمان‌ها `DateTime(timezone=True)` با `utcnow` یگانه (`domain/timeutil.py`) |
| قیود | `NAMING` یکسان برای ix/uq/ck/fk/pk (`kernel/base.py`) |
| مهاجرت | یک baseline (`0001_initial_baseline.py`)؛ پایگاه توسعه‌ی قدیمی باید از صفر ساخته شود (`README.md`) |
| حسابرسی | `audit_events` **append-only** با trigger PostgreSQL؛ `security_events` جدا |
| رازها | Fernet (`crypto.py`) برای توکن ربات، اعتبار پنل، کلید درگاه؛ چرخش با `python -m melorin.cli rotate-encryption-key` |
| فایل | `FileObject` (receipt/ticket) با `sha256`، حداکثر `max_upload_bytes = 5 MiB` |
| تنظیمات | `SystemSetting` (کلید/JSON) با پیش‌فرض‌های کد (`settings_store.DEFAULTS`)؛ `FeatureFlag` با دامنه `global/store/channel` |

**فلگ اضطراری:** `flags.is_enabled` فقط وقتی `False` می‌شود که یک ردیف `enabled=false` برای کلید مورد نظر **یا** برای `system` در دامنه‌ی منطبق وجود داشته باشد. کلیدها: `system, purchase, payment, provisioning, reseller_sales, api, bot, test_account, registration`.

فهرست کامل ۸۲ جدول و ستون‌ها: [`../17-baseline-schema-inventory-and-extraction-contract.md`](../17-baseline-schema-inventory-and-extraction-contract.md) و [`../18-baseline-column-level-inventory.md`](../18-baseline-column-level-inventory.md).

---

## ۹. یکپارچگی‌های بیرونی

| مرز | الگوی کد | مسیر |
|---|---|---|
| پنل‌های VPN | **Adapter** با رجیستری و قابلیت‌های اختیاری (`optional_ops`) | `modules/panel_integrations/adapters/` |
| درگاه‌های پرداخت | Adapter + callback/استعلام | `modules/payments/adapters/` |
| پیامک بانکی | دامنه‌ی پارس خالص + تطبیق | `domain/bank_sms.py`، `modules/payments/bank_sms/` |
| OCR رسید | موتور `auto/vision/tesseract/off`؛ سقف روزانه‌ی `receipt_ocr_daily_cap=300` به‌ازای فروشگاه | `modules/payments/ocr_job.py` |
| Telegram | `bot_api.py` (کلاینت مشترک)، OIDC، ورود وب با تأیید ربات | `channels/telegram/` |
| ایمیل | `console` یا `smtp` | `core/email.py` |
| پشتیبان | رمزنگاری با `age` (گیرنده در فایل) + مقصد آف‌سایت S3 اختیاری | `worker/jobs_backup.py`، `backup_main.py` |

---

## ۱۰. مشاهده‌پذیری و عملیات

- **همبستگی:** `X-Request-ID` (≤۶۴ نویسه) و `traceparent` W3C در هر پاسخ؛ `correlation_id` در `OutboxEvent` و `AuditEvent` ذخیره می‌شود ⇒ ردگیری از درخواست تا اثر جانبی worker.
- **متریک:** ۵۳ نام متریک `melorin_*` در کد؛ برچسب مسیر HTTP **کراندار** است (`/api/v1/*`، `other`) تا اسکنر سری نامحدود نسازد.
- **OTLP:** صادرات اختیاری span با `MELORIN_OTLP_ENDPOINT`.
- **هشدارها (`infra/alerts.yml`، ۲۸ قاعده):** API/DB/Redis/Worker، backlog outbox، قفل/خطای جاب، نرخ خطا و تأخیر HTTP، شکست پرداخت و provisioning، ربات نماینده، پشتیبان کهنه، و خانواده‌ی پنل (node، degraded، API slow، منابع، متریک کهنه، تأخیر reconcile، ظرفیت، drift، پشتیبان پنل).
- **CI (`.github/workflows`):** `ci.yml` (quality-suite، web-e2e مسدودکننده، postgres-lane)، `deploy.yml`، `image-scan.yml`، `pin-images.yml`، `release.yml`، `restore-drill.yml`، `changelog.yml`. دروازه‌ی محلی: `make guards`، `scripts/run_quality_gate.sh`.

---

## ۱۱. نیازمندی‌های معماری

> قالب: **شناسه · الزام · اولویت · وضعیت · شاهد در کد**

### ۱۱.۱ ساختار و وابستگی

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-ARC-N001` | `domain` **باید** خالص باشد و هیچ لایه‌ی دیگر را import نکند | P0 | `[IMPL]` | `pyproject.toml` contract 1 |
| `MEL-ARC-N002` | `kernel` **باید** فقط به `domain` وابسته باشد | P0 | `[IMPL]` | contract 2 |
| `MEL-ARC-N003` | `core` **نباید** به modules/worker/channels/app/cli وابسته شود | P0 | `[IMPL]` | contract 3 |
| `MEL-ARC-N004` | ماژول‌های ویژگی **باید** پشته‌ی بدون چرخه بسازند | P0 | `[IMPL]` | contract 4 |
| `MEL-ARC-N005` | `channels` **نباید** admin/reseller/reports/worker را import کند | P1 | `[IMPL]` | contract 8 |
| `MEL-ARC-N006` | ادمین **نباید** adapter یا session پنل بسازد؛ فقط از panelops | P1 | `[IMPL]` | contract 7 |
| `MEL-ARC-N007` | مالکیت جداول **باید** برای هر ماژول یکتا و قابل‌اجبار باشد (امروز `kernel` سراسری است) | P1 | `[TARGET]` | `kernel/models/*` مشترک؛ بخش ۱۳ |

### ۱۱.۲ تراکنش و داده

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-ARC-D001` | emit رویداد **باید** در همان تراکنش تغییر دامنه باشد | P0 | `[IMPL]` | `core/events.py::emit` |
| `MEL-ARC-D002` | رویداد تکراری با `dedup_key` **نباید** تراکنش مالی فراخوان را بشکند | P0 | `[IMPL]` | `emit` + `begin_nested()` |
| `MEL-ARC-D003` | claim رویداد **باید** lease‌دار و `SKIP LOCKED` باشد تا worker مرده ترمیم شود | P0 | `[IMPL]` | `runner.claim_batch` |
| `MEL-ARC-D004` | رویداد با شکست مکرر **باید** به حالت پایانی (`dead`) برود و با اجازه و ممیزی قابل بازپخش باشد | P0 | `[TARGET]` | امروز: `pending` ابدی + backoff ≤۳۰ دقیقه؛ هشدار یک‌بار در `attempts == OUTBOX_FAILURE_THRESHOLD` (`eventcenter/rules.py`) |
| `MEL-ARC-D005` | یک مورد‌کاربرد **باید** مالک یک مرز تراکنش باشد و commit دستی پراکنده نباشد | P1 | `[PART]` | `unit_of_work` موجود؛ ≈۳۸۵ فراخوانی `session.commit()` دستی در `melorin/`؛ `tests/contracts/test_commit_ratchet.py` رشد را مهار می‌کند |
| `MEL-ARC-D006` | تماس شبکه‌ای **نباید** درون تراکنش DB نگه داشته شود | P0 | `[OPEN]` | مسیرهای provisioning/refund باید در سند ماژول ۰۵/۰۶ تأیید شوند |
| `MEL-ARC-D007` | `audit_events` **باید** append-only باشد | P0 | `[IMPL]` | docstring `system.py` + trigger PG (ممیزی [`../24-…`](../24-database-constraints-indexes-and-tenant-isolation-audit.md)) |
| `MEL-ARC-D008` | رازها **باید** رمزنگاری‌شده ذخیره و بدون downtime چرخانده شوند | P0 | `[IMPL]` | `core/crypto.py` (MultiFernet) |
| `MEL-ARC-D009` | outbox **باید** ترتیب per-aggregate را تضمین کند (`ordering_key`) | P1 | `[TARGET]` | امروز `ORDER BY created_at` ولی پردازش با `asyncio.gather` موازی (۸) ⇒ ترتیب تضمین‌شده نیست |
| `MEL-ARC-D010` | محیط توسعه و تولید **باید** موتور DB یکسان داشته باشند | P1 | `[PART]` | پیش‌فرض dev SQLite؛ CI `postgres-lane` وجود دارد |

### ۱۱.۳ امنیت و تحمل‌خطا

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-ARC-S001` | بوت در staging/production با پیکربندی ضعیف **باید** شکست بخورد | P0 | `[IMPL]` | `config._HOSTED_RULES` |
| `MEL-ARC-S002` | `public_api_url` خارج از توسعه **باید** HTTPS باشد | P0 | `[IMPL]` | `config._NON_DEV_RULES` |
| `MEL-ARC-S003` | هر نشست **باید** به یک فروشگاه/کانال بسته و توسط Core تعیین شود | P0 | `[IMPL]` | `core/channel.py` |
| `MEL-ARC-S004` | قطع Redis در تولید **باید** fail-closed (۵۰۳) باشد، نه شمارنده‌ی محلی | P0 | `[IMPL]` | `ratelimit.hit` |
| `MEL-ARC-S005` | هدرهای امنیتی **باید** بر همه‌ی پاسخ‌ها (از جمله خطا/preflight) اعمال شوند | P1 | `[IMPL]` | `SecurityHeadersMiddleware` بیرونی‌ترین |
| `MEL-ARC-S006` | مستندات OpenAPI **نباید** خارج از dev در دسترس باشند | P1 | `[IMPL]` | `app.py` (`docs_url=None`) |
| `MEL-ARC-S007` | `/metrics` خارج از dev **باید** توکن Bearer بخواهد | P1 | `[IMPL]` | `app.metrics` |
| `MEL-ARC-S008` | خطای ورودی خارج از محدوده‌ی DB **باید** ۴۲۲ شود، نه ۵۰۰ | P1 | `[IMPL]` | `errors._out_of_range`؛ `core/limits.py` |
| `MEL-ARC-S009` | قطع اتصال DB **باید** ۵۰۳ + `Retry-After` شود | P1 | `[IMPL]` | `errors._db_error` |
| `MEL-ARC-S010` | هر جاب دوره‌ای **باید** قفل توزیع‌شده‌ی fail-closed داشته باشد | P0 | `[IMPL]` | `worker/wrap.py` |

### ۱۱.۴ عملیات

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-ARC-O001` | readiness **باید** DB + Redis + ضربان worker (≤۱۵ ثانیه) را بسنجد | P0 | `[IMPL]` | `app.ready`، `core/health.py` |
| `MEL-ARC-O002` | هر سرویس **باید** سقف حافظه/CPU داشته باشد | P1 | `[IMPL]` | `docker-compose.yml` |
| `MEL-ARC-O003` | ایمیج‌ها **باید** با digest سنجاق شوند | P1 | `[IMPL]` | `scripts/pin_images.py` |
| `MEL-ARC-O004` | پشتیبان **باید** در فرایند جدا از worker اجرا شود | P1 | `[IMPL]` | سرویس `backup`، `worker/backup_main.py` |
| `MEL-ARC-O005` | هر درخواست **باید** `X-Request-ID` و `traceparent` برگرداند و در outbox/audit ثبت شود | P1 | `[IMPL]` | `CorrelationMiddleware`، `events.emit` |
| `MEL-ARC-O006` | برچسب مسیر متریک HTTP **باید** کراندار باشد | P2 | `[IMPL]` | `middleware.route_label` |

---

## ۱۲. نمونه‌ها

### ۱۲.۱ قالب خطای یکسان

هر خطای کسب‌وکار (`AppError`) با همین قالب برمی‌گردد؛ `correlation_id` برای پشتیبانی کافی است:

```http
HTTP/1.1 403 Forbidden
X-Request-ID: 7c1f3a9e5b2d4c0f8a6e1d3b9c2a4f70
traceparent: 00-<trace-id>-<span-id>-01
Content-Type: application/json

{
  "error": {
    "code": "CHANNEL_MISMATCH",
    "message": "این نشست برای فروشگاه دیگری صادر شده است؛ از همان فروشگاه وارد شوید.",
    "correlation_id": "7c1f3a9e5b2d4c0f8a6e1d3b9c2a4f70"
  }
}
```

### ۱۲.۲ خطای اعتبارسنجی (۴۲۲)

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "ورودی نامعتبر است.",
    "correlation_id": "…",
    "details": [{ "loc": ["body", "amount"], "msg": "Input should be less than or equal to 10000000000000" }]
  }
}
```

### ۱۲.۳ سناریوی پذیرش: ایزولاسیون فروشگاه

> **Given** مشتری با توکنی که روی دامنه‌ی فروشگاه A صادر شده (`sid = A`)
> **When** `GET /api/v1/stores/{B}/orders` را فراخوانی می‌کند
> **Then** پاسخ `403 CHANNEL_MISMATCH` است **بدون هیچ کوئری به DB** و بدون تفاوت بین «B موجود است» و «B وجود ندارد»؛ شمارنده‌ی `melorin_channel_rejected_total{reason="store_mismatch"}` یک واحد زیاد می‌شود.

### ۱۲.۴ سناریوی پذیرش: قطع Redis در تولید

> **Given** `env=production`، `require_redis_rate_limit=true` و Redis در دسترس نیست
> **When** کاربر `POST /api/v1/auth/…` (ورود) می‌زند
> **Then** پاسخ `503 DEPENDENCY_UNAVAILABLE` با `Retry-After` است (نه ۴۲۹)؛ نشست‌های قبلی همچنان کار می‌کنند؛ هشدار `MelorinRedisUnavailable` فعال می‌شود.

---

## ۱۳. شکاف‌ها و معماری هدف

> چون ملورین منتشر نشده، موارد زیر **بدون نگرانی از سازگاری عقب‌رو** قابل اجرا هستند. نقشه‌ی گام‌به‌گام در `90-redesign-roadmap.md` و سند انگلیسی [`../09-target-architecture-and-module-contracts.md`](../09-target-architecture-and-module-contracts.md) و [`../10-redesign-migration-roadmap.md`](../10-redesign-migration-roadmap.md).

| # | شکاف (شاهد) | ریسک | طراحی هدف | اولویت |
|---|---|---|---|---|
| G1 | outbox حالت پایانی ندارد؛ `pending` ابدی (`runner.process_event`) | رویداد «سمی» ابدی retry می‌شود و فضای صف/هشدار را اشغال می‌کند | افزودن `status ∈ {pending,processing,processed,dead}`؛ سقف `max_attempts` به‌ازای topic؛ جدول `outbox_dead_letters` یا همان ردیف با `dead_at`؛ API ادمین برای بازپخش با ممیزی | P0 |
| G2 | ترتیب per-aggregate تضمین نمی‌شود (`gather` موازی) | رویدادهای `order.paid` و `order.refunded` یک سفارش ممکن است معکوس اجرا شوند | ستون `ordering_key` (مثلاً `order:{id}`) و claim با «یک رویداد فعال به‌ازای هر کلید» | P1 |
| G3 | ≈۳۸۵ `session.commit()` دستی | commit ناخواسته‌ی نیمه‌کاره؛ مرز تراکنش نامشخص | مهاجرت تدریجی به `unit_of_work`/Application Layer؛ ممنوعیت commit در روتر با تست AST | P1 |
| G4 | `kernel/models` سراسری؛ هر ماژول می‌تواند مدل دیگری را مستقیم import کند | نشت مالکیت داده (مثلاً نوشتن در جدول دفتر از ماژول غیرمالی) | کاتالوگ مالکیت جدول + تست «فقط ماژول مالک می‌نویسد»؛ مدل‌ها زیر هر context | P1 |
| G5 | `MEL-ARC-D006` تأییدنشده: تماس شبکه‌ای در تراکنش | قفل ردیف طولانی هنگام کندی پنل/درگاه | بازبینی مسیرهای provisioning/refund/renewal؛ الگوی claim → تماس بدون قفل → ثبت نتیجه (ریفاند پیش‌تر چنین است، `README.md`) | P0 |
| G6 | `PAYLOAD_SCHEMA` فقط لاگ می‌کند | payload ناسازگار وارد صف می‌شود | حالت strict در CI و (برای topicهای مالی) در runtime؛ نسخه‌ی schema | P2 |
| G7 | dev روی SQLite | رفتار قفل/قید متفاوت از PG | dev پیش‌فرض PostgreSQL (compose dev) و حذف SQLite از مسیر اصلی | P2 |
| G8 | ≈۴۷٪ عملیات API زیر `admin` در یک روتر بزرگ | پیچیدگی و کوپل | شکستن روتر ادمین به زیرمجموعه‌های ماژولار با `permission metadata` هر عملیات | P2 |
| G9 | یک baseline مهاجرت | تاریخچه‌ی تغییر از دست می‌رود | پیش از انتشار: baseline تازه و سپس هر تغییر یک revision؛ حفاظ CI | P1 |

### ۱۳.۱ دیاگرام معماری هدف (خلاصه)

```mermaid
flowchart TB
    DEL["Delivery: HTTP | Telegram | Admin Web | Store Web | Reseller API"]
    APPL["Application: Commands / Queries (مرز تراکنش)"]
    DOM["Domain: Aggregates، State Machines، Policies خالص"]
    PORT["Ports: Repositories، Gateways، Clock"]
    INFRA["Infra: PostgreSQL، Redis، آداپترهای بیرونی"]
    OBX["Outbox → Event Registry → Workers → Retry / DLQ"]
    DEL --> APPL --> DOM
    APPL --> PORT --> INFRA
    APPL -. "emit" .-> OBX
    OBX -. "consumer idempotent" .-> APPL
```

---

## ۱۴. تصمیم‌های باز

| # | سؤال | چرا از کد معلوم نیست |
|---|---|---|
| OD-1 | آیا مقیاس‌پذیری افقی API/Worker هدف است؟ | `uvicorn` با چند worker پشتیبانی می‌شود (`MELORIN_API_WORKERS`) ولی هدف ظرفیت ذکر نشده |
| OD-2 | آیا ارتباط ربات‌ها فقط HTTP می‌ماند یا رویدادمحور می‌شود؟ | امروز HTTP با `X-Bot-Secret`؛ جایگزین‌ها طراحی نشده |
| OD-3 | آیا ARQ جایگزین polling پایگاه برای outbox می‌شود؟ | docstring `runner.py`: «Redis/ARQ is a swappable boundary» |
| OD-4 | SLO رسمی (دسترس‌پذیری، تأخیر، RPO/RTO) چیست؟ | در کد فقط آستانه‌ی هشدار هست، نه تعهد |

---

## ۱۵. ردیابی (Traceability)

| بخش سند | کد اصلی | تست/گارد مرتبط |
|---|---|---|
| لایه‌بندی | `apps/api/pyproject.toml` | `make lint` ⇒ `lint-imports` |
| بوت امن | `core/config.py` | `tests/contracts/test_cors_policy.py`، `tests/contracts/test_container_hardening_contract.py` |
| کانال/scope | `core/channel.py`، `core/scope.py` | `tests/service/test_channel_binding.py` (گارد: روت `{store_id}` بدون وابستگی نشست یا کلید API رد می‌شود) |
| outbox | `core/events.py`، `worker/runner.py` | `tests/contracts/test_event_payload_schema.py` |
| جاب‌ها | `worker/arq_app.py`، `worker/wrap.py` | `tests/contracts/test_alert_rules_contract.py` |
| commit | `core/uow.py` | `tests/contracts/test_commit_ratchet.py` |
| OpenAPI | `packages/api-client/openapi.json` | `scripts/gen_api_client.py --check`، `tests/contracts/` |
