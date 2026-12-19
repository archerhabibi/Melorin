# ماژول ۰۱ — هویت، احراز هویت و دسترسی (Identity & Access)

> **پایه‌ی کد:** `main@d35107cf` · **کد:** `apps/api/melorin/modules/identity/` (۲۶ فایل، ≈۴٫۲ هزار خط)، `core/security.py`، `core/deps.py`، `core/channel.py`، `domain/admin_access.py`، `domain/password_policy.py`، `channels/telegram/{web,trust,oidc}.py`
> **مدل داده:** `kernel/models/identity.py`، `kernel/models/person.py`
> **اسناد مرتبط:** [معماری](../02-system-architecture.md) · پیش‌نیاز خواندن: بخش «اتصال نشست به فروشگاه» همان سند.
> **شناسه‌ی نیازمندی‌ها:** `MEL-IDN-<نوع><NNN>` (طبق [README](../README.md))

---

## ۱. هدف و دامنه

### ۱.۱ مسئولیت‌ها
این ماژول به پرسش‌های زیر پاسخ می‌دهد و **هیچ ماژول دیگری حق ندارد** پاسخ آن‌ها را خودش بسازد:

1. **تو کی هستی؟** — ورود با ایمیل (کد یک‌بارمصرف)، رمز عبور، Google، Telegram (Mini App، ربات، تأیید در ربات برای وب).
2. **این نشست کجا معتبر است؟** — صدور و چرخش توکن‌ها با **اتصال به یک فروشگاه/کانال**.
3. **چه کاری مجاز است؟** — نقش‌های ادمین (RBAC)، ورود دومرحله‌ای، IP مجاز، دعوت ادمین.
4. **چند حساب، یک آدم؟** — مفهوم *Person*، اتصال/جداسازی روش‌های ورود، ادغام امن حساب‌ها و **یکپارچه‌سازی کیف پول‌ها**.

### ۱.۲ خارج از دامنه (عمداً)
| موضوع | کجاست |
|---|---|
| خود کیف پول و دفتر مالی | ماژول wallet (۰۷) — این ماژول فقط `wallet_service.post` را برای انتقال فراخوانی می‌کند |
| عضویت فروشگاه (`StoreMembership`) و مالکیت | ماژول stores/reseller (۰۳)؛ این ماژول عضویت را فقط هنگام ادغام جابه‌جا می‌کند |
| رابط‌های ادمین برای بازبینی لینک‌ها | `modules/admin` (۱۱) |
| ارسال پیام Telegram | کانال Telegram (۱۹) |

---

## ۲. ذی‌نفعان و سناریوهای کلیدی

| بازیگر | سناریوی اصلی |
|---|---|
| **مشتری** | ورود با ایمیل/Google/Telegram در وب‌سایت یا ربات همان فروشگاه؛ مشاهده‌ی فقط داده‌های خودش در همان فروشگاه |
| **مشتری چندحسابه** | اتصال Telegram و Google و ایمیل به یک هویت؛ ادغام کیف پول‌ها |
| **نماینده (Reseller)** | ورود به پنل با نشست فروشگاه خودش (یا فروشگاه اصلی به‌عنوان «هاب حساب») |
| **ادمین** | ورود فقط از پنل ادمین (رمز+TOTP یا Google+TOTP)؛ نقش‌های محدود |
| **مالک ادمین** | دعوت/حذف/تغییر نقش ادمین‌ها |
| **ربات (runner)** | تبدیل یک کاربر Telegram به نشست Core برای فروشگاه خودش با `X-Bot-Secret` |

---

## ۳. واژگان اختصاصی

| واژه | معنا در کد |
|---|---|
| **User / Account** | ردیف `users`؛ سفارش، کیف پول، VPN و پرداخت به آن اشاره می‌کنند |
| **Person** | آدم واقعی پشت چند حساب (`persons`)؛ مالک پروفایل و تاریخچه‌ی یکپارچه‌سازی |
| **Identity** | روش ورود (`identities`): `telegram` · `google` · `email`؛ دارای `status ∈ {active, revoked}` |
| **Channel** | `site` · `bot` · `admin` (توکن) و `api` (کلید نماینده) |
| **Session** | جفت access-JWT (۱۵ دقیقه) + refresh-token مات (۳۰ روز) در یک *خانواده* (`family_id`) |
| **Shell** | حساب «پوسته‌ی خالی»: بدون سفارش/پرداخت/VPN/تیکت/مانده/رمز/2FA/نقش |
| **Trusted Device** | مرورگری که یک‌بار از طریق ربات تأیید شده و کلید دستگاهش (هش‌شده) ذخیره است |
| **Handoff** | توکن ۲ دقیقه‌ای تک‌مصرف که ربات برای ورود به وب‌سایتِ **همان** فروشگاه می‌دهد |
| **Consolidation** | انتقال حسابداری‌شده‌ی کیف پول‌های حساب‌های یک Person به حساب مرکزی |

---

## ۴. معماری داخلی

```mermaid
flowchart TB
    subgraph routes["routes/ (HTTP)"]
        SI["sign_in.py\n/auth/*"]
        ACC["account.py\n/me/*"]
        GR["google_redirect.py\n/auth/google/*"]
        AI["admin_invite.py\n/auth/admin-invite/*"]
        ALR["account_linking/router.py\n/identity/*"]
        TGW["channels/telegram/web_router.py\n/auth/telegram/*"]
        OIDC["channels/telegram/oidc_router.py"]
    end
    subgraph svc["سرویس‌ها"]
        SVC["service.py\n(توکن، کد ایمیل، Telegram)"]
        GOO["google.py + google_oidc.py"]
        AT["admin_team.py"]
        AL["auto_link.py"]
        LNK["account_linking/\nlinking · persons · consolidation\nreauth · queries · telegram · audit"]
    end
    subgraph pure["domain/ (خالص)"]
        D1["account_linking.py"]
        D2["identity_auto_link.py\nidentity_link.py"]
        D3["admin_access.py"]
        D4["password_policy.py"]
    end
    subgraph core["core/"]
        SEC["security.py (scrypt، JWT، TOTP)"]
        CH["channel.py"]
        DEP["deps.py (AdminUser, CredentialUser, …)"]
    end
    routes --> svc --> pure
    svc --> core
    LNK -->|"wallet_service.post"| W["modules/wallet"]
```

**وابستگی‌های مجاز:** طبق Import Linter، `identity` هم‌لایه‌ی `orders | payments` است و به لایه‌ی `wallet` (پایین‌تر) وابسته است (برای یکپارچه‌سازی). `identity` از `referral.service` برای ثبت معرفی هنگام ثبت‌نام استفاده می‌کند (`routes/_common._after_signup`).

---

## ۵. مدل داده

