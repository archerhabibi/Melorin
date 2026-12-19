# ماژول ۰۲ — کیف پول و دفتر مالی (Wallet & Ledger)

> **پایه‌ی کد:** `main@d35107cf`
> **کد:** `modules/wallet/` (`service.py` ۳۴۳ خط، `router.py`، `queries.py`، `schemas.py`) · `domain/ledger.py` · `domain/debt.py` · `domain/currency.py` · `domain/commission.py` · `kernel/models/wallet.py`
> **تضمین‌های پایگاه‌داده:** `alembic/versions/0001_initial_baseline.py` (trigger‌های append-only و تراز)
> **مصرف‌کنندگان:** orders (پرداخت/استرداد)، payments (شارژ/استرداد شارژ)، referral، loyalty، reseller (شارژ دستی)، identity (یکپارچه‌سازی)، worker (ممیزی)
> **شناسه‌ها:** `MEL-WAL-<نوع><NNN>` (طبق [README](../README.md))

---

## ۱. هدف و دامنه

این ماژول **تنها مالک «حقیقت مالی»** ملورین است:

- **دفتر مالی دوطرفه (double-entry)**، فقط‌افزودنی (append-only) و idempotent.
- **کیف پول** به‌ازای `(کاربر، فروشگاه، نوع، ارز)` که فقط **تصویر محاسبه‌شده** (projection) از دفتر است، نه منبع حقیقت.
- **سقف بدهی نماینده** (debt limit) و قاعده‌ی «فروش تا کجا مجاز است».
- **برگشت (reversal)** جبرانی بدون ویرایش تاریخچه.
- **ممیزی فقط‌خواندنی** تراز و انحراف.

### ۱.۱ خارج از دامنه
| موضوع | مالک |
|---|---|
| تصمیم اینکه *چه وقت* پولی جابه‌جا شود (تأیید پرداخت، تکمیل سفارش، …) | payments / orders / referral / loyalty — این ماژول فقط **اجرای حسابداری** را انجام می‌دهد |
| امتیاز باشگاه مشتریان (واحد «امتیاز») | `loyalty` (دفتر امتیاز جدا؛ فقط جایزه‌ی پولی از این ماژول عبور می‌کند) |
| تبدیل ارز | **وجود ندارد** (عمداً): `CURRENCY_MISMATCH` در هر ناهمخوانی |
| برداشت/تسویه با مشتری یا نماینده (payout) | پیاده‌سازی نشده است `[OPEN]` |

---

## ۲. ذی‌نفعان و سناریوها

| بازیگر | سناریو |
|---|---|
| **مشتری** | شارژ کیف پول، خرید با کیف پول، مشاهده‌ی مانده و تاریخچه‌ی `GET /stores/{id}/wallet(/transactions)` |
| **نماینده** | هزینه‌ی هر فروش از کیف پول **خودش در فروشگاه اصلی** کسر می‌شود (تا سقف بدهی)؛ شارژ دستی کیف پول مشتریانش |
| **ادمین مالی** | تأیید پرداخت (⇒ شارژ)، استرداد (⇒ برگشت جبرانی)، مشاهده‌ی ممیزی |
| **سیستم** | ممیزی شبانه‌ی دفتر؛ ساخت تراکنش‌های پاداش/کمیسیون/جایزه |

---

## ۳. واژگان

| واژه | معنا |
|---|---|
| **Wallet** | ردیف `wallets` یکتا به‌ازای `(user, store, kind="customer", currency)`؛ `balance` عدد صحیح (کوچک‌ترین واحد ارز) |
| **Account (حساب دفتری)** | رشته‌ی نام‌دار در `ledger_entries.account`: `wallet:{id}` یا حساب‌های فروشگاه (جدول ۵.۱) |
| **Posting** | یک سطر قبل از ذخیره: `(مبلغ علامت‌دار، wallet یا account، min_balance)` |
| **Transaction** | `ledger_transactions`: گروهی از سطرها که **جمع مبالغشان صفر** است |
| **Idempotency key** | کلید یکتای `idempotency_key` — تکرار یک عملیات همان تراکنش را برمی‌گرداند |
| **Reversal** | تراکنش جبرانی با `reverses_id`؛ هر تراکنش حداکثر یک‌بار برگشت می‌خورد |
| **Debt limit** | عدد مثبتِ حداکثر بدهی مجاز نماینده؛ کف مانده‌ی نماینده = `−debt_limit` |
| **Consolidated wallet** | کیف پول مبدأ پس از یکپارچه‌سازی Person؛ دیگر استفاده نمی‌شود و به مقصد اشاره می‌کند |

**قرارداد علامت:** مبلغ **مثبت = اعتبار (credit) به حساب**، **منفی = بدهکار (debit)**. برای کیف پول مشتری: شارژ `+`، خرج `−`.

---

## ۴. معماری داخلی

