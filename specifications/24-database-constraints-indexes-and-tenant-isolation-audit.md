# 24. ممیزی قیود پایگاه داده، ایندکس‌ها و جداسازی فروشگاه‌ها

**مبنای بررسی:** شاخه `spec/commerce-finance-contracts`، کد ORM و Queryهای ماژول‌های catalog، orders، payments، wallet و reports.  
**نوع سند:** ممیزی استخراج‌شده از پیاده‌سازی؛ نه تأیید امنیتی نهایی و نه نتیجه اجرای تست نفوذ.

## 1. هدف و روش

این سند لایه‌ای فراتر از شمارش جدول‌ها را بررسی می‌کند:

1. قیدهای یکتا، جزئی (partial unique)، check و nullability؛
2. تفاوت default سمت ORM با server default؛
3. تطبیق ایندکس‌ها با Queryهای واقعی؛
4. محل اعمال store scope و امکان ترکیب شناسه‌های متعلق به دو فروشگاه؛
5. چرخه عمر داده، حذف، آرشیو و نگهداری تاریخچه.

سه سطح نتیجه از هم جدا شده‌اند:

- **مشاهده قطعی در کد:** ساختار یا Query مشخصاً چنین رفتاری دارد.
- **ریسک/فرضیه قابل آزمون:** ساختار می‌تواند مشکل‌ساز شود، اما برای اعلام نقص باید مسیر سرویس، سیاست محصول و تست تکمیلی بررسی شود.
- **تصمیم طراحی:** انتخابی که باید صریحاً توسط مالک محصول/معماری تثبیت شود.

این ممیزی جایگزین اجرای تست PostgreSQL، بررسی EXPLAIN و تست دسترسی چندفروشگاهی نیست.

## 2. خلاصه یافته‌ها

| شناسه | شدت پیشنهادی | یافته | وضعیت |
|---|---|---|---|
| DB-24-01 | بالا | بخشی از ارتباطات بین رکوردهای مالی/فروشگاهی با FK ساده برقرار شده و هم‌فروشگاه‌بودن دو سر رابطه در DB تضمین نشده است | مشاهده قطعی؛ بهره‌برداری نیازمند بررسی مسیر |
| DB-24-02 | بالا | بعضی Queryهای گزارش‌گیری بدون store_id داده‌ی چند فروشگاه را جمع می‌کنند | رفتار کد قطعی؛ مجازبودن باید با مرز دسترسی گزارش تطبیق داده شود |
| DB-24-03 | متوسط | ایندکس‌های ترکیبی برای الگوهای پرتکرار (store + status/time) در همه‌ی جدول‌های عملیاتی یکنواخت نیست | فرضیه کارایی؛ نیازمند EXPLAIN |
| DB-24-04 | متوسط | ترکیب uniqueهای global و per-store در دامنه‌های مشابه نیازمند ثبت تصمیم صریح است | مشاهده قطعی |
| DB-24-05 | متوسط | defaultهای Python و server در برخی ستون‌ها متفاوت/ناقص‌اند | مشاهده قطعی |
| DB-24-06 | متوسط | حذف فیزیکی، آرشیو و نگهداری داده در همه‌ی aggregateها سیاست یکپارچه و قابل استخراجی ندارد | نیازمند inventory کامل سرویس‌ها |
| DB-24-07 | متوسط | چند رابطه‌ی منطقی مهم با شناسه‌های خام یا JSON نگهداری می‌شود و FK/قیود رابطه‌ای ندارند | مشاهده قطعی؛ ممکن است عمدی باشد |

## 3. یکتایی و دامنه‌ی داده

### 3.1 قیود سراسری که در مدل دیده می‌شوند

نمونه‌های زیر در سطح کل جدول یکتا هستند، نه در سطح فروشگاه:

- `users.email` و `users.referral_code` در `kernel/models/identity.py`.
- `identities(provider, subject)`؛ شناسه‌ی هویت یک ارائه‌دهنده در کل سامانه یکتا است.
- `refresh_tokens.token_hash`، `admin_invites.token_hash` و `api_credentials.key_hash`.
- `vpn_accounts.username` و `stores.slug` و `stores.domain`.
- `payments(provider, external_ref)` در `kernel/models/payments.py`.
- `ledger_transactions.idempotency_key` و `loyalty_transactions.idempotency_key`.