| جدول | کلید/یکتایی | نکته‌ی طراحی |
|---|---|---|
| `users` | `email` یکتا (پلتفرم‌گستر)، `referral_code` یکتا | `is_super_admin`، `admin_roles` (JSON)، `totp_secret_enc` (Fernet)، `totp_last_counter`، `allowed_ips`، `archived_at`، `person_id` |
| `identities` | `UNIQUE(provider, subject)`؛ **ایندکس یکتای جزئی** `uq_identities_one_active_telegram_per_person` (`provider='telegram' AND status='active'`) | `status` و `revoked_at` — تاریخچه حذف نمی‌شود |
| `refresh_tokens` | `token_hash` یکتا (SHA-256) | `family_id`، `channel`، `store_id` (اتصال)، `user_agent` |
| `verification_codes` | — | `purpose ∈ {email_login, telegram_link, web_handoff, identity_reauth}`، `code_hash`، `attempts`، `used_at`، `store_id` |
| `admin_invites` | `token_hash` یکتا | فقط SHA-256 توکن؛ `attempts`، `revoked_at`، `used_at` |
| `terms_acceptances` | — | `document ∈ {terms, privacy}` + `version` |
| `identity_link_reviews` | — | تعارض ایمیل/Google در انتظار تصمیم ادمین؛ `status ∈ {open, linked, dismissed}` |
| `telegram_login_sessions` | `public_id` یکتا | ورود وب با تأیید در ربات (بخش ۸.۲) |
| `trusted_devices` | `key_hash` یکتا | اعتماد **per-store**؛ `expires_at`، `revoked_at`، `uses` |
| `persons` | `public_id` یکتا (`p_…`) | `status ∈ {active, restricted, blocked, merged}`، `central_user_id`، `merged_into_id` |
| `account_link_operations` / `account_link_evidence` | `token_hash` یکتا | عملیات link/unlink/replace/merge و **شاهد** اثبات مالکیت (هرگز توکن خام نگه نمی‌دارد) |
| `account_consolidation_operations` | `idempotency_key` یکتا | `preflight` (JSON)، `source_user_ids` |
| `wallet_transfers` | — | یک ردیف به‌ازای هر انتقال با `ledger_transaction_id` |
| `account_link_audits` | — | **append-only**: `before_update/before_delete` در ORM استثنا می‌دهد |

**قیدهای ORM خودکار:** هر `User` جدید قبل از insert یک `Person` می‌گیرد و هر `Identity` جدید `person_id` کاربرش را به ارث می‌برد (`kernel/models/person.py`، hookهای `before_insert`) — صرف‌نظر از اینکه ردیف از کدام مسیر ساخته شود (سرویس، CLI، دعوت ادمین، تست).

---

## ۶. نیازمندی‌ها

> **قالب:** شناسه · الزام · اولویت · وضعیت · شاهد در کد

### ۶.۱ احراز هویت مشتری

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-IDN-F001` | ورود با ایمیل **باید** با کد ۶رقمی تک‌مصرف، اعتبار ۱۰ دقیقه و حداکثر ۵ تلاش به‌ازای هر کد انجام شود؛ کد فقط به‌صورت هش (`sha256(email+code)`) ذخیره می‌شود | P0 | `[IMPL]` | `service.request_email_code`، `consume_code`، `CODE_TTL`، `MAX_CODE_ATTEMPTS` |
| `MEL-IDN-F002` | ایمیل با `strip().lower()` نرمال شود | P1 | `[IMPL]` | `service._norm_email` |
| `MEL-IDN-F003` | ورود با رمز **باید** هر دو سطل (`email+IP`: ۱۰/۱۵ دقیقه، `email`: ۱۰۰/۱۵ دقیقه) را **پیش از** هر کار KDF بشمارد | P0 | `[IMPL]` | `routes/sign_in.password_login` |
| `MEL-IDN-F004` | برای ایمیل ناشناخته **باید** همان هزینه‌ی CPU (هش ساختگی) مصرف شود تا وجود حساب لو نرود | P0 | `[IMPL]` | `security._verify_password_sync`، `_dummy_hash` |
| `MEL-IDN-F005` | هش رمز با scrypt و پارامترهای همراه هش (`scrypt$log2N$r$p$salt$hash`)؛ ارتقای شفاف هنگام ورود (`needs_rehash`) | P1 | `[IMPL]` | `core/security.py`؛ `tests/contracts/test_password_kdf.py` |
| `MEL-IDN-F006` | تعداد KDFهای هم‌زمان **باید** کراندار باشد (۲ به‌ازای هر پردازه‌ی API ≈ ۶۴ MiB هرکدام) | P1 | `[IMPL]` | `security._KDF_SLOTS` |
| `MEL-IDN-F007` | ورود Google **باید** توکن ID را محلی (RS256، `iss`، `aud`، `exp`، `nonce`) راستی‌آزمایی کند؛ nonce در کوکی httpOnly هم‌بسته به مرورگر و **حتی هنگام شکست** مصرف شود | P0 | `[IMPL]` | `google.py`، `routes/sign_in.google_login` |
| `MEL-IDN-F008` | ورود Google برای مشتری/ادمین **باید** با دو سوئیچ مجزا (`store_login`، `admin_login`) قابل خاموش‌شدن باشد | P1 | `[IMPL]` | `sign_in.google_login` (`GOOGLE_STORE_DISABLED`، `GOOGLE_ADMIN_DISABLED`) |
| `MEL-IDN-F009` | Telegram Mini App: امضای `initData` (HMAC-SHA256 با کلید `WebAppData`) **باید** با توکن **همان** ربات راستی‌آزمایی شود؛ سن ≤ ۸۶۴۰۰ ثانیه و تاریخ آینده‌ی بیش از ۶۰ ثانیه رد شود؛ برای فروشگاه نماینده **هرگز** به توکن ربات اصلی برنمی‌گردد | P0 | `[IMPL]` | `service.verify_telegram_webapp`، `sign_in.telegram_webapp` |
| `MEL-IDN-F010` | ورود ربات: runner با `X-Bot-Secret` ثابت‌زمان شناسایی شود و فقط فروشگاه‌های هم‌نوع خودش را باز کند | P0 | `[IMPL]` | `core/channel.identify_bot`، `bot_channel` |
| `MEL-IDN-F011` | ورود ربات اصلی **باید** عضویت اجباری کانال (channel gate) را اجرا کند؛ ثبت‌نام و معرفی حفظ شود ولی نشست صادر نشود | P1 | `[IMPL]` | `sign_in.telegram_bot_login` |
| `MEL-IDN-F012` | ثبت‌نام جدید **باید** با فلگ `registration` قابل‌بستن باشد | P1 | `[IMPL]` | `flags.ensure_enabled(..., "registration")` در ورود ایمیل/Google/Telegram |
| `MEL-IDN-F013` | پذیرش شرایط (`terms`) با نسخه ثبت شود | P2 | `[IMPL]` | `service.accept_terms`، `TermsAcceptance` |

### ۶.۲ نشست و توکن

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-IDN-F020` | access-token JWT HS256 با claimهای `iss aud jti nbf exp sub chn sid typ`؛ TTL پیش‌فرض ۹۰۰ ثانیه | P0 | `[IMPL]` | `security.create_access_token` |
| `MEL-IDN-F021` | چرخش کلید امضا بدون خروج کاربران: هدر `kid` + `MELORIN_JWT_PREVIOUS_SECRETS` | P1 | `[IMPL]` | `security._signing_keys`، `decode_access_token` |
| `MEL-IDN-F022` | هر نشست **باید** به کانال و فروشگاه بسته شود و چرخش refresh **همان** اتصال را بازصادر کند؛ ردیف قدیمی بدون اتصال رد می‌شود | P0 | `[IMPL]` | `service.issue_tokens`، `rotate_refresh` |
| `MEL-IDN-F023` | استفاده‌ی مجدد از refresh چرخیده‌شده **باید** کل خانواده را ابطال و `refresh_token_reuse` ثبت کند | P0 | `[IMPL]` | `service.rotate_refresh` |
| `MEL-IDN-F024` | ارائه‌ی refresh از «خانواده‌ی کلاینت» متفاوت (user-agent بدون شماره‌ی نسخه) **باید** خانواده را ابطال کند | P1 | `[IMPL]` | `service._ua_class`، رویداد `refresh_client_mismatch` |
| `MEL-IDN-F025` | چرخش refresh برای کانال `site` **باید** از Host همان فروشگاه بیاید | P1 | `[IMPL]` | `rotate_refresh` → `site_channel(hint=)` |
| `MEL-IDN-F026` | کوکی refresh: `HttpOnly`، `SameSite=Lax`، `Secure` خارج از dev، `Path=/api/v1/auth`، عمر = `refresh_ttl_days` | P0 | `[IMPL]` | `routes/_common._set_refresh_cookie`؛ `tests/contracts/test_refresh_cookie_session.py` |
| `MEL-IDN-F027` | حساب غیرفعال یا Person مسدود (`blocked`) **نباید** نشست بگیرد | P0 | `[IMPL]` | `service.issue_tokens` |
| `MEL-IDN-F028` | فروشگاه تعلیق‌شده نشست جدید نمی‌دهد مگر برای مالکش | P1 | `[IMPL]` | `Channel.ensure_open_for` |
| `MEL-IDN-F029` | خروج (`logout`) refresh ارائه‌شده را ابطال و کوکی را حذف کند | P1 | `[IMPL]` | `sign_in.logout` |