```mermaid
flowchart LR
    subgraph callers["فراخوان‌ها"]
        ORD["orders\npay_with_wallet · _refund"]
        PAY["payments\nmark_succeeded · refund · provisional"]
        REF["referral\ncommissions"]
        LOY["loyalty\nredemption"]
        RES["reseller\nadjust_customer_wallet_core"]
        IDN["identity\nconsolidation"]
    end
    subgraph w["modules/wallet/service.py"]
        GW["get_wallet\n(+ مسیریابی consolidated)"]
        LK["lock_wallets\n(ترتیب ثابت)"]
        POST["post(kind, key, postings)"]
        REV["reverse(tx, key)"]
        AUD["ledger_audit"]
    end
    subgraph dom["domain/ (خالص)"]
        L["ledger.py\nvalidate_balanced · apply_to_balance · reversal"]
        D["debt.py\ncan_afford · state"]
        C["currency.py"]
    end
    DB[("wallets\nledger_transactions\nledger_entries")]
    EV["outbox: wallet.changed"]
    callers --> GW --> POST
    callers --> POST
    callers --> REV
    POST --> LK --> DB
    POST --> L
    ORD --> D
    POST --> EV
    WRK["worker.ledger_audit_job"] --> AUD --> DB
```

**قانون لایه‌ای:** `wallet` در پایین‌ترین لایه‌ی ماژول‌هاست (`vpn_accounts | wallet | webhooks | …`)؛ بنابراین فقط به `core/kernel/domain` وابسته است و هیچ ماژول بالاتر را نمی‌شناسد. تمام فراخوان‌ها از بالا می‌آیند.

---

## ۵. مدل داده

### ۵.۱ جداول

| جدول | ستون‌های کلیدی | قیود |
|---|---|---|
| `wallets` | `user_id, store_id, kind, currency, balance (BigInteger), status, consolidated_into_id` | `UNIQUE(user_id, store_id, kind, currency)`؛ `CHECK status IN ('active','consolidated')` |
| `ledger_transactions` | `kind, idempotency_key, store_id, order_id, payment_id, reverses_id, actor_id, currency, memo` | `UNIQUE(idempotency_key)`؛ **ایندکس یکتای جزئی** `uq_ledger_transactions_reverses_id` (هر تراکنش حداکثر یک‌بار برگشت)؛ `CHECK reverses_id IS NULL OR reverses_id <> id` |
| `ledger_entries` | `transaction_id, account, wallet_id, amount, balance_after` | `CHECK amount <> 0`؛ `balance_after` فقط برای سطرهای کیف‌پولی پر می‌شود |

### ۵.۲ تضمین‌های سطح پایگاه‌داده (PostgreSQL)

| تضمین | مکانیزم | شاهد |
|---|---|---|
| `ledger_entries` و `ledger_transactions` **append-only** | trigger `BEFORE UPDATE OR DELETE` که استثنا می‌دهد | baseline `_APPEND_ONLY_TABLES` |
| **هر تراکنش تراز است** | `CONSTRAINT TRIGGER ledger_entries_balanced … DEFERRABLE INITIALLY DEFERRED` — در لحظه‌ی COMMIT جمع سطرهای هر تراکنش را می‌سنجد (کد خطا `23514`) | baseline `_ledger_balance_guard` |

> روی SQLite (تست‌های واحد) trigger تراز وجود ندارد؛ `domain.ledger.validate_balanced` جایگزین است.

### ۵.۳ کاتالوگ حساب‌های دفتری (`account`)

| الگوی حساب | معنا | سازنده |
|---|---|---|
| `wallet:{wallet_id}` | کیف پول کاربر | `acc_wallet` |
| `store:{S}:revenue` | درآمد فروشگاه S (برای فروشگاه نماینده: فروش به مشتری؛ برای فروشگاه اصلی: هزینه‌ی نمایندگی) | `acc_revenue` |
| `store:{S}:topup:{provider}` | حساب میانی مقصد پرداخت (پولی که روی حساب فروشنده نشسته) | `acc_store_topup` |
| `store:{S}:reseller_cash` | نقدی که نماینده مستقیم از مشتری گرفته (شارژ دستی) | `acc_reseller_cash` |
| `store:{S}:referral_expense` | هزینه‌ی پاداش/کمیسیون معرفی | `acc_referral_expense` |
| `store:{S}:loyalty_expense` | هزینه‌ی جوایز باشگاه | `acc_loyalty_expense` |

### ۵.۴ کاتالوگ انواع تراکنش (`kind`) و کلید idempotency

| `kind` | کلید | سطرها (علامت = اثر روی حساب) | `min_balance` | سازنده |
|---|---|---|---|---|
| `topup` | `payment:{payment_id}` | `topup:{provider}` ‎−A ؛ `wallet` ‎+A | — | `payments.mark_succeeded` |
| `topup_refund` | `payment:{id}:refund` (یا `…:provisional_revoke`) | **برگشت** `topup` | `None` | `payments.refund`، `provisional.revoke` |
| `purchase` | `order:{order_id}:payment` | `wallet(مشتری)` ‎−T ؛ `revenue(S)` ‎+T | `0` | `orders.pay_with_wallet` |
| `reseller_cost` | `order:{id}:reseller_cost` | `wallet(مالک، فروشگاه اصلی)` ‎−C ؛ `revenue(Main)` ‎+C | `−debt_limit` | `orders.pay_with_wallet` |
| `refund` | `order:{id}:refund` | برگشت `purchase` | `None` | `orders._refund` |
| `reseller_cost_refund` | `order:{id}:reseller_cost_refund` | برگشت `reseller_cost` | `None` | `orders._refund` |
| `reseller_manual_topup` / `reseller_manual_correction` | `reseller-adjust:{S}:{idempotency_key}` | `wallet(مشتری)` ‎+A ؛ `reseller_cash(S)` ‎−A | `0` | `reseller.adjust_customer_wallet_core` |
| `referral_signup_reward` / `referral_commission` | `referral:{order_id}:{signup_reward|commission}` | `wallet(معرف)` ‎+P ؛ `referral_expense(S)` ‎−P | — | `referral.commissions` |
| `commission_reversal` | `commission_reversal:{commission_id}` | `wallet(معرف)` ‎−take ؛ `referral_expense(S)` ‎+take | `0` | `referral.on_order_refunded` |
| `loyalty_reward` | `loyalty:redeem:{redemption_id}` | `wallet` ‎+V ؛ `loyalty_expense(S)` ‎−V | — | `loyalty.redemption` |
| `consolidation_transfer` | `consolidation:{op_id}:{src_wallet}` | `wallet(مبدأ)` ‎−B ؛ `wallet(مقصد)` ‎+B | `0` (مبدأ) | `identity.consolidation` |
| `reversal` (پیش‌فرض `reverse()`) | به‌انتخاب فراخوان | نقیض تراکنش اصلی | `None` | `wallet.reverse` |