این‌ها الزاماً ایراد نیستند. برای هرکدام باید در قرارداد محصول مشخص شود که دامنه‌ی یکتایی واقعاً platform-wide است یا باید به tenant/provider/store محدود شود. به‌خصوص `payments(provider, external_ref)` باید با رفتار واقعی درگاه‌ها و احتمال تکرار reference میان پذیرندگان/merchantهای مستقل تطبیق داده شود.

### 3.2 قیود per-store و partial unique

الگوهای خوب و قابل حفظ:

- `wallets(user_id, store_id, kind, currency)`: یک کیف پول برای هر کاربر/فروشگاه/نوع/ارز.
- `store_products(store_id, product_id)` و `store_bundle_prices(store_id, bundle_id, product_id)`.
- `referral_relationships(store_id, referred_user_id)`: رابطه‌ی ارجاع مستقل در هر فروشگاه.
- `commission_rules(store_id, product_id, kind)` به‌علاوه partial unique برای default rule با `product_id IS NULL`.
- `commissions`: قید `order_id, kind` و partial unique برای یک signup reward برای هر referred user در هر store.
- `reseller_applications`: partial unique برای درخواست pending بر اساس user/store، domain و bot.
- `identities`: partial unique برای حداکثر یک Telegram identity فعال برای هر person.
- `ledger_transactions`: partial unique روی `reverses_id IS NOT NULL` برای جلوگیری از reverse دوباره‌ی یک تراکنش.

**الزام:** تمام partial indexها باید در PostgreSQL واقعی ساخته و با migration baseline مقایسه شوند. وجود شرط SQLite در بعضی مدل‌ها برای تست مفید است، اما محیط مرجع تولید PostgreSQL است.

### 3.3 دام‌های NULL در unique

در PostgreSQL، unique constraint معمولی چند ردیف با NULL در یکی از ستون‌های کلید را می‌پذیرد. این موضوع در این مدل‌ها باید آگاهانه باشد:

- `commission_rules`: برای default rule راهکار partial unique اضافه شده است؛ این تصمیم درست و ضروری است.
- `admin_tasks(kind, application_id)`: اگر `application_id` تهی باشد، unique معمولی الزاماً مانع چند ردیف با همان kind نمی‌شود. اگر taskهای سراسری هم باید یکتا باشند، partial unique جداگانه برای `application_id IS NULL` لازم است.
- سایر uniqueهای مرکب دارای ستون nullable باید با همان تحلیل بررسی شوند.

### 3.4 قیود دامنه‌ای و CheckConstraint

نمونه‌های صریح:
- Payment: `amount > 0` و status در مجموعه‌ی مجاز.
- Wallet: status در active/consolidated.
- LedgerTransaction: تراکنش نمی‌تواند خودش را reverse کند؛ هر تراکنش حداکثر یک reversal دارد.
- LedgerEntry: مبلغ صفر ممنوع.
- LoyaltyAccount: balance و debt غیرمنفی.

برای ستون‌های status/kind/channel/provider که فقط با توضیح کامنت محدود شده‌اند، باید تصمیم گرفته شود آیا CHECK constraint لازم است یا enum/lookup table یا validation در domain کفایت می‌کند. اگر مقدار ناشناخته می‌تواند باعث رفتار مالی/امنیتی متفاوت شود، اتکا به رشته‌ی آزاد مناسب نیست.

## 4. Nullability و Default

در SQLAlchemy، annotation از نوع `Mapped[T | None]` معمولاً nullable را القا می‌کند و `Mapped[T]` معمولاً NOT NULL؛ با این حال باید migration نهایی مرجع باشد. ممیزی نشان می‌دهد defaultهای Python و server default در همه‌جا هم‌سطح نیستند.

نمونه‌ها:
- `User.is_active`, `is_guest`, `locale`, `admin_roles` دارای Python default هستند، اما لزوماً server default ندارند.
- `PaymentAttempt` داده‌های trace را نگه می‌دارد؛ بعضی ستون‌های وضعیت/نوع بدون default ساخته می‌شوند و باید سازنده‌ی سرویس همیشه آن‌ها را مقداردهی کند.
- `Wallet.balance` و برخی شمارنده‌ها default پایتونی دارند؛ در insertهای خارج از ORM ممکن است مقدار مورد انتظار فراهم نشود.
- در مقابل، `Store.bot_enabled`, `Store.site_enabled`, `Store.suspend_policy` و بعضی فیلدهای جدید server default هم دارند.
- `Identity.status` هم Python و هم server default دارد؛ این الگو برای ستون‌هایی که از مسیرهای SQL مستقیم نیز نوشته می‌شوند مطمئن‌تر است.