### ۶.۳ ورود وب با تأیید در ربات Telegram (device-authorization)

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-IDN-F040` | مرورگر دو مقدار می‌گیرد: `public_id` (در لینک/QR) و `poll_token` (محرمانه؛ فقط SHA-256 ذخیره می‌شود). توکن‌ها فقط به دارنده‌ی `poll_token` و **دقیقاً یک‌بار** (قفل ردیف + گذار وضعیت) داده می‌شوند | P0 | `[IMPL]` | `channels/telegram/web.py`، `TelegramLoginSession` |
| `MEL-IDN-F041` | تطبیق عدد: یک کد دو‌رقمی صحیح + ۲ طعمه؛ حداکثر ۲ انتخاب غلط؛ ترتیب گزینه‌ها در هر فراخوانی بُر می‌خورد | P1 | `[IMPL]` | `_codes`، `choices_of`، `MAX_WRONG_CHOICES` |
| `MEL-IDN-F042` | تأیید‌های هر Telegram ID **باید** ≤ ۱۰ در ساعت باشد | P1 | `[IMPL]` | `APPROVALS_PER_HOUR` در `decide` |
| `MEL-IDN-F043` | «این من نبودم» **باید** رویداد امنیتی `tg_web_login_denied_by_user` ثبت کند | P1 | `[IMPL]` | `web.decide` |
| `MEL-IDN-F044` | سطوح اعتماد: `manual` (تطبیق عدد) · `auto` (دستگاه معتبر؛ باز کردن لینک = تأیید) · `silent` (دستگاه معتبر + **همان شبکه** (/24 یا /48) + همان خانواده‌ی مرورگر/OS + دیده‌شده در `silent_days`)؛ مالک در Telegram مطلع می‌شود (حداکثر روزی یک‌بار/دستگاه) | P1 | `[IMPL]` | `trust.level_for`، `_notify_owner` |
| `MEL-IDN-F045` | اعتماد **per-store**، با انقضای لغزان (`trust_days` پیش‌فرض ۶۰) و قابل‌ابطال با یک ضربه (`/devices`) | P1 | `[IMPL]` | `trust.remember`، `revoke_devices` |
| `MEL-IDN-F046` | حساب ادمین فقط در فروشگاه اصلی مثل مشتری وارد می‌شود؛ در غیر آن `admin_use_panel` و دستگاه معتبر آن حساب فوراً ابطال می‌شود | P0 | `[IMPL]` | `web._admin_barred`، `_silent_signin` |
| `MEL-IDN-F047` | Handoff ربات→سایت: توکن تک‌مصرف ۲ دقیقه‌ای، **بسته به همان فروشگاه** (عدم تطابق = `handoff_store_mismatch` امنیتی)؛ فقط نشست `bot` مشتری می‌تواند بسازد | P0 | `[IMPL]` | `service.create_web_handoff/redeem_web_handoff`، `account._bot_customer_claims` |
| `MEL-IDN-F048` | کلید دستگاه **باید** در کوکی `HttpOnly` سمت سرور (`melorin_dk`، `Path=/api/v1/auth/telegram/web`) باشد تا اسکریپت صفحه (و هر XSS) نتواند آن را بخواند؛ فقط SHA-256 آن در DB می‌ماند؛ کوکی بر بدنه مقدم است | P0 | `[IMPL]` | `web_router._device_key/_set_device_cookie`، `trust.key_hash_of` |

### ۶.۴ ادمین و RBAC

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-IDN-S001` | نشست ادمین **فقط** با رمز+TOTP یا Google+TOTP ساخته شود؛ ادمین بدون 2FA فعال ورود نمی‌کند (`ADMIN_2FA_REQUIRED`) | P0 | `[IMPL]` | `sign_in.password_login/google_login` |
| `MEL-IDN-S002` | هر درخواست ادمین نیازمند: کاربر فعال + `is_super_admin` + `totp_enabled` + (در صورت تنظیم) IP مجاز کاربر و IP مجاز سراسری | P0 | `[IMPL]` | `deps.auth_session`، `require_admin` |
| `MEL-IDN-S003` | TOTP: پنجره ±۱ گام (۳۰ ثانیه)، **ضد بازپخش** با `totp_last_counter`، نرمال‌سازی ارقام فارسی/عربی/فول‌ویدث، مقایسه‌ی ثابت‌زمان | P0 | `[IMPL]` | `security.totp_counter`، `sign_in._require_valid_totp` |
| `MEL-IDN-S004` | سه خطای متمایز برای 2FA: `TOTP_REQUIRED` / `TOTP_INVALID` / `TOTP_REPLAYED` (همه ۴۰۱) تا کلاینت راهنمایی دقیق بدهد | P2 | `[IMPL]` | `_require_valid_totp` |
| `MEL-IDN-S005` | نشست مشتریِ حساب ادمین **نباید** به `/admin/*` برسد (fail-closed حتی اگر روت `AdminUser` را فراموش کرده باشد) | P0 | `[IMPL]` | `deps.admin_area_guard`؛ `tests/http/test_admin_customer_session_sealed.py` |
| `MEL-IDN-S006` | نشست مشتریِ حساب ادمین **نباید** رمز/2FA/روش‌های ورود حساب را تغییر دهد (`ADMIN_USE_PANEL`) | P0 | `[IMPL]` | `deps.credential_user` |
| `MEL-IDN-S007` | حساب ادمین فقط در **فروشگاه اصلی** مشتری می‌شود؛ هرگز در فروشگاه نماینده | P0 | `[IMPL]` | `admin_access.may_shop_as_customer`، `issue_tokens` |
| `MEL-IDN-S008` | نقش‌ها: `owner manager finance support viewer`؛ هر نقش برای هر **حوزه** (`overview reports orders payments catalog infrastructure resellers customers support audit system admins self`) سطح `r` یا `rw` دارد | P0 | `[IMPL]` | `domain/admin_access.GRANTS` |
| `MEL-IDN-S009` | حوزه‌ی هر مسیر با جدول قاعده‌ی مرتب (اولین تطابق) و سطح با متد HTTP تعیین شود؛ مسیر ناشناخته به `system` (فقط owner) می‌افتد؛ نقش خالی/ناشناخته = بدون دسترسی | P0 | `[IMPL]` | `admin_access.PATH_RULES`، `area_for`، `allows` |
| `MEL-IDN-S010` | چند GET که راز فاش می‌کنند **باید** سطح write بگیرند (credentials پنل‌ادمین، service-access پنل، توکن bank-sms) | P0 | `[IMPL]` | `PATH_RULES` با `force_write` |
| `MEL-IDN-S011` | رد‌شدن نقش **باید** رویداد امنیتی `admin_area_denied` با حوزه/مسیر بسازد | P1 | `[IMPL]` | `deps.admin_area_guard` |
| `MEL-IDN-S012` | دعوت ادمین: اعتبار ۷۲ ساعت، توکن فقط SHA-256، حداکثر یک دعوت زنده به‌ازای کاربر، ۵ تلاش 2FA ناموفق ⇒ ابطال دعوت (`INVITE_LOCKED`)؛ دعوت‌شونده خودش رمز و authenticator را می‌سازد و مالک هیچ‌کدام را نمی‌بیند | P0 | `[IMPL]` | `admin_team.py`؛ `tests/http/test_admin_team_http.py` |
| `MEL-IDN-S013` | حذف/تنزل **آخرین مالک فعال** ممنوع (`LAST_OWNER`)؛ تغییر روی حساب خود ممنوع (`SELF_CHANGE_FORBIDDEN`) | P0 | `[IMPL]` | `admin_team._ensure_not_last_owner`، `_forbid_self` |
| `MEL-IDN-S014` | رمز ادمین: ۱۲–۱۲۸ نویسه، ≥۳ دسته‌ی نویسه، بدون بخش محلی ایمیل (≥۴ نویسه)، غیر رایج، غیر تکراری | P1 | `[IMPL]` | `domain/password_policy.RULES` |
| `MEL-IDN-S015` | رمز **مشتری** (`POST /me/password`) **باید** همان سیاست رمز و یک اثبات اخیر (reauth) را بخواهد | P1 | `[TARGET]` | امروز فقط طول ۸–۱۲۸ و بدون reauth (`account.set_password`) |
| `MEL-IDN-S016` | درخواست کد ایمیل **باید** سقف **به‌ازای هر ایمیل** (cooldown + سقف ساعتی) داشته باشد | P1 | `[TARGET]` | امروز فقط سطل `auth` ۳۰/دقیقه به‌ازای IP (`sign_in.auth`)؛ هر کد جدید شمارنده‌ی تلاش را از صفر می‌کند |