---

## ۶. نیازمندی‌ها

> **قالب:** شناسه · الزام · اولویت · وضعیت · شاهد

### ۶.۱ صحت دفتر

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-WAL-F001` | هر تراکنش **باید** حداقل یک سطر داشته باشد، مبالغ **عدد صحیح** غیرصفر باشند و **جمعشان صفر** باشد | P0 | `[IMPL]` | `domain/ledger.validate_balanced` (`LEDGER_EMPTY/NOT_INTEGER/ZERO_LINE/UNBALANCED`) |
| `MEL-WAL-F002` | تراز بودن **باید** در پایگاه‌داده هم اجبار شود تا نویسنده‌ای که از `post` عبور کند نتواند تراکنش ناترازی commit کند | P0 | `[IMPL]` | trigger مؤخر `ledger_entries_balanced` (PostgreSQL) |
| `MEL-WAL-F003` | دفتر **باید** append-only باشد (UPDATE/DELETE روی `ledger_entries/ledger_transactions` رد شود) | P0 | `[IMPL]` | trigger baseline |
| `MEL-WAL-F004` | تمام مبالغ **باید** عدد صحیح (کوچک‌ترین واحد ارز) باشند؛ هیچ ممیز شناوری در دفتر نیست | P0 | `[IMPL]` | `BigInteger`؛ `LEDGER_NOT_INTEGER` |
| `MEL-WAL-F005` | `wallet.balance` **باید** برابر جمع سطرهای دفتر آن کیف پول باشد (تصویر محاسبه‌شده) | P0 | `[PART]` | در `post` هم‌زمان به‌روز می‌شود و `ledger_audit` روزانه انحراف را می‌گیرد؛ **قید DB** برای آن نیست (G-W4) |
| `MEL-WAL-F006` | سطر کیف‌پولی **باید** `balance_after` را ثبت کند تا تاریخچه بدون بازمحاسبه قابل نمایش باشد | P1 | `[IMPL]` | `post` |
| `MEL-WAL-F007` | تکرار `post` با همان `idempotency_key` **باید** همان تراکنش را برگرداند و هیچ سطر/اثری نسازد | P0 | `[IMPL]` | `find_tx`؛ `IntegrityError` ⇒ بازخوانی |
| `MEL-WAL-F008` | استفاده‌ی مجدد از یک کلید با **محتوای متفاوت** **باید** خطای صریح بدهد | P0 | `[PART]` | فقط در مسیر شارژ دستی نماینده (`IDEMPOTENCY_KEY_REUSE`)؛ `wallet.post` عمومی بی‌صدا تراکنش قدیمی را برمی‌گرداند (G-W1) |
| `MEL-WAL-F009` | هر تراکنش حداکثر **یک‌بار** برگشت بخورد، حتی با کلید دیگر یا رقابت دو فراخوان | P0 | `[IMPL]` | `find_reversal` + `uq_ledger_transactions_reverses_id` |
| `MEL-WAL-F010` | برگشت **باید** سطرها را نقیض کند، `reverses_id` بگذارد، **تاریخچه را تغییر ندهد** و مجاز باشد مانده را منفی کند (`min_balance=None`) | P0 | `[IMPL]` | `reverse`، `domain.ledger.reversal` |
| `MEL-WAL-F011` | واحد پول همه‌ی کیف پول‌های یک تراکنش **باید** با `currency` تراکنش برابر باشد؛ تبدیل خودکار ممنوع | P0 | `[IMPL]` | `post` ⇒ `CURRENCY_MISMATCH`؛ `domain/currency.py` |
| `MEL-WAL-F012` | ارزهای مجاز: `IRT IRR USD EUR USDT AED TRY XTR` | P1 | `[IMPL]` | `currency.ALLOWED` |

### ۶.۲ موجودی و هم‌زمانی

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-WAL-C001` | کسر از کیف پول **باید** زیر قفل ردیف و با بررسی `min_balance` انجام شود؛ کمبود ⇒ `402 INSUFFICIENT_FUNDS` | P0 | `[IMPL]` | `post` → `apply_to_balance` |
| `MEL-WAL-C002` | قفل چند کیف پول **باید** با ترتیب یکسان (`ORDER BY id` ≡ `sorted(str(uuid))`) گرفته شود تا بن‌بست پیش نیاید | P0 | `[IMPL]` | `lock_wallets` (invariant V-29) |
| `MEL-WAL-C003` | ساخت کیف پول جدید هنگام رقابت **باید** یکتا بماند (SAVEPOINT + `IntegrityError` ⇒ بازخوانی) | P1 | `[IMPL]` | `get_wallet` |
| `MEL-WAL-C004` | درج تراکنش در `SAVEPOINT` انجام شود تا رقابت دو درخواست با یک کلید، تراکنش بیرونی را خراب نکند | P0 | `[IMPL]` | `post` (`begin_nested`) |
| `MEL-WAL-C005` | هر تغییر مانده **باید** رویداد outbox `wallet.changed` تولید کند (`wallet_id, user_id, store_id, amount, balance, kind`) | P1 | `[IMPL]` | `post` ⇒ `events.WALLET_CHANGED` |