**الزام:** برای هر ستون NOT NULL با default منطقی، تصمیم ثبت شود که default باید فقط در ORM باشد یا در DB نیز تضمین شود. برای جدول‌هایی که worker، migration، SQL مستقیم یا چند سرویس نویسنده دارند، server default برای مقادیر پایه معمولاً مناسب‌تر است. از اضافه‌کردن کورکورانه‌ی server default به داده‌های حساس/تصمیمی خودداری شود.

## 5. جداسازی tenant و روابط چندفروشگاهی

### 5.1 Queryهای دارای scope روشن

- `catalog.store_catalog` و `enabled_for_store`، اتصال `StoreProduct` را هم با `product_id` و هم `store_id` محدود می‌کنند.
- `get_sellable` ابتدا محصول را با PK می‌خواند، اما سپس وجود `StoreProduct` همان فروشگاه و فعال‌بودن آن را بررسی می‌کند.
- `orders.service.create` از `StoreScope(store_id, user_id)` برای قفل‌کردن حساب VPN استفاده می‌کند.
- `orders.queries.recent_for_scope` و `payments.queries.recent_for_scope` scope را از فراخواننده دریافت می‌کنند؛ خود تابع به‌تنهایی تضمین نمی‌کند scope درست ساخته شده باشد.
- `wallet.queries.ledger_page` فقط wallet_id را فیلتر می‌کند. این الگو وقتی امن است که wallet_id از قبل با user/store احراز‌شده resolve شده باشد؛ این پیش‌شرط باید در مرز router/service و تست‌ها اثبات شود.

### 5.2 گزارش‌گیری و خطر نشت بین فروشگاه‌ها

در `modules/reports/analytics_queries.py`:
- Query سفارش‌ها و پرداخت‌ها فقط وقتی به فروشگاه محدود می‌شود که `store_id` به `_load` داده شود.
- Queryهای snapshot شامل آمار کل VPN، ticket و user هستند و فیلتر store ندارند.
- `_panel_aggregates` تمام panelهای فعال را می‌خواند.

این رفتار می‌تواند برای گزارش پلتفرمی Admin عمدی باشد. اگر همان مسیر برای گزارش reseller یا نقش محدود استفاده شود، باید caller و authorization تضمین کنند store_id اجباری باشد و snapshotهای سراسری هرگز در پاسخ tenant برنگردند. **از این فایل به‌تنهایی نمی‌توان وقوع نشت را نتیجه گرفت**؛ باید تمام call siteها و route permissionها بررسی و تست منفی اضافه شود.

### 5.3 قید هم‌فروشگاهی در سطح دیتابیس

چند مدل دارای store_id و FK ساده به رکوردهای دیگرند؛ از جمله:
- `payments`: store_id و order_id مستقل؛
- `refund_operations`: store_id و payment_id مستقل؛
- `payment_receipt_fingerprints`: store_id و payment_id مستقل؛
- `bank_sms_messages`: store_id و payment_id مستقل؛
- `vpn_accounts`: store_id و order_id مستقل؛
- `ledger_transactions`: store_id، order_id و payment_id مستقل.

FK ساده فقط وجود رکورد مقصد را تضمین می‌کند، نه برابر بودن store_id دو طرف. در مسیرهای سرویس باید invariant بررسی شود. برای مواردی که هم‌فروشگاهی یک invariant سخت و همیشگی است، راهکار هدف:
1. افزودن unique مرکب مناسب روی parent، مانند `(id, store_id)`؛
2. تعریف composite FK از child به `(parent_id, store_id)`؛
3. migration داده‌های ناسازگار و validation پیش از فعال‌سازی constraint؛
4. تست تلاش برای اتصال رکوردهای دو فروشگاه متفاوت.

این کار برای هر رابطه باید با بررسی مدل مالکیت انجام شود؛ بعضی ارتباطات عمداً platform-wide یا nullable هستند.

### 5.4 شناسه‌های خام و JSON