### ۶.۵ Person، اتصال حساب‌ها و ادغام

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-IDN-B001` | هر Person حداکثر **یک** Telegram فعال دارد؛ تعداد Google/ایمیل نامحدود | P0 | `[IMPL]` | ایندکس جزئی یکتا؛ `account_linking.decide_attach` |
| `MEL-IDN-B002` | هرگز به‌دلیل ایمیل/نام/IP/دستگاه مشترک ادغام **نشود**؛ فقط اقدام صریح، اثبات‌شده و تأییدشده | P0 | `[IMPL]` | docstring و منطق `domain/account_linking.py` |
| `MEL-IDN-B003` | اتصال یک هویت فقط با شاهدی که **مالکیت خودِ هویت** را ثابت می‌کند (`oauth_google` / `email_code` / `telegram_bot`)؛ «نشست» به‌تنهایی کافی نیست | P0 | `[IMPL]` | `PROVES_IDENTITY`، `Verdict.REFUSE_UNPROVEN` |
| `MEL-IDN-B004` | هویت فعالِ Person دیگر **هرگز** بی‌صدا جابه‌جا نشود؛ نتیجه `CONFLICT` و عملیات تعارض | P0 | `[IMPL]` | `decide_attach` |
| `MEL-IDN-B005` | جداسازی (unlink) **باید** اثبات قوی‌ترین عامل را بخواهد (رمز ▸ کد ایمیل ▸ Google ▸ کد Telegram ▸ نشست) و **آخرین روش ورود را نمی‌گیرد** | P0 | `[IMPL]` | `reauth.method_for/require`، `can_unlink` |
| `MEL-IDN-B006` | ادغام خودکار فقط وقتی: دقیقاً دو حساب فعال و غیرادمین، دست‌کم یکی «پوسته‌ی خالی»؛ حساب دارای سابقه زنده می‌ماند؛ دو پوسته ⇒ قدیمی‌تر؛ **دو حساب دارای سابقه هرگز خودکار ادغام نمی‌شوند** | P0 | `[IMPL]` | `domain/identity_auto_link.resolve`، `auto_link.py` |
| `MEL-IDN-B007` | تشخیص «پوسته» **باید** از روی شِمای ORM کشف شود (هر جدول با FK به `users.id` مگر فهرست یکبار‌مصرف) تا جدول جدید خودکار محافظت شود | P0 | `[IMPL]` | `auto_link.shell_blockers`، `DISPOSABLE_TABLES` |
| `MEL-IDN-B008` | ادغام: هویت‌ها، ایمیل، دستگاه‌های معتبر و عضویت‌ها منتقل؛ نشست‌های پوسته پایان؛ پوسته غیرفعال و **بایگانی** (حذف نمی‌شود)؛ ممیزی `identity.auto_merged` | P0 | `[IMPL]` | `auto_link.merge` |
| `MEL-IDN-B009` | یکپارچه‌سازی کیف پول: به‌ازای هر **(فروشگاه، ارز)** جدا؛ هیچ‌گاه جمع‌وبازنویسی ستون `balance` بلکه تراکنش دفتری متوازن با کلید idempotency | P0 | `[IMPL]` | `consolidation.execute` + `wallet_service.post(kind="consolidation_transfer")` |
| `MEL-IDN-B010` | موانع یکپارچه‌سازی (هر‌کدام کل عملیات را متوقف می‌کنند): مانده‌ی منفی، پرداخت `pending/awaiting_review`، سفارش در جریان، **حساب نماینده** | P0 | `[IMPL]` | `domain.plan_consolidation`، `consolidation._pending` |
| `MEL-IDN-B011` | پس از انتقال، مانده‌ی مبدأ **باید** صفر و جمع انتقال‌ها = جمع مبدأ باشد وگرنه کل عملیات `failed` شود (درون SAVEPOINT) | P0 | `[IMPL]` | `CONSOLIDATION_RECONCILE` |
| `MEL-IDN-B012` | کیف پول مبدأ حذف نمی‌شود: `status="consolidated"` و `consolidated_into_id` | P0 | `[IMPL]` | `consolidation.execute` |
| `MEL-IDN-B013` | حساب ادمین قابل یکپارچه‌سازی نیست | P0 | `[IMPL]` | `ADMIN_ACCOUNT` در `request` |
| `MEL-IDN-B014` | یکپارچه‌سازی پیش‌فرض خودکار تأیید می‌شود وقتی preflight پاک است؛ کلید اضطراری `identity_consolidation_auto_approve=false` | P1 | `[IMPL]` | `consolidation.request`، `config.py` |
| `MEL-IDN-D001` | هر `User` **باید** `person_id` و هر `Identity` **باید** `person_id` داشته باشد | P0 | `[IMPL]` | hookهای `before_insert` |
| `MEL-IDN-D002` | `account_link_audits` **باید** append-only باشد | P0 | `[IMPL]` | دو لایه: محافظ ORM (`PermissionError` در `before_update/before_delete`) + trigger پایگاه‌داده `account_link_audits_no_change` در `alembic/versions/0001_initial_baseline.py` (`_APPEND_ONLY_TABLES`) |

### ۶.۶ غیرعملکردی

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-IDN-N001` | rate-limit روت‌ها طبق جدول ۷.۲ | P0 | `[IMPL]` | `RateLimit(...)` در روترها |
| `MEL-IDN-N002` | قطع Redis ⇒ ورود ۵۰۳ (نه ۴۲۹) | P0 | `[IMPL]` | `core/ratelimit.hit` |
| `MEL-IDN-N003` | هیچ راز (رمز، توکن خام، seed TOTP) در لاگ/پاسخ/شاهد ذخیره نشود | P0 | `[IMPL]` | ذخیره‌ی فقط هش؛ `account_link_evidence` بدون توکن |
| `MEL-IDN-N004` | `dev_code` فقط در `env=development` برگردانده شود | P0 | `[IMPL]` | `request_email_code` |

