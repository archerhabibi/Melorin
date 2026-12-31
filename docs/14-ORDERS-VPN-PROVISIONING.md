# سفارش، VPN و Provisioning / Orders, VPN & Provisioning

> **وضعیت / Status:** مرجع جاری / Current canonical
> **آخرین بازبینی / Last review:** 2026-11-16
> **فهرست / Index:** [00](00-DOCUMENTATION-INDEX.md)

## بخش فارسی

**هدف:** سفارش، چرخهٔ عمر سرویس، تمدید، تخصیص و provisioning.

**قواعد:** مدل مالی عددصحیح؛ Wallet-first و شارژ در سطح Store؛ خرید نماینده با Debt Limit؛ atomicity و جبرانی؛ idempotency؛ ماشین‌وضعیت‌های سفارش و پرداخت؛ provisioning از آداپتر پنل. شکست provisioning به بررسی دستی می‌رود نه بازپرداخت خودکار. انتخاب سرور فقط از Bundle (سند 13).

## English section

**Purpose:** orders, service lifecycle, renewal, allocation and provisioning.

**Rules:** integer money model; wallet-first with store-scoped top-ups; reseller purchases under a Debt Limit; atomicity and compensation; idempotency; order and payment state machines; provisioning through the panel adapter. A provisioning failure goes to manual review, not an automatic refund. Server selection comes only from the Bundle (doc 13).

## مواد ادغام‌شده / Merged source material

> متن اصلی اسناد قبلی بدون حذف محتوا در این بخش حفظ شده است (هر متن به زبان اصلی خود). / Original text of the previous documents, preserved without dropping content (each in its original language).

### منبع / Source: `14-ORDERS-VPN-PROVISIONING.md`