### ۶.۳ نماینده و سقف بدهی

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-WAL-B001` | هزینه‌ی نمایندگی **باید** از کیف پول **مالک در فروشگاه اصلی** کسر شود، نه از کیف پول فروشگاه نماینده | P0 | `[IMPL]` | `orders.pay_with_wallet` |
| `MEL-WAL-B002` | فروش مجاز است فقط اگر `balance > −debt_limit` **و** `balance − cost ≥ −debt_limit` | P0 | `[IMPL]` | `domain/debt.can_afford` |
| `MEL-WAL-B003` | سقف بدهی **فقط** برای هزینه‌ی نمایندگی است؛ خریدهای شخصی مالک (`purchase`) هرگز زیر صفر نمی‌روند | P0 | `[IMPL]` | `min_balance`: `0` برای purchase، `−debt_limit` برای reseller_cost |
| `MEL-WAL-B004` | وضعیت بدهی `ok/near/reached`؛ آستانه‌ی `near` = `debt.near_ratio` (پیش‌فرض ۰٫۸) و **رویداد `reseller.debt`** هنگام `near/reached` | P1 | `[IMPL]` | `debt.state`، `pay_with_wallet` |
| `MEL-WAL-B005` | هر دو بررسی (مانده‌ی مشتری و سقف بدهی) **باید** قبل از **هرگونه** کسر، زیر قفل انجام شود | P0 | `[IMPL]` | `pay_with_wallet` (`lock_wallets` سپس `can_afford`) |
| `MEL-WAL-B006` | شارژ/اصلاح دستی مشتری توسط نماینده: مشتری باید عضو **فعال** همان فروشگاه باشد؛ مقابل‌حساب فقط `reseller_cash` همان فروشگاه؛ اصلاح منفی نباید مانده را منفی کند؛ `idempotency_key` اجباری (۸–۱۰۰ نویسه) | P0 | `[IMPL]` | `reseller/routes/customers.py` |
| `MEL-WAL-B007` | شارژ دستی **باید** سقف مبلغ قابل‌پیکربندی (`reseller.manual_topup_max`) داشته باشد | P1 | `[PART]` | کلید خوانده می‌شود ولی در `settings_store.DEFAULTS` مقدار پیش‌فرض ندارد ⇒ بدون سقف مگر `MAX_MONEY=10¹³` (G-W3) |
| `MEL-WAL-B008` | API ماشینی نماینده برای شارژ دستی نیازمند scope `customers:wallet:write` | P0 | `[IMPL]` | `public_api.api_customer_wallet` |

### ۶.۴ مسیریابی پس از یکپارچه‌سازی Person

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-WAL-R001` | پس از یکپارچه‌سازی، حساب‌های Person **باید** به کیف پول حساب مرکزی مسیریابی شوند؛ وجهِ هنوز موجود در کیف فعالِ خود حساب پنهان نشود | P0 | `[IMPL]` | `get_wallet(route=True)`، `_central_wallet` |
| `MEL-WAL-R002` | برگشت یک تراکنش قدیمی **باید** کیف پول‌های `consolidated` را تا مقصد فعالِ هم‌نوع (فروشگاه/ارز/نوع) و هم‌Person دنبال کند؛ مسیر چرخه‌ای/ناهمخوان ⇒ `WALLET_ROUTE_INVALID`؛ تغییر مسیر هنگام انتظار ⇒ تا ۳ بار تلاش مجدد سپس `WALLET_ROUTE_CHANGED` | P0 | `[IMPL]` | `_lock_reversal_wallets` |
| `MEL-WAL-R003` | کیف پول‌ها **هرگز** میان فروشگاه‌ها یا ارزها ادغام نمی‌شوند | P0 | `[IMPL]` | `plan_consolidation`؛ کلید یکتای `wallets` |