---

## ۷. قرارداد API

### ۷.۱ نقشه‌ی مسیرها (پیشوند `/api/v1`)

| مسیر | روش | احراز هویت | کاربرد |
|---|---|---|---|
| `/auth/email/request-code` | POST | — | ارسال کد ورود |
| `/auth/email/verify-code` | POST | — (Host ⇒ فروشگاه) | ورود/ثبت‌نام با کد |
| `/auth/password/login` | POST | — | ورود با رمز (+TOTP برای ادمین) |
| `/auth/google/config` · `/nonce` · `POST /auth/google` | GET/POST | — | ورود Google |
| `/auth/google/start` · `/callback` · `/pending` · `/confirm` · `/cancel` | GET/POST | — | جریان redirect گوگل (و handoff) |
| `/auth/telegram/webapp` | POST | امضای initData | Mini App |
| `/auth/telegram/bot` · `/auth/telegram/link` | POST | `X-Bot-Secret` | نشست ربات / تکمیل اتصال |
| `/auth/telegram/web/sessions` · `/web/sessions/{id}/poll` · `/web/sessions/{id}/cancel` · `/web/devices/forget` | POST | — (Host ⇒ فروشگاه) | ورود وب با ربات (مرورگر) |
| `/auth/telegram/web/bot/{inspect,decide,devices,revoke}` | POST | `X-Bot-Secret` | سمت ربات |
| `/auth/telegram/oidc/{start,callback}` · `/auth/telegram/config` | GET | — | Telegram OIDC و پیکربندی عمومی |
| `/auth/web-handoff/redeem` | POST | — | تبدیل توکن handoff به نشست |
| `/auth/refresh` · `/auth/logout` | POST | کوکی یا بدنه | چرخش / خروج |
| `/auth/admin/password` | POST | ادمین | تغییر رمز ادمین |
| `/auth/admin-invite/{inspect,enroll,accept}` | POST | توکن دعوت | پذیرش دعوت |
| `/me` (GET/PATCH) · `/me/stores` | — | نشست | پروفایل و فروشگاه‌های قابل‌دید |
| `/me/link-codes/telegram` · `/me/web-handoff` | POST | `CredentialUser` / نشست bot | لینک Telegram / ورود به سایت |
| `/me/identities/{google,email}` | POST | `CredentialUser` | افزودن روش ورود |
| `/me/password` · `/me/2fa/{setup,enable}` | POST | `CredentialUser` | رمز / 2FA |
| `/identity/{me,linked-accounts,link-operations,history}` | GET | نشست | وضعیت اتصال |
| `/identity/link/{telegram/start,google,email/start,email/confirm,confirm,reject}` | POST | نشست | جریان اتصال |
| `/identity/reauth` · `/reauth/{email,telegram}/start` | GET/POST | نشست | اثبات مجدد |
| `/identity/unlink` · `/identity/consolidation` · `/consolidation-status` | POST/GET | `CredentialUser` | جداسازی / یکپارچه‌سازی |
| `/internal/identity/telegram/status` | GET | `X-Bot-Secret` | وضعیت اتصال یک Telegram ID (بدون نام/مانده) |

### ۷.۲ محدودیت نرخ

| سطل | حد | کلید |
|---|---|---|
| `auth` (همه‌ی `/auth/*`) | ۳۰ / ۶۰ ث | IP |
| ورود با رمز | ۱۰ / ۹۰۰ ث · ۱۰۰ / ۹۰۰ ث | `email+IP` · `email` |
| `admin-invite` | ۲۰ / ۳۰۰ ث | IP |
| Google start / callback | ۲۰ / ۶۰ · ۳۰ / ۶۰ | IP |
| Telegram web: start / poll / cancel / forget | ۱۰ / ۶۰ · ۱۲۰ / ۶۰ · ۳۰ / ۶۰ · ۳۰ / ۶۰ | IP |
| تأیید ورود وب | ۱۰ / ساعت | Telegram ID |
| Telegram OIDC start / callback | ۲۰ / ۶۰ · ۳۰ / ۶۰ | IP |
| web-handoff | ۱۰ / ۶۰ | کاربر |
| unlink · consolidation · reauth-start | ۱۰ / ۳۰۰ · ۵ / ۳۰۰ · ۵ / ۳۰۰ | کاربر |

### ۷.۳ مثال: ورود ادمین با رمز و TOTP

```http
POST /api/v1/auth/password/login
Content-Type: application/json

{ "email": "admin@example.com", "password": "<password>", "totp_code": "452 648" }
```

```json
{
  "access_token": "<jwt>",
  "refresh_token": "<opaque>",
  "token_type": "bearer",
  "expires_in": 900,
  "user_id": "0b8e0a6e-6c53-4f5b-9a0e-2a8f4b2e1c11",
  "is_admin": true,
  "admin_account": true,
  "channel": "admin",
  "store_id": null
}
```

نکته‌ها: کد `452 648` با فاصله/ارقام فارسی هم پذیرفته می‌شود (نرمال‌سازی). کوکی `melorin_refresh` با `HttpOnly; SameSite=Lax; Path=/api/v1/auth` ست می‌شود. ادمین `store_id=null` دارد (سراسری).

### ۷.۴ مثال‌های خطا

```json
// ۴۰۱ — بدون کد دوم
{ "error": { "code": "TOTP_REQUIRED", "message": "کد تأیید دومرحله‌ای را وارد کنید.", "correlation_id": "…" } }

// ۴۰۱ — کد درست ولی همان گام ۳۰ثانیه‌ای قبلاً مصرف شده
{ "error": { "code": "TOTP_REPLAYED", "message": "این کد دومرحله‌ای قبلاً استفاده شده است؛ کد بعدی را وارد کنید.", "correlation_id": "…" } }

// ۴۲۹ — قفل موقت حساب (email+IP)
HTTP/1.1 429   Retry-After: 60
{ "error": { "code": "ACCOUNT_LOGIN_THROTTLED", "message": "تلاش‌های ورود برای این حساب موقتاً محدود شده است.", "correlation_id": "…" } }

// ۴۰۹ — تعارض اتصال Telegram
{ "error": { "code": "IDENTITY_IN_USE", "message": "این حساب Telegram به کاربر دیگری متصل است. …",
             "details": { "operation_id": "…", "status": "conflict" }, "correlation_id": "…" } }
```