#### قوانین مالی، سفارش و Provisioning
##### مدل مالی
Wallet هر User در هر Store مستقل است و Currency روی هر Store قابل تنظیم است. وقتی مشتری به نماینده تبدیل می‌شود، همان کیف پول قبلی او در Main Store (با همان موجودی) برای هزینهٔ نمایندگی استفاده می‌شود و فقط Debt Limit به آن اضافه می‌شود تا هزینهٔ فروش‌های نمایندگی بتواند آن را تا -Debt Limit منفی کند؛ خریدهای شخصی مالک همچنان از زیر صفر نمی‌روند. کیف پول مالک در فروشگاه نمایندگی خودش (و هر فروشگاه دیگر) کیف پولی مستقل و بدون ارتباط است. انتقال پول بین Resellerها ممنوع. Ledger مرجع حقیقت است؛ تمام تغییرات append-only ثبت می‌شوند. متقاضی نمایندگی باید قبل از فعال‌سازی، مشتری/عضو Main Store باشد.
##### قیمت‌ها
Main Price فروش مستقیم؛ Reseller Price هزینه نماینده در Main Store؛ Customer Price قیمت نماینده برای مشتری خودش. Order باید snapshot قیمت‌ها، تخفیف، مبلغ نهایی و Currency داشته باشد.
##### قانون Wallet-first و شارژ Store-scoped
- هر خرید در هر Store صرفاً از Wallet همان Store پرداخت می‌شود؛ checkout مستقیم با درگاه برای سفارش مجاز نیست.
- درگاه یا پرداخت دستی فقط Wallet همان Store را شارژ می‌کند.
- مشتری Reseller A، Wallet خود را در Store A شارژ می‌کند و وجه به درگاه/حساب پرداخت متعلق به Reseller A می‌رود؛ وجه نباید به Main Store یا Reseller دیگر هدایت شود.
- Reseller مجاز است Wallet مشتریان خودش را شارژ کند. عملیات شارژ دستی باید Ledger، مرجع/دلیل و Audit مناسب داشته باشد؛ اگر شارژ از پرداخت بیرونی ناشی می‌شود، Payment باید تأیید شده باشد.
##### خرید Reseller
1. احراز عضویت مشتری در Store مربوط و اعتبارسنجی Product/Store.
2. محاسبه Customer Price و Coupon/Discount فقط در Core.
3. بررسی Customer Wallet و Debt Limit نماینده پیش از هر Debit.
4. در یک DB transaction، Debit مشتری در Store نماینده، ثبت بدهی/اعتبار نماینده در Main Store، Order و Ledger entries هماهنگ شوند.
5. پس از Commit، Outbox/ARQ Job برای Provisioning.
اگر نماینده به Debt Limit رسیده باشد، خرید قبل از Debit مشتری رد شود. فقط همان Reseller Store متوقف شود.
##### Debt Limit
تصمیم اجرایی: `debt_limit` به‌صورت حداکثر قدرمطلق بدهی مثبت ذخیره و فروش وقتی `balance <= -debt_limit` باشد متوقف شود. شرط باید در تراکنش اتمیک بررسی شود. هشدار نزدیک حد/رسیدن به حد و پیام به مشتری الزامی است.
##### Atomicity & Compensation
عملیات DB در transaction؛ فراخوانی شبکه‌ای به Gateway/Panel داخل transaction طولانی ممنوع. Provisioning با State Machine، Outbox، Retry و Compensation. اگر Provisioning شکست خورد، Debitها تا بررسی باقی می‌مانند و Refund خودکار ممنوع. Admin می‌تواند Retry، اتصال Account موجود، Refund یا credit انتخاب کند؛ همه Audit و Ledger reversal دارند.
##### Idempotency
Payment Request/Callback، Wallet Charge/Debit، Order، Provisioning/Retry، Refund، Commission و Notification دارای کلید/مرجع یکتا باشند. Callback تکراری، Account یا Commission/Refund تکراری ایجاد نکند.
##### State Machines
Order: Pending → Payment Pending → Paid → Processing → Provisioning → Completed؛ حالات جانبی Payment Failed، Provisioning Failed، Cancelled، Refund Pending، Refunded، Manual Review. Payment و VPN Account Lifecycle مستقل‌اند.
##### Provisioning
انتخاب Server با سازگاری Product، health، capacity و سپس کمترین اکانت فعال. Retry با backoff و سقف تنظیم‌پذیر. پس از شکست: Manual Review. Reconciliation اختلاف DB/Panel را ثبت کند و وضعیت مالی را خودکار تغییر ندهد. تمدید یک قانون Core است (`vpn/renewal.py`، جزئیات در `docs/04-BUSINESS-RULES.md`): فقط تا ۱۰ روز پس از انقضا، فقط با همان پکیج اکانت، با قیمت فعلی پکیج در بسته فروش اولیه، و نتیجه دقیقاً برابر یک اکانت جدید همان پکیج است (زمان و حجم جایگزین می‌شود، اضافه نمی‌شود).
##### Coupon
Admin یا Reseller مجاز می‌تواند Coupon بسازد. Coupon به یک Store یا دامنه‌ای که Admin صریحاً مجاز کرده محدود است؛ Reseller فقط در Store خودش Coupon می‌سازد. V1 به‌صورت پیش‌فرض Couponها را ترکیب نمی‌کند و Core یک Coupon معتبر را طبق قاعده مرکزی انتخاب/اعمال می‌کند. تخفیف از مبلغ واجد شرایط و سقف تنظیم‌شده تجاوز نمی‌کند. شروع/پایان، سقف مصرف کل و سقف هر مشتری قابل تنظیم است. Redemption و quota باید اتمیک باشند تا خرید هم‌زمان سقف را دور نزند.
##### Referral
طرح کمیسیون/پاداش را Admin تنظیم می‌کند و مدل آن می‌تواند بر اساس طرح انتخاب شود. انتساب بر اساس اولین معرف ثبت‌شده است. کمیسیون درصدی بر مبلغ خالص پس از تخفیف محاسبه می‌شود، مگر طرح صریحاً مدل دیگری تعیین کند. Refund باعث Commission Reversal می‌شود؛ اگر کمیسیون خرج شده باشد، reversal در Ledger ثبت و بازیافت از کمیسیون‌های آتی به‌عنوان رفتار پیش‌فرض پیشنهاد می‌شود؛ سیاست بدهی/منفی‌شدن حساب معرف هنوز نیازمند تصمیم صریح است.

## منابع و ارجاع‌ها / References

- کد و تست‌های مرتبط در `apps/` و `scripts/`؛ سند فهرست: [00](00-DOCUMENTATION-INDEX.md).


### به‌روزرسانی اجرایی 2026-12-28 — تداوم خرید پس از شارژ
- انتخاب خرید (product, bundle, destination, account name, coupon) هنگام ساخت top-up در `Payment.meta.purchase_intent` ذخیره می‌شود؛ قیمت یا تخفیف کلاینت ذخیره‌شده مرجع برداشت نیست.
- پس از تأیید شارژ، مشتری دکمه ادامه خرید می‌گیرد؛ Core intent را فقط برای مالک همان پرداخت و همان Store برمی‌گرداند و حداکثر تا ۷ روز بعد از ایجاد top-up معتبر است.
- ادامه خرید همیشه quote جدید از Core می‌گیرد و سپس تأیید صریح مشتری را می‌خواهد؛ هیچ خرید یا debit خودکاری بلافاصله بعد از شارژ انجام نمی‌شود.
- Telegram FSM در زمان رسید، انتخاب‌ها را حفظ می‌کند؛ وب intent و شناسه پرداخت را برای بازیابی پس از refresh/browser restart نگه می‌دارد.
- Quote Core شامل `product_name`, `traffic_gb` (صفر = نامحدود) و `duration_days` است تا پیش‌فاکتور ربات حجم و مدت را از منبع معتبر نشان دهد.