### ۶.۵ ممیزی

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-WAL-A001` | ممیزی فقط‌خواندنی **باید** سه چیز را بسنجد: تراکنش ناتراز، انحراف مانده‌ی کیف‌پول از جمع دفتر، و ناهمخوانی برگشت با اصل | P0 | `[IMPL]` | `wallet.ledger_audit` |
| `MEL-WAL-A002` | ممیزی **باید** هر شب اجرا شود و یافته را با لاگ `error` («LEDGER AUDIT FAILED») اعلام کند؛ هرگز نویسنده نباشد و نشکند | P0 | `[IMPL]` | `ledger_audit_job` (۲۰:۵۰ UTC = ۰۰:۲۰ تهران) |
| `MEL-WAL-A003` | ممیزی **باید** تمام برگشت‌ها را بررسی کند | P1 | `[PART]` | حلقه‌ی بررسی برگشت‌ها `limit=100` اولیه را بدون ترتیب‌دهی می‌خواند؛ برگشت‌های بعد از ۱۰۰تای اول هرگز ممیزی نمی‌شوند (G-W5) |
| `MEL-WAL-A004` | یافته‌ی ممیزی **باید** به‌صورت هشدار قابل‌مشاهده (متریک/Alertmanager) درآید، نه فقط لاگ | P1 | `[TARGET]` | امروز فقط `log.error`؛ قاعده‌ی هشدار اختصاصی برای آن در `infra/alerts.yml` نیست |

### ۶.۶ API

| شناسه | الزام | اولویت | وضعیت | شاهد |
|---|---|---|---|---|
| `MEL-WAL-I001` | مشتری **فقط** کیف پول و تاریخچه‌ی خودِ خود در **همان فروشگاه** نشست را ببیند | P0 | `[IMPL]` | `StoreCtx` + `get_wallet(ctx.user.id, ctx.store.id)` |
| `MEL-WAL-I002` | تاریخچه **باید** صفحه‌بندی‌شده و جدیدترین-اول باشد | P1 | `[IMPL]` | `queries.ledger_page` (`ORDER BY created_at DESC`) |
| `MEL-WAL-I003` | ادمین پلتفرم **باید** بتواند اصلاح دفتری (ledger adjustment) با تأیید دومرحله‌ای (maker-checker) و ممیزی انجام دهد | P1 | `[TARGET]` | امروز هیچ مسیر ادمینی برای اصلاح مستقیم کیف پول نیست؛ فقط از طریق payments/refund |
| `MEL-WAL-I004` | `GET /wallet` نباید در پاسخ به GET تغییر داده بنویسد | P2 | `[PART]` | `my_wallet` در صورت نبود کیف پول آن را می‌سازد و commit می‌کند |

---

## ۷. قرارداد API

| مسیر | روش | احراز هویت | پاسخ |
|---|---|---|---|
| `/api/v1/stores/{store_id}/wallet` | GET | مشتری (`StoreCtx`) | `WalletOut{id, store_id, kind, currency, balance, telegram_id?}` |
| `/api/v1/stores/{store_id}/wallet/transactions?limit=&offset=` | GET | مشتری | `Page[LedgerEntryOut]` |
| `/api/v1/stores/{store_id}/reseller/customers/{customer_id}/wallet` | POST | نماینده (`OwnerCtx`) | `{ok, balance, transaction_id}` |
| `/api/v1/reseller-api/v1/stores/{store_id}/customers/{customer_id}/wallet` | POST | `X-API-Key` با scope `customers:wallet:write` | همان |

### ۷.۱ مثال: مشاهده‌ی کیف پول

```http
GET /api/v1/stores/6d1f…/wallet
Authorization: Bearer <jwt chn=site sid=6d1f…>
```
```json
{ "id": "3f9c…", "store_id": "6d1f…", "kind": "customer", "currency": "IRT", "balance": 250000, "telegram_id": "123456789" }
```

### ۷.۲ مثال: شارژ دستی توسط نماینده

```http
POST /api/v1/stores/6d1f…/reseller/customers/9a2b…/wallet
{ "amount": 300000, "reason": "کارت‌به‌کارت حضوری", "reference": "TRX-8841", "idempotency_key": "topup-2026-12-03-001" }
```
```json
{ "ok": true, "balance": 550000, "transaction_id": "b17e…" }
```
ارسال **دوباره‌ی همان** درخواست ⇒ همان `transaction_id` و **مانده تغییر نمی‌کند**. ارسال همان `idempotency_key` با `amount: 500000` ⇒ `409 IDEMPOTENCY_KEY_REUSE`.

### ۷.۳ خطاها

| کد | HTTP | وقتی |
|---|---|---|
| `INSUFFICIENT_FUNDS` | 402 | مانده‌ی کیف پول کمتر از مبلغ (در `details`: `balance`, `required`) |
| `CURRENCY_MISMATCH` | 400 | ارز تراکنش و کیف پول یکی نیست |
| `LEDGER_UNBALANCED` / `LEDGER_ZERO_LINE` / `LEDGER_EMPTY` / `LEDGER_NOT_INTEGER` | 500 | **باگ برنامه‌نویسی** (نباید به کاربر برسد) |
| `RESELLER_SALES_DISABLED` | 403 | `sales_enabled=false` |
| `RESELLER_DEBT_LIMIT` | 409 | سقف بدهی نماینده پر است (`ResellerDebtLimitReached`؛ پیام عمومی «فروش موقتاً متوقف است» تا جزئیات مالی نماینده لو نرود) |
| `IDEMPOTENCY_KEY_REUSE` | 409 | کلید برای عملیات دیگری استفاده شده (فقط شارژ دستی) |
| `BAD_AMOUNT` | 400 | مبلغ صفر یا بیش از سقف |
| `WALLET_ROUTE_INVALID` / `WALLET_ROUTE_CHANGED` | 409 | مسیر کیف پول پس از یکپارچه‌سازی نامعتبر/در حال تغییر |

---

## ۸. چرخه‌ی عمر

```mermaid
stateDiagram-v2
    [*] --> active: get_wallet (ساخت تنبل)
    active --> active: post (مانده تغییر می‌کند)
    active --> consolidated: یکپارچه‌سازی Person (مانده = ۰)
    consolidated --> [*]: فقط تاریخچه؛ به consolidated_into_id اشاره می‌کند