### ۷.۵ مثال: ورود وب با ربات (جریان کامل)

```http
POST /api/v1/auth/telegram/web/sessions       (مرورگر؛ Host = دامنه‌ی فروشگاه)
{ "remember": true }
```
> فروشگاه از **Host** تعیین می‌شود؛ `store_id` اختیاری فقط می‌تواند با آن موافق باشد. سرور کلید دستگاه را می‌سازد و در کوکی `melorin_dk` (`HttpOnly; SameSite=Lax; Path=/api/v1/auth/telegram/web`) می‌گذارد؛ `device_key` در بدنه فقط برای کلاینت‌های غیرمرورگری پذیرفته می‌شود.
```json
{
  "session_id": "aB3xZ9kQ1mP2",
  "poll_token": "<secret-only-this-browser-holds>",
  "bot_username": "ExampleStoreBot",
  "deeplink": "https://t.me/ExampleStoreBot?start=wl_aB3xZ9kQ1mP2",
  "qr": "data:image/svg+xml;base64,…",
  "expires_in": 180,
  "poll_interval": 2,
  "level": "manual",
  "match_code": "47"
}
```
مرورگر هر ۲ ثانیه `POST /auth/telegram/web/sessions/{id}/poll` می‌زند؛ تا زمانی که کاربر در ربات عدد `47` را از بین ۳ گزینه برنگزیده، `status` برابر `pending/scanned` است. پس از تأیید، **یک‌بار** پاسخ `status: "approved"` با `tokens` (یک `TokenPair`) می‌آید و سپس جلسه `consumed` می‌شود.

---

## ۸. چرخه‌ی عمر و ماشین حالت

### ۸.۱ نشست و خانواده‌ی refresh

```mermaid
stateDiagram-v2
    [*] --> Active: issue_tokens
    Active --> Rotated: rotate_refresh (قدیمی revoked_at)
    Rotated --> Active: توکن جدید در همان family
    Active --> FamilyRevoked: استفاده‌ی مجدد از توکن چرخیده
    Active --> FamilyRevoked: عدم تطابق خانواده‌ی user-agent
    Active --> Revoked: logout
    Active --> Expired: expires_at
    FamilyRevoked --> [*]
    Revoked --> [*]
    Expired --> [*]
```

### ۸.۲ ورود وب با ربات (`TelegramLoginSession.status`)

```mermaid
stateDiagram-v2
    [*] --> pending: create_session
    [*] --> approved: سطح silent (بدون ربات)
    pending --> scanned: bot inspect
    scanned --> approved: انتخاب صحیح عدد / دستگاه معتبر
    scanned --> denied: «این من نبودم» · ۲ انتخاب غلط · rate_limited · حساب غیرفعال · admin_use_panel
    pending --> expired: TTL (۶۰–۶۰۰ ثانیه)
    scanned --> expired: TTL
    approved --> consumed: poll موفق (یک‌بار)
    denied --> [*]
    expired --> [*]
    consumed --> [*]
```

### ۸.۳ عملیات اتصال هویت (`AccountLinkOperation.status`)

`candidate` (مظنون، بدون هیچ دسترسی) → `pending_verification` → `confirmed` | `conflict` | `rejected` | `revoked` | `expired`. نوع عملیات: `link · unlink · replace · merge`.

### ۸.۴ یکپارچه‌سازی (`AccountConsolidationOperation.status`)

```mermaid
stateDiagram-v2
    [*] --> pending_approval: preflight پاک
    [*] --> blocked: preflight با مانع
    pending_approval --> running: تأیید ادمین / خودکار
    blocked --> running: پس از رفع مانع و اجرای مجدد
    running --> completed: جمع‌ها تطبیق
    running --> failed: خطا / عدم تطبیق (SAVEPOINT برگشت)
    failed --> running: اجرای مجدد ایمن
    completed --> [*]
```

> `preflight_failed` و `cancelled` در توضیح ستون `status` مدل آمده‌اند ولی هیچ مسیر کدی آن‌ها را تولید نمی‌کند `[OPEN]` — یا حذف شوند یا پیاده‌سازی شوند.

---

## ۹. قوانین و فرمول‌ها (با مثال عددی)

### ۹.۱ سطح اعتماد دستگاه

`level_for(device, ip, label)`:
- بدون دستگاه ⇒ `manual`.
- `silent` اگر **هر چهار** شرط: `silent_days > 0` ∧ `last_seen_at` در `silent_days` اخیر (پیش‌فرض ۱۴) ∧ `network_of(last_ip) == network_of(ip)` ∧ برچسب «مرورگر · OS» برابر.
- در غیر این صورت `auto`.

**مثال:** دستگاهی با `last_ip=5.201.10.20` و برچسب «Chrome · Windows» دیروز دیده شده؛ ورود جدید از `5.201.10.99` (همان `/24`) با Chrome روی Windows ⇒ `silent` (بدون بات). همان کلید از `5.201.11.5` ⇒ `auto` (باید لینک ربات را بزند). از Firefox ⇒ `auto`.

### ۹.۲ پوسته‌ی خالی (Shell)

حساب پوسته است اگر: رمز ندارد، 2FA ندارد، ادمین نیست، **در هیچ جدولی** (به‌جز `DISPOSABLE_TABLES`) ردیفی با FK به او نیست، هیچ کیف پولی با مانده‌ی غیرصفر ندارد و هیچ `ledger_entries` ندارد.

**مثال:** کاربری با ورود Telegram ساخته شد ولی هرگز نخرید. بعد با Google وارد شد و حساب دومی ساخت؛ هنگام اتصال تعارض پیش می‌آید. حساب Telegram پوسته است و حساب Google هم پوسته ⇒ هر دو پوسته ⇒ **قدیمی‌تر** `keeper` می‌شود. اگر حساب Google یک سفارش داشت ⇒ آن `keeper` است و Telegram در آن ادغام می‌شود.

### ۹.۳ برنامه‌ی یکپارچه‌سازی (`plan_consolidation`)

| حساب | فروشگاه | ارز | مانده |
|---|---|---|---|
| مرکزی A | S1 | IRT | ۲۰۰٬۰۰۰ |
| مبدأ B | S1 | IRT | ۱۵۰٬۰۰۰ |
| مبدأ B | S2 | IRT | ۰ |
| مبدأ C | S1 | IRT | ۵۰٬۰۰۰ |

برنامه: دو انتقال `B/S1→A/S1: ۱۵۰٬۰۰۰` و `C/S1→A/S1: ۵۰٬۰۰۰`؛ مانده‌ی صفرِ `B/S2` انتقال نمی‌خواهد ولی **مسیریابی** می‌شود (`status=consolidated`). مانده‌ی نهایی A در S1 = ۴۰۰٬۰۰۰. جمع منتقل‌شده (۲۰۰٬۰۰۰) باید برابر `total_before` مبدأها (۲۰۰٬۰۰۰) باشد.