نمونه‌ها:
- `Person.central_user_id` عمداً FK نیست تا از چرخه‌ی FK جلوگیری شود.
- `AccountConsolidationOperation.source_user_ids` به‌صورت JSON نگهداری می‌شود.
- `LedgerTransaction.order_id` و `payment_id` در مدل فعلی FK ندارند.
- برخی actor_id/created_by و شناسه‌های ممیزی نیز FK ندارند.

این انتخاب‌ها ممکن است برای تاریخچه‌ی immutable، decoupling یا حذف‌پذیری رکوردهای والد عمدی باشند؛ اما referential integrity باید در سرویس و تست تضمین شود. برای هر فیلد خام باید مالک، اعتبارسنجی، رفتار در حذف parent و امکان orphan شدن مستند شود.

## 6. ایندکس‌ها و Query workload

### 6.1 ایندکس‌های مفید موجود

- `ix_loyalty_transactions_store_user_created` با ترتیب store/user/created.
- `ix_refund_operations_status_lease` برای worker lease.
- `ix_panel_events_queue` برای صف رویدادهای پنل.
- `ix_bulk_operations_status_created` برای عملیات انبوه.
- `ix_vpn_accounts_panel_id_status`.
- ایندکس‌های partial unique و ترکیبی در referral، reseller applications، identities و ledger.

### 6.2 کاندیدهای بررسی، نه حکم قطعی

با توجه به Queryهای دیده‌شده:
- سفارش‌ها: فیلتر store/user و مرتب‌سازی created_at desc؛ ایندکس `(store_id, user_id, created_at DESC)` یا ترتیب متناسب با scope واقعی بررسی شود.
- پرداخت‌ها: الگوی مشابه `(store_id, user_id, created_at DESC)` و Queryهای worker بر اساس status/created_at و external_ref.
- LedgerEntry: `wallet_id, created_at DESC` برای صفحه‌بندی؛ شمارش نیز از wallet_id استفاده می‌کند.
- RefundOperation: ایندکس status/lease موجود است؛ worker باید plan واقعی را بررسی کند.
- CouponRedemption: Query شمارش بر اساس coupon_id/user_id/store_id/status؛ ترتیب مناسب با cardinality و حجم داده باید با EXPLAIN انتخاب شود.
- VPN account: ترکیب store_id/user_id/status/expiry بسته به Queryهای انقضا و داشبورد.
- Payment bank SMS: store_id/status/occurred_at و store_id/fingerprint؛ unique فعلی fingerprint را پوشش می‌دهد ولی برای صف تطبیق، الگوی کامل query را باید دید.

**ممنوع:** افزودن ایندکس فقط بر اساس نام ستون یا حدس. هر ایندکس باید با Query واقعی، حجم داده، cardinality، write amplification و EXPLAIN (ANALYZE, BUFFERS) توجیه شود.

### 6.3 تست کارایی لازم

برای queryهای پرتکرار و tenant-scoped:
- fixture حجیم چندفروشگاهی با توزیع نامتوازن داده؛
- EXPLAIN ANALYZE روی PostgreSQL نسخه‌ی CI/تولید؛
- بررسی sequential scan، sort spill، rows removed، estimate error؛
- سنجش هزینه‌ی insert/update ناشی از ایندکس؛
- ثبت baseline latency و regression threshold.

## 7. حذف، آرشیو و نگهداری

### 7.1 الگوهای موجود

- User دارای `archived_at` است.
- Product دارای `archived_at` و Query کاتالوگ محصول آرشیوشده را کنار می‌گذارد.
- Coupon status شامل archived است.
- Wallet status شامل consolidated است و کیف پول مبدأ پس از ادغام برای تاریخچه نگه داشته می‌شود.
- Ledger و account-link audit به‌صورت append-only طراحی شده‌اند و trigger/guard برای جلوگیری از update/delete دارند.
- تعدادی FK دارای CASCADE یا SET NULL هستند؛ اما بخش بزرگی از FKها رفتار پیش‌فرض NO ACTION دارند.

### 7.2 سیاست لازم برای هر aggregate