```

**تراکنش** تغییرناپذیر است؛ «اصلاح» فقط با تراکنش جبرانی (`reverses_id`) ممکن است.

---

## ۹. قوانین و مثال‌های عددی

### ۹.۱ خرید در فروشگاه نماینده (دو تراکنش)

فرض: فروشگاه نماینده `R`، مالک `O`، سفارش `T = 150٬000` (قیمت مشتری)، هزینه‌ی نمایندگی `C = 100٬000`، `debt_limit = 500٬000`. مانده‌ی مشتری در `R`: `200٬000`؛ مانده‌ی `O` در فروشگاه اصلی: `−120٬000`.

| قدم | بررسی | نتیجه |
|---|---|---|
| ۱ | `cust.balance (200٬000) ≥ T (150٬000)` | ✅ |
| ۲ | `can_afford(−120٬000, 100٬000, 500٬000)` ⇒ `−120٬000 > −500٬000` و `−220٬000 ≥ −500٬000` | ✅ |

**تراکنش ۱** — `kind=purchase`, کلید `order:{id}:payment`, `store=R`:

| حساب | مبلغ |
|---|---|
| `wallet:{مشتری}` | −150٬000 (`balance_after = 50٬000`) |
| `store:R:revenue` | +150٬000 |

**تراکنش ۲** — `kind=reseller_cost`, کلید `order:{id}:reseller_cost`, `store=Main`:

| حساب | مبلغ |
|---|---|
| `wallet:{O در Main}` | −100٬000 (`balance_after = −220٬000`) |
| `store:Main:revenue` | +100٬000 |

سود نماینده = `150٬000 − 100٬000 = 50٬000` (تفاوت درآمد دو فروشگاه). وضعیت بدهی: `−balance = 220٬000 ≥ 0.8 × 500٬000 = 400٬000`؟ خیر ⇒ `ok`. اگر مانده `−420٬000` بود ⇒ `near` و رویداد `reseller.debt` ارسال می‌شود. اگر `−450٬000` و `C = 100٬000` ⇒ `−550٬000 < −500٬000` ⇒ `ResellerDebtLimitReached` و **هیچ‌یک** از دو تراکنش ثبت نمی‌شود.

### ۹.۲ شارژ کیف پول (پرداخت تأییدشده)

پرداخت `100٬000` از طریق `provider=card`: تراکنش `topup`:

| حساب | مبلغ |
|---|---|
| `store:S:topup:card` | −100٬000 |
| `wallet:{مشتری}` | +100٬000 |

حساب میانی `topup:card` مانده‌ی منفی جمع می‌کند که معنایش «پولی که روی حساب فروشنده نشسته» است؛ با برگشت (`topup_refund`) نقیض می‌شود.

### ۹.۳ استرداد سفارش

`_refund` هر دو تراکنش `purchase` و `reseller_cost` را **پیدا و برگشت** می‌دهد (`find_tx` با کلید‌های بالا). نتیجه: ‎+150٬000 به مشتری، ‎+100٬000 به کیف پول `O`. چون `min_balance=None`، برگشت حتی اگر کیف پول در این فاصله مصرف شده باشد مانده را می‌تواند منفی کند. تکرار `_refund` بی‌اثر است (وضعیت `REFUNDED`).

### ۹.۴ کمیسیون معرفی و برگشت (clawback)

- `amount = net_paid × bp ÷ 10٬000` (کف عدد صحیح) و **هرگز بیش از مبلغ خالص سفارش**.
- پاداش آینده ابتدا بدهی `CommissionClawback.outstanding` را تسویه می‌کند: `payout = gross − min(gross, outstanding)`.
- برگشت: `take = min(مبلغ مانده‌ی کمیسیون, مانده‌ی کیف معرف)`؛ **کیف معرف هرگز به‌خاطر برگشت منفی نمی‌شود** (`min_balance=0`)؛ باقی‌مانده `outstanding` می‌شود.

*مثال:* کمیسیون `7٬500`؛ معرف `5٬000` موجودی دارد؛ سفارش استرداد می‌شود ⇒ `take = 5٬000` (تراکنش `commission_reversal`) و `2٬500` به clawback می‌رود تا از کمیسیون‌های بعدی کسر شود.

### ۹.۵ یکپارچه‌سازی

نگاه کنید به [ماژول ۰۱ §۹.۳](01-identity-and-access.md#۹۳-برنامهٔ-یکپارچهسازی-plan_consolidation): هر انتقال `consolidation_transfer` با کلید `consolidation:{op}:{wallet}`؛ جمع منتقل‌شده باید با مانده‌ی مبدأ برابر باشد.

---

## ۱۰. هم‌زمانی و تکرارپذیری

```mermaid
sequenceDiagram
    participant A as درخواست A
    participant B as درخواست B (همان کلید)
    participant DB as PostgreSQL
    A->>DB: find_tx(key) ⇒ none
    B->>DB: find_tx(key) ⇒ none
    A->>DB: lock wallets (ORDER BY id) — FOR UPDATE
    B->>DB: lock wallets — منتظر A
    A->>DB: SAVEPOINT; INSERT ledger_transactions
    A->>DB: INSERT ledger_entries ×N؛ UPDATE wallets.balance
    A->>DB: COMMIT (تریگر تراز اجرا می‌شود)
    B->>DB: (قفل آزاد) INSERT ledger_transactions ⇒ IntegrityError(idempotency_key)
    B->>DB: find_tx(key) ⇒ تراکنش A
    Note over B: created=False؛ هیچ اثری ثبت نمی‌شود