اگر C مانده‌ی `-۱۰٬۰۰۰` (بدهی) داشت ⇒ مانع `negative_balance` و **هیچ** انتقالی انجام نمی‌شود؛ حساب‌ها متصل می‌مانند.

---

## ۱۰. هم‌زمانی، تکرارپذیری و خطا

| موضوع | سازوکار |
|---|---|
| مسابقه‌ی تغییر رمز و ورود | KDF **خارج** از قفل ردیف؛ سپس `with_for_update` و تطبیق مجدد هش (فقط همان اعتبارنامه‌ای که راستی‌آزمایی شد پذیرفته می‌شود) — `tests/postgres/test_identity_password_races_postgres.py` |
| چرخش refresh | `SELECT … FOR UPDATE` روی توکن؛ ابطال قبل از صدور جایگزین |
| مصرف کد | `FOR UPDATE` روی آخرین کد باز؛ شمارش تلاش در همان ردیف |
| تأیید ورود وب | قفل ردیف نشست؛ گذار وضعیت تک‌مصرف |
| یکپارچه‌سازی | کلید `consolidate:{person}:{key}` یکتا ⇒ تکرار همان پاسخ؛ فقط یک عملیات باز به‌ازای Person؛ قفل Person و کیف‌پول‌ها؛ `begin_nested()` برای اتمیک بودن |
| تعارض لینک | `IdentityLinkReview` + `AccountLinkOperation(status=conflict)`؛ جاروی worker (`identity_auto_link_job` هر ۱۰ دقیقه) بررسی‌های بازِ قابل‌حل را می‌بندد |

---

## ۱۱. پیکربندی

| تنظیم (`MELORIN_…`) | پیش‌فرض | اثر |
|---|---|---|
| `JWT_SECRET`، `JWT_PREVIOUS_SECRETS` | — | امضا و چرخش |
| `JWT_ACCESS_TTL_SECONDS` | ۹۰۰ | عمر access |
| `REFRESH_TTL_DAYS` | ۳۰ | عمر refresh و کوکی |
| `ENCRYPTION_KEY(_PREVIOUS)` | — | seed TOTP و رازها |
| `TELEGRAM_WEB_LOGIN_TTL_SECONDS` | ۱۸۰ (۶۰–۶۰۰) | عمر درخواست ورود وب |
| `TELEGRAM_WEB_LOGIN_NUMBER_MATCH` | true | تطبیق عدد |
| `TELEGRAM_WEB_LOGIN_TRUST_DAYS` | ۶۰ (۰=خاموش) | عمر اعتماد دستگاه |
| `TELEGRAM_WEB_LOGIN_SILENT_DAYS` | ۱۴ | پنجره‌ی ورود بی‌صدا |
| `IDENTITY_AUTO_LINK` | true | ادغام خودکار پوسته‌ها |
| `IDENTITY_CONSOLIDATION_AUTO_APPROVE` | true | تأیید خودکار یکپارچه‌سازی |
| `MAIN_BOT_SECRET` / `RESELLER_BOT_SECRET` / `BOT_SERVICE_SECRET` | — | هویت runnerها |
| `GOOGLE_CLIENT_ID` + تنظیمات ادمین (`store_login`، `admin_login`، redirect) | — | Google |
| تنظیم ادمین «allowlist IP» | خاموش | IP مجاز سراسری ادمین |
| فلگ `registration` | روشن | بستن ثبت‌نام |

---

## ۱۲. رویدادها، outbox و jobها

| مورد | جزئیات |
|---|---|
| رویدادهای امنیتی (`security_events`) | `login_failed`، `totp_failed`، `totp_replay`، `refresh_token_reuse`، `refresh_client_mismatch`، `admin_area_denied`، `admin_credential_change_refused`، `identity_link_conflict`، `link_conflict`، `handoff_store_mismatch`، `identity_unlink_reauth_failed`، `identity_auto_merged`، `tg_web_login_*` (denied_by_user، wrong_code، rate_limited، device_mismatch، admin_refused، inactive_account) |
| ممیزی (`audit_events`) | `admin.login`، `identity.created/linked/auto_merged`، `user.password_set`، `user.2fa_enabled`، `admin.password_changed`، `tg_web_login.started/approved/denied`، `auth.web_handoff_*` |
| outbox | `notification.send` برای کد reauth Telegram (kind `identity_reauth`، dedup `identity_reauth:{user}:{code}`) |
| jobها | `identity_auto_link_job` (۱۰ دقیقه)، `telegram_login_gc_job` (۳۰ دقیقه؛ `purge_old` نشست‌های قدیمی‌تر از ۱ روز)، `privacy_retention_job` (حذف کدهای تأیید قدیمی‌تر از `privacy.verification_code_retention_days`=۷) |

---

## ۱۳. معیار پذیرش (Given / When / Then)

**A1 — بازپخش TOTP**
> *Given* ادمینی که ۳۰ ثانیه پیش با کد `123456` وارد شد؛ *When* همان کد را دوباره در ورود جدید می‌فرستد؛ *Then* `401 TOTP_REPLAYED` و رویداد `totp_replay`؛ نشستی صادر نمی‌شود.

**A2 — سرقت refresh**
> *Given* refresh-token `R1` که یک‌بار چرخیده و `R2` صادر شده؛ *When* مهاجم `R1` را ارائه می‌کند؛ *Then* `401 INVALID_REFRESH`، **تمام** توکن‌های همان خانواده ابطال می‌شوند (از جمله `R2`) و `refresh_token_reuse` ثبت می‌شود.

**A3 — نشست ربات اصلی روی فروشگاه نماینده**
> *Given* توکن `chn=bot, sid=<main>`؛ *When* `GET /stores/<reseller>/…`؛ *Then* `403 CHANNEL_MISMATCH` پیش از هر کوئری. (فقط مسیرهای «مالک» (`OwnerCtx`) برای **مالک واقعی** از طریق هاب فروشگاه اصلی مجازند.)

**A4 — ادمین با نشست Telegram**
> *Given* حساب ادمین که در ربات اصلی مثل مشتری وارد شده؛ *When* `POST /me/password`؛ *Then* `403 ADMIN_USE_PANEL`؛ *And* رویداد `admin_credential_change_refused`.

**A5 — نقش پشتیبانی**
> *Given* ادمین با نقش `support`؛ *When* `POST /admin/orders/{id}/…` (نوشتن در حوزه‌ی `orders`)؛ *Then* `403 ADMIN_ROLE_FORBIDDEN` با `details.area="orders"` و رویداد `admin_area_denied`. *And* `GET /admin/orders` مجاز است (سطح `r`).

**A6 — آخرین مالک**
> *Given* فقط یک مالک فعال؛ *When* تنزل نقشش؛ *Then* `409 LAST_OWNER`.

**A7 — جداسازی آخرین روش ورود**
> *Given* Person با تنها یک هویت فعال؛ *When* `POST /identity/unlink` با اثبات صحیح؛ *Then* رد (`last_login_method`).

**A8 — ادغام دو حساب دارای سابقه**
> *Given* دو حساب هرکدام یک سفارش و تعارض ایمیل؛ *When* کد ایمیل تأیید می‌شود؛ *Then* **ادغام خودکار انجام نمی‌شود**؛ `409 IDENTITY_LINK_REVIEW` و بررسی برای ادمین باز می‌ماند.