| داده | سیاست پیشنهادی |
|---|---|
| User/Person/Identity | غیرفعال‌سازی، revoke نشست‌ها و هویت‌ها؛ حذف فیزیکی فقط پس از بررسی تعهدات مالی/قانونی |
| Store | ابتدا suspend و قطع فروش/دسترسی؛ حذف فیزیکی تنها پس از انتقال مالکیت و تعیین تکلیف مالی |
| Product/Bundle | archive؛ snapshot سفارش تاریخی نباید به تغییر کاتالوگ وابسته شود |
| Order/Payment/Refund | نگهداری immutable/قابل ممیزی؛ حذف فیزیکی عادی ممنوع |
| Wallet/Ledger | append-only و reversal؛ اصلاح با posting جبرانی نه update balance history |
| VPN account | lifecycle مستقل: disable/expire/cleanup؛ retention بر اساس سیاست محصول و provider |
| Webhook delivery/notification | retention زمان‌دار و حذف امن payload حساس پس از پایان دوره |
| Audit/security events | retention مبتنی بر ریسک، حریم خصوصی و الزام قانونی |
| Receipt/file object | حذف فایل فقط وقتی هیچ مرجع قانونی/مالی یا retention hold وجود ندارد |

این جدول پیشنهاد target است؛ مدت retention از کد به‌تنهایی قابل استنتاج نیست و باید تصمیم محصول/حقوقی باشد.

## 8. الزامات اصلاح و معیار پذیرش

- **MEL-DATA-DB-024-001:** تمام uniqueها باید دامنه‌ی platform/store/user/provider را در data dictionary مشخص کنند.
- **MEL-DATA-DB-024-002:** برای هر رابطه‌ی دارای store_id، invariant هم‌فروشگاهی یا platform-wide بودن مستند شود.
- **MEL-SEC-TENANT-024-001:** هر route reseller باید تست منفی دسترسی به order/payment/wallet/VPN/coupon متعلق به store دیگر داشته باشد.
- **MEL-SEC-TENANT-024-002:** تمام گزارش‌ها باید طبقه‌بندی شوند: platform-admin-only یا tenant-scoped؛ در دسته‌ی دوم store scope باید اجباری باشد.
- **MEL-DATA-DB-024-003:** روابط مالی حیاتی در صورت امکان با composite FK enforce شوند.
- **MEL-DATA-DB-024-004:** برای هر ستون NOT NULL، منبع default (ORM یا DB) مشخص و تست insert مستقیم DB اضافه شود.
- **MEL-DATA-DB-024-005:** migration parity علاوه بر تعداد جدول/FK، index definition، predicate، uniqueness، nullability، default، check، sequence و trigger را مقایسه کند.
- **MEL-PERF-DB-024-001:** ایندکس‌های کاندید تنها پس از EXPLAIN و benchmark افزوده شوند.
- **MEL-DATA-LIFECYCLE-024-001:** برای هر aggregate ماتریس archive/disable/delete/retention و اثر FK ثبت شود.

## 9. اولویت اجرای اصلاحات

1. ابتدا route-to-query و authorization گزارش‌ها را تکمیل و تست منفی cross-store بنویسید.
2. invariantهای هم‌فروشگاهی پرداخت، سفارش، refund، رسید بانکی و VPN account را در service تست کنید.
3. ناسازگاری‌های موجود را در DB پیدا کنید؛ سپس composite FK را مرحله‌ای اضافه کنید.
4. ماتریس دامنه‌ی uniqueها و defaultها را تثبیت کنید.
5. workloadهای اصلی را روی PostgreSQL اندازه‌گیری و ایندکس‌ها را بهینه کنید.
6. سیاست retention و deletion را برای هر aggregate تصویب کنید.

## 10. محدودیت‌های این ممیزی

این سند بررسی ایستا بر اساس مدل‌ها و چند مسیر Query اصلی است. هنوز موارد زیر برای بستن ممیزی لازم‌اند:
- پیمایش تمام call siteهای `analytics_queries._load/_snapshot` و route authorization؛
- پیمایش همه‌ی StoreScope و scope builderها؛
- بررسی همه‌ی delete/update و عملیات archive در تمام ماژول‌ها؛
- اجرای تست cross-store در PostgreSQL؛
- مقایسه‌ی دقیق metadata و migration index-by-index؛
- EXPLAIN روی dataset واقع‌گرایانه.

تا انجام این موارد، DB-24-01 تا DB-24-07 باید به‌عنوان یافته/ریسک ممیزی تلقی شوند، نه اثبات وجود exploit در محیط عملیاتی.