```

- **ترتیب قفل** ثابت است؛ فراخوان‌هایی که چند کیف پول را می‌خرجند (مشتری + مالک نماینده) `to_lock` را یک‌جا و مرتب قفل می‌کنند.
- **هیچ تماس شبکه‌ای** در `post/reverse` نیست؛ اثر جانبی فقط outbox است.

---

## ۱۱. پیکربندی

| کلید | پیش‌فرض | اثر |
|---|---|---|
| `debt.near_ratio` (`SystemSetting`) | ۰٫۸ | آستانه‌ی «نزدیک سقف» |
| `reseller.manual_topup_max` | **تعریف‌نشده** | سقف شارژ دستی نماینده (G-W3) |
| `referral.commission_bp` / `referral.signup_reward` | ۵۰۰ bp / ۰ | فقط فروشگاه اصلی؛ نمایندگان با `CommissionRule` |
| `MELORIN_IDENTITY_CONSOLIDATION_AUTO_APPROVE` | true | تأیید خودکار انتقال میان کیف‌پول‌های Person |
| `ResellerProfile.debt_limit` (ادمین) | ۰ (`reseller_auto_approve_debt_limit=0`) | سقف بدهی هر نماینده؛ مقدار ۰ یعنی «بدون اعتبار» (کیف مالک نباید منفی شود) |
| `ResellerProfile.sales_enabled` | true | قطع فروش نماینده |

---

## ۱۲. رویدادها و jobها

| مورد | جزئیات |
|---|---|
| `wallet.changed` | بعد از هر posting کیف‌پولی؛ handler: `_webhook_only` (تحویل webhook نماینده) |
| `reseller.debt` | `state ∈ {near, reached}` + مانده و سقف؛ dedup ساعتی برای `reached` (`debt_reached:{store}:{YYYYMMDDHH}`) |
| `ledger_audit_job` | شبانه؛ هشدار فقط در لاگ |

---

## ۱۳. معیار پذیرش

**W1 — idempotency**
> *Given* پرداخت `P` با مبلغ `100٬000`؛ *When* callback درگاه سه‌بار می‌رسد؛ *Then* فقط یک تراکنش `topup` با کلید `payment:P` وجود دارد و مانده‌ی کیف پول دقیقاً `+100٬000` است.

**W2 — موجودی ناکافی**
> *Given* مانده `50٬000` و سفارش `150٬000`؛ *When* `pay_with_wallet`؛ *Then* `402 INSUFFICIENT_FUNDS` با `details={balance:50000, required:150000}` و **هیچ** سطری در دفتر.

**W3 — سقف بدهی**
> *Given* `debt_limit=500٬000`، مانده‌ی مالک `−450٬000`، هزینه‌ی `100٬000`؛ *When* مشتری فروشگاه نماینده می‌خرد؛ *Then* خرید رد می‌شود **و** کیف پول مشتری دست‌نخورده می‌ماند (هر دو بررسی پیش از هر کسر).

**W4 — برگشت یک‌باره**
> *Given* تراکنش `purchase` `X`؛ *When* `reverse(X, key="a")` و سپس `reverse(X, key="b")`؛ *Then* همان تراکنش برگشت اول بازمی‌گردد؛ فقط یک ردیف با `reverses_id=X` وجود دارد.

**W5 — دفتر ناتراز**
> *Given* اتصال مستقیم SQL که دو سطر با مجموع ‎+۱۰ را در یک تراکنش درج می‌کند؛ *When* COMMIT؛ *Then* PostgreSQL با `23514` رد می‌کند.

**W6 — تغییر تاریخچه**
> *When* `UPDATE ledger_entries SET amount=…`؛ *Then* trigger `ledger_entries is append-only`.

**W7 — ارز**
> *Given* کیف پول `IRT` و `post(currency="USD")`؛ *Then* `400 CURRENCY_MISMATCH`.

**W8 — کمیسیون و بدهی معرف**
> *Given* کمیسیون `7٬500` و موجودی معرف `5٬000`؛ *When* استرداد سفارش؛ *Then* تراکنش `commission_reversal` برای `5٬000`، مانده‌ی معرف `0` (نه منفی) و `outstanding=2٬500`.

### تست‌های موجود
`tests/contracts/test_finance_ledger_contract.py` · `test_db_guards_contract.py` · `test_domain_pricing_wallet.py` · `test_wallet_payment_regressions.py` · `tests/service/test_wallet_ledger_db.py` · `test_wallet_properties_db.py` · `test_wallet_reversal_once.py` · `tests/http/test_wallet_payments_http.py` · `test_wallet_telegram_id.py` · `test_identity_consolidation_http.py` · `tests/postgres/test_wallet_consolidation_reversal.py`

---

## ۱۴. شکاف‌ها و طراحی هدف

| # | شکاف (شاهد) | ریسک | طراحی هدف | اولویت |
|---|---|---|---|---|
| G-W1 | `wallet.post` با کلید تکراریِ **محتوای متفاوت** بی‌صدا تراکنش قدیمی را برمی‌گرداند؛ فقط مسیر شارژ دستی بررسی دارد | باگِ فراخوان (مثلاً کلید بد) به‌جای خطا، مبلغ دیگری را ثبت‌شده می‌پندارد و پول گم/زیاد می‌شود | `post` یک **fingerprint** (هش سطرها + `kind` + `store`) در تراکنش ذخیره کند و در عدم تطابق `IDEMPOTENCY_KEY_REUSE` بدهد؛ ستون `payload_hash` | **P0** |
| G-W2 | ادمین/مالی هیچ مسیر **اصلاح دفتری** مستقیم ندارد؛ خطای عملیاتی فقط با refund یا دست‌کاری DB قابل جبران است | دست‌کاری خارج از کنترل، بدون ممیزی | `ledger_adjustments` با maker-checker، دلیل اجباری، سقف، تراکنش جبرانی استاندارد و رویداد ممیزی | P1 |
| G-W3 | `reseller.manual_topup_max` بدون پیش‌فرض ⇒ بدون سقف | کلید API درزکرده‌ی نماینده می‌تواند مبلغ دلخواه به کیف مشتریان **همان فروشگاه** اضافه کند (مصرف آن همچنان هزینه‌ی نمایندگی از کیف مالک می‌برد، ولی خروجی/مرجوعی/سوءاستفاده‌ی ثانویه ممکن است) | پیش‌فرض محتاطانه + سقف روزانه تجمعی به‌ازای فروشگاه + هشدار | P1 |
| G-W4 | `wallets.balance` قید DB با دفتر ندارد؛ فقط ممیزی شبانه | انحراف تا شب بعد دیده نمی‌شود | (الف) تریگر به‌روزرسانی مانده از `ledger_entries` یا (ب) حذف ستون و استفاده از view مادی‌شده؛ حداقل: ممیزی هر ساعت روی کیف‌های تغییرکرده | P1 |
| G-W5 | `ledger_audit`: حلقه‌ی برگشت‌ها `limit(100)` بی‌ترتیب؛ و دو کوئری اول روی **کل جدول** | پوشش ناقص و هزینه‌ی رشدیابنده | صفحه‌بندی با نشانگر (cursor) روی `created_at`؛ ممیزی افزایشی (از آخرین watermark)؛ لیست کامل‌تر و متریک `melorin_ledger_audit_findings` | P1 |
| G-W6 | یافته‌ی ممیزی فقط لاگ | هشدار از دست می‌رود | گیج Prometheus + قاعده‌ی `MelorinLedgerAuditFailed` + اعلان ادمین | P1 |
| G-W7 | `GET /wallet` می‌نویسد (ساخت کیف) | نوشتن در GET، تداخل با read-replica | ساخت تنبل فقط هنگام نخستین posting؛ GET مانده‌ی ۰ مجازی برگرداند | P2 |
| G-W8 | حساب‌های غیرکیف‌پولی (revenue/expense/topup) جدول موجودی ندارند؛ تراز آزمایشی (trial balance) فقط با SUM روی کل دفتر | گزارش مالی سنگین و بدون snapshot پایان‌روز | جدول `ledger_account_balances` یا snapshot روزانه؛ گزارش تراز آزمایشی و تطبیق با درگاه | P2 |
| G-W9 | هیچ مفهوم **hold/escrow** (رزرو مبلغ) نیست؛ سفارش در جریان ممکن است هم‌زمان مبلغ را خرج کند | رقابت خرید هم‌زمان با یک مانده (امروز با قفل ردیف امن است ولی رزرو چندمرحله‌ای ندارد) | `holds` اختیاری برای جریان‌های طولانی (پرداخت ارزی/بررسی دستی) | P3 |
| G-W10 | عدم وجود برداشت/تسویه‌ی نماینده (payout) | سوددهی نماینده فقط در دفتر دیده می‌شود | چرخه‌ی تسویه: درخواست ⇒ تأیید ⇒ تراکنش `payout` ⇒ ثبت مرجع بانکی | P2 |

### ۱۴.۱ طراحی هدف (خلاصه)

- **Ledger Context** با قرارداد: `Post(command)`, `Reverse`, `Hold/Release`, `Adjust(maker-checker)`, `TrialBalance(asOf)`.
- **Idempotency با fingerprint** برای همه‌ی دستورها.
- **Outbox**: `ledger.posted` (نسخه‌دار) به‌جای `wallet.changed`، با `ordering_key = wallet:{id}`.
- **گزارش‌گیری** از projection جدا (فقط‌خواندنی) تا ممیزی و گزارش بار OLTP را بالا نبرد.

---

## ۱۵. تصمیم‌های باز

| # | سؤال |
|---|---|
| OD-WAL-1 | آیا مانده‌ی منفی مشتری (به‌خاطر برگشت شارژ پس از خرج) مجاز است و چگونه وصول می‌شود؟ (`topup_refund` با `min_balance=None`) |
| OD-WAL-2 | آیا `IRR` و `IRT` هر دو به‌عنوان ارز مستقل فعال بمانند (ریسک اشتباه ×۱۰)؟ |
| OD-WAL-3 | سیاست رُند کردن در تخفیف/کمیسیون کسری (امروز floor)؛ آیا باید به نفع مشتری یا پلتفرم باشد؟ |
| OD-WAL-4 | سیاست نگهداشت و آرشیو دفتر (جداول append-only و بدون حذف) برای رشد چندساله |