**A9 — یکپارچه‌سازی با بدهی**
> *Given* حساب مبدأ با مانده‌ی `-۱۰٬۰۰۰`؛ *When* درخواست یکپارچه‌سازی؛ *Then* وضعیت `blocked` با `blockers=[{code:"negative_balance"}]` و بدون هیچ ردیف `ledger_transactions` جدید.

### تست‌های موجود (شواهد ادعای قرارداد)

`tests/contracts/test_admin_2fa_security.py` · `test_password_kdf.py` · `test_refresh_cookie_session.py` · `test_google_signin.py` · `test_identity_reviews.py` · `test_telegram_web_login_bot.py` · `test_telegram_oidc_hardening.py` · `tests/http/test_identity_sign_in_http.py` · `test_identity_account_http.py` · `test_identity_linking_http.py` · `test_identity_consolidation_http.py` · `test_identity_reauth_strong_http.py` · `test_admin_team_http.py` · `test_authz_matrix.py` · `test_admin_customer_session_sealed.py` · `tests/service/test_channel_binding.py` · `test_account_linking_service.py` · `test_identify_auto_link.py` · `tests/unit/test_account_linking_rules.py` · `test_auth_hardening.py` · `test_telegram_web_login.py` · `tests/postgres/test_identity_password_races_postgres.py`.

---

## ۱۴. شکاف‌ها و طراحی هدف

> پروژه منتشر نشده؛ همه‌ی موارد زیر بدون نگرانی سازگاری قابل اجراست.

| # | شکاف (شاهد) | ریسک | طراحی هدف | اولویت |
|---|---|---|---|---|
| I1 | `POST /me/password` بدون reauth و با سیاست ضعیف‌تر (`account.set_password`، `SetPassword.min_length=8`) | سرقت نشست ⇒ تعیین رمز ⇒ ورود دائمی از هر دستگاه (مسیر `/auth/password/login`) | الزام `reauth.require` و اعمال `password_policy` برای همه‌ی نقش‌ها؛ ابطال سایر نشست‌ها پس از تغییر رمز | P1 |
| I2 | درخواست کد ایمیل فقط per-IP (۳۰/دقیقه)؛ هر کد جدید شمارنده‌ی ۵ تلاش را صفر می‌کند | ایمیل‌بمبی و جست‌وجوی تصادفی کد از چند IP | سقف per-email (مثلاً cooldown ۶۰ ثانیه، ۵/ساعت) و شمارنده‌ی تلاش به‌ازای ایمیل (نه به‌ازای کد)؛ طول کد/نرخ مناسب | P1 |
| I3 | تطبیق عدد فقط ۳ گزینه و ۲ تلاش (`_codes`، `MAX_WRONG_CHOICES=2`) ⇒ حدس تصادفیِ کاربر ناآگاه ≈ ۲/۳ | فیشینگ «لینک را برای قربانی بفرست» | گزینه‌ی بیشتر (≥۵) و حداکثر ۱ تلاش؛ نمایش IP/کشور در ربات (امروز فقط device label)؛ بدون retry پس از غلط | P1 |
| I4 | ورود `silent` فقط با کلید دستگاه + همان شبکه + همان خانواده‌ی مرورگر؛ کلید در کوکی HttpOnly است (**کاهش‌یافته**)، ولی دستگاه/کوکی دزدیده‌شده از همان شبکه بدون هیچ مرحله‌ی تأیید نشست می‌گیرد؛ و کلیدِ بدنه برای غیرمرورگرها پذیرفته می‌شود | سرقت فیزیکی/بدافزاری دستگاه ⇒ ورود بی‌اطلاع تا ۶۰ روز (فقط اعلان Telegram) | کوتاه‌کردن `silent_days`، اعلان فوری با دکمه‌ی «این من نبودم» و ابطال یک‌ضربه‌ای (امروز موجود)، بررسی حذف مسیر `device_key` بدنه برای کانال `site`، ثبت مکان تقریبی | P3 |
| I5 | وضعیت‌های مرده‌ی `preflight_failed/cancelled` | سردرگمی | حذف یا پیاده‌سازی (لغو توسط کاربر/ادمین) | P2 |
| I6 | یکپارچه‌سازی خودکار تأیید می‌شود (پیش‌فرض) و پول جابه‌جا می‌کند | اگر ادعای «یک آدم» اشتباه باشد، پول به حساب دیگری می‌رود | تأیید دومرحله‌ای (OTP ایمیل/Telegram به **هر دو** حساب) یا دوره‌ی انتظار قابل‌لغو (مثلاً ۲۴ ساعت)؛ سقف مبلغ برای خودکار | P1 |
| I7 | توکن refresh ممکن است در بدنه‌ی JSON و کوکی هر دو بیاید (`RefreshRequest`) | افشا در لاگ کلاینت | حذف مسیر بدنه برای کانال `site`؛ فقط کوکی | P2 |
| I8 | `PATCH /me` فیلدها را با `setattr` عمومی می‌نویسد | امروز امن (فقط `display_name`,`locale`)؛ با افزودن فیلد ریسک mass-assignment | نگاشت صریح فیلدها (allowlist) | P2 |
| I9 | `locale` بدون اعتبارسنجی مقدار مجاز | داده‌ی نامعتبر در UI | enum (`fa`,`en`,…) | P2 |

### ۱۴.۱ طراحی هدف (خلاصه)

- **Bounded context «Identity & Access»** با دستورهای عمومی: `Authenticate`, `RotateSession`, `RevokeSession`, `GrantAdminRole`, `LinkIdentity`, `UnlinkIdentity`, `ConsolidatePerson` — هیچ ماژول دیگری مدل `User/Identity` را مستقیم نمی‌نویسد.
- **Person Graph** به‌عنوان context جدا (تعریف‌شده در [`../../09-target-architecture-and-module-contracts.md`](../../09-target-architecture-and-module-contracts.md)) با قرارداد: `link / unlink / preflight / consolidate`.
- **رویدادهای دامنه‌ی نسخه‌دار:** `identity.linked`، `identity.unlinked`، `person.consolidated`، `session.revoked` در رجیستری رویداد.
- **جدول جلسات (sessions)** مستقل از refresh برای نمایش «دستگاه‌های من» و ابطال تکی (امروز فقط خانواده‌ی refresh وجود دارد).

---

## ۱۵. تصمیم‌های باز

| # | سؤال | چرا از کد معلوم نیست |
|---|---|---|
| OD-IDN-1 | آیا ورود با رمز برای مشتری یک ویژگی محصولی است یا فقط برای حساب‌های ایمیل‌دار قدیمی؟ | کد هر دو را پشتیبانی می‌کند؛ هدف محصولی مستند نیست |
| OD-IDN-2 | مدت نگهداری `security_events`/`audit_events`؟ | `privacy_retention_job` کدهای تأیید و outbox را پاک می‌کند؛ سیاست ممیزی مشخص نیست |
| OD-IDN-3 | آیا یک Person می‌تواند در چند فروشگاه نماینده **حساب جدا** داشته باشد و کیف پول‌ها هرگز ادغام نشوند؟ | `plan_consolidation` هر (فروشگاه، ارز) را جدا نگه می‌دارد؛ سیاست کسب‌وکاری صریح نیست |
| OD-IDN-4 | آیا ورود ادمین با Telegram OIDC (غیر از Google) هدف است؟ | `channels/telegram/oidc*.py` موجود؛ کاربرد ادمین مشخص نیست |
