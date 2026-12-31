# پرداخت، کیف پول و مالی / Payments, Wallet & Finance

> **وضعیت / Status:** مرجع جاری / Current canonical
> **آخرین بازبینی / Last review:** 2026-11-19
> **فهرست / Index:** [00](00-DOCUMENTATION-INDEX.md)

## بخش فارسی

**هدف:** پرداخت، کیف پول، دفترکل و یکپارچه‌سازی کیف پول.

**مسئولیت‌ها (تفکیک شده):** Payments دریافت و تأیید پول را انجام می‌دهد؛ Wallet اعتبار قابل استفاده مشتری را نگه می‌دارد؛ Consolidation اعتبار حساب‌های یک شخص را تجمیع می‌کند. تجربهٔ مشتری یک کیف پول است؛ بک‌اند سه مسئولیت جدا.

**قواعد:** همهٔ خریدها از Wallet همان Store؛ پرداخت خارجی فقط شارژ است؛ هر تغییر موجودی یک تراکنش متوازن دفترکل با کلید idempotency است. کیف پول هر (Store، Currency) مستقل است و جمع نمی‌شود.

**چرخهٔ ایجاد پرداخت و نتیجهٔ نامعلوم:** رکورد پرداخت قبل از تماس با درگاه با وضعیت `creating` و همان کلید idempotency پایدار می‌شود. درخواست تکراری در زمان اجرای تماس، `409 PAYMENT_INTENT_IN_PROGRESS` می‌گیرد و هرگز تماس دوم با درگاه ایجاد نمی‌کند. خطاها دو دسته‌اند: **رد قطعی** (درگاه پاسخ داده و رد کرده) → `create_failed` و همان کلید می‌تواند دوباره تلاش کند؛ **نامعلوم** (timeout/خطای شبکه) → `create_unknown` و نیازمند تطبیق ادمین؛ همان کلید دیگر ایجاد را تکرار نمی‌کند. lease رهاشده پس از ۱۲۰ ثانیه نیز به `create_unknown` ارتقا می‌یابد. آداپتورهای بدون اثر بیرونی (`create_has_external_side_effect = False`، مثل کارت‌به‌کارت) همیشه امن تکرار می‌شوند. ردیف‌های قدیمی که `external_ref` یا `instructions` دارند کامل تلقی می‌شوند. callback با شناسهٔ تطبیق‌نیافته به‌تنهایی مجوز اتصال تراکنش یا شارژ نیست و در صف تطبیق می‌ماند.

**تطبیق ادمین:** `POST /admin/payments/{id}/reconcile-create` با `action=bind` (شناسهٔ تراکنش درگاه که ادمین در پنل درگاه تأیید کرده) یا `action=abandon` (پرداخت ناموفق می‌شود و مشتری با کلید جدید شروع می‌کند). هر دو در audit ثبت می‌شوند؛ لیست `/admin/payments` پرچم `reconciliation_required` را نشان می‌دهد.

**یکپارچه‌سازی:** کیف پول مبدأ حذف نمی‌شود (وضعیت `consolidated` + `consolidated_into_id`)؛ درخواست‌های جدید به کیف پول مرکزی می‌روند. مانع‌ها: پرداخت/سفارش در جریان، حساب نماینده، بدهی. جزئیات در سند 08.

**کارت‌به‌کارت:** تأیید خودکار رسید با OCR و پیامک بانکی (تنظیمات ادمین؛ کلید API رمزنگاری و فقط‌نوشتنی)؛ قرارداد ارز/پرداخت I40 در مواد ادغام‌شده.

## English section

**Purpose:** payments, wallet, ledger and wallet consolidation.

**Responsibilities (kept separate):** Payments receives and confirms money; Wallet holds the customer's usable credit; Consolidation merges the credit of one person's accounts. The customer sees one wallet; the backend keeps three responsibilities.

**Rules:** every purchase is paid from the Wallet of the same Store; external payment only tops up; every balance change is a balanced ledger transaction with an idempotency key. Each (Store, Currency) wallet is independent and never summed with another.

**Payment-intent creation and unknown outcomes:** persist the payment as `creating` before calling the gateway. A duplicate request while the call is in flight receives `409 PAYMENT_INTENT_IN_PROGRESS` and never starts a second gateway request. Failures are split in two: a **definitive rejection** (the provider answered and refused) is stored as `create_failed` and the same key may retry; an **unknown outcome** (timeout/transport error) is stored as `create_unknown` and requires admin reconciliation, and the same key never reissues create. An abandoned `creating` lease is promoted to `create_unknown` after 120 seconds. Adapters with no external side effect (`create_has_external_side_effect = False`, e.g. manual card) are always safe to replay. Legacy rows that already hold an `external_ref` or `instructions` count as complete. An unmatched callback authority alone must not be attached to a payment or credit a wallet; it stays for reconciliation.

**Admin reconciliation:** `POST /admin/payments/{id}/reconcile-create` with `action=bind` (the provider transaction id the admin confirmed in the gateway panel) or `action=abandon` (the payment fails and the customer starts over with a new key). Both are audited; `/admin/payments` exposes the `reconciliation_required` flag.

**Future adapter contract:** automated recovery may be enabled only after an adapter provides provider-enforced idempotent creation and an authoritative lookup that binds the provider transaction to this Melorin payment ID. Until then an unknown create outcome stays fail-closed.

**Consolidation:** source wallets are not deleted (status `consolidated` + `consolidated_into_id`); new requests go to the central wallet. Blockers: in-flight payment/order, reseller account, debt. Details in doc 08.

**Card-to-card:** automatic receipt verification with OCR and bank SMS (admin settings; the API key is encrypted and write-only); the I40 currency/payment contract is in the merged material.

## مواد ادغام‌شده / Merged source material

> متن اصلی اسناد قبلی بدون حذف محتوا در این بخش حفظ شده است (هر متن به زبان اصلی خود). / Original text of the previous documents, preserved without dropping content (each in its original language).

### منبع / Source: `15-PAYMENTS-WALLET-FINANCE.md`

#### Card-to-card receipt auto verification / تأیید خودکار رسید کارت‌به‌کارت

Branch: `feat/auto-card-receipt-verification` · Migration `0032_bank_sms_auto_verify`

##### English

###### Idea
A receipt screenshot can be forged; the deposit SMS the bank sends to the store owner's phone cannot. The owner's phone
forwards every bank SMS to Core. Core parses it, stores it once, and pays the matching customer receipt: the wallet is
credited through the normal `mark_succeeded` path (row locks + ledger idempotency key), so a duplicate SMS, a retry or a
race can never credit twice. Anything that is not 100% unambiguous stays in the manual review queue - Core never guesses
with money.

###### Flow
1. Customer creates a wallet top-up (`manual_card`), pays by card-to-card and uploads the receipt image - **nothing else**.
   Core reads the facts off the image itself (see "Reading the receipt"): time, amount, source-card tail, reference.
2. The bank SMS arrives at `POST /api/v1/payments/bank-sms/{store_id}` (header `X-Webhook-Token` or `Authorization: Bearer`).
3. Core matches by: same amount (Rial; IRT x 10) · SMS time not before the request and inside `window_minutes` ·
   receipt time equals SMS time within `time_tolerance_minutes` (default 5, +59 s, minute resolution; a real Mellat receipt/SMS pair differed by 3 min) · exactly one candidate
   (or a strictly closest claimed time). Otherwise: `ambiguous` (admin/reseller is notified) or `unmatched`.
4. Order of arrival does not matter: receipt-then-SMS is matched on ingest, SMS-then-receipt is matched when the receipt is
   uploaded, and the worker job `bank_sms_reconcile` re-checks open deposits periodically.

###### Reading the receipt (no typing by the customer)
`modules/payments/receipt_ocr.py` has two interchangeable engines (`MELORIN_RECEIPT_OCR_ENGINE=auto|vision|tesseract|off`):

| Engine | Accuracy | Privacy / cost |
|---|---|---|
| `vision` (default when `MELORIN_RECEIPT_OCR_API_KEY` is set; Anthropic Messages API, model `MELORIN_RECEIPT_OCR_MODEL`) | reads any bank app and font | the receipt image is sent to the provider; per-image API cost |
| `tesseract` (local; `tesseract-ocr-fas` is installed in the API image) | depends on the app's font | offline and free |

Measured on the owner's example (Blu bank dark receipt): local Persian tesseract read the amount as 1,000,000 instead of 1,500,000
and missed the time and reference, so **use `vision` for production**; with tesseract such receipts fall back to review.
Safety does not depend on the reading: it is only a *claim*. Rules: the amount on the receipt must equal the request
(otherwise the receipt is blocked from auto-pay, `receipt_amount_mismatch`); a time in the future is dropped as a misread; a
reading failure never blocks the upload; PDFs are not read. If no time could be read the customer sees one fallback field
("time on the receipt"), typed values override OCR. `PaymentOut.receipt_read` returns what was read and from where.

###### SMS format (Qarz al-Hasaneh Mehr Iran, also generic core-banking)
```
302570009152325001      ACCOUNT number of the card (same in every SMS, not a per-transaction id)
1,500,000+              signed amount in Rial (+ deposit, - withdrawal)
1405/8/2-22:50          Jalali date-time, Tehran time
مانده:107,923,032       balance
```
Because the first line is the account number, an SMS is identified by account + amount + time + **balance after the deposit**
(two deposits of the same amount in the same minute stay two SMS). Setting `account_number` (store settings) makes Core ignore
SMS of any other account the phone may forward. Persian/Arabic digits and separators are normalized; line order and extra lines are tolerated. Withdrawals and unparsable
texts are stored but never matched. A balance that does not follow from the previous SMS raises a *balance gap* warning
(an SMS was probably missed).

###### Setup (owner)
1. Admin panel -> Payments -> "تأیید خودکار با پیامک بانک" (reseller: panel tab "تأیید خودکار بانک"). Save once: the
   webhook token is shown **once** (only its SHA-256 is stored). Rotating it revokes the old one.
2. On the phone that receives the bank SMS install an SMS-forwarder app and add a webhook:
   `POST https://<your-domain>/api/v1/payments/bank-sms/<store_id>` · header `X-Webhook-Token: <token>` ·
   JSON body `{"text": "<sms body>", "sender": "<sender>"}` (form-encoded `text=`/`message=`/`body=` also works).
3. Enter the account number (first SMS line), optionally restrict `senders`, set `max_auto_amount_rial`, tune the window. Switch "شارژ خودکار" on.
   With it off, Core only *suggests* matches and a human confirms.

###### Verified against 11 real receipts
All eleven receipt/SMS pairs of the owner (Blu bank x3, Bank Melli x2, Bank Mellat x2, Wepod x2, Asan Pardakht, Refah) are pinned in
`tests/test_bank_sms_real_samples.py` and are paid automatically. Two real-world quirks drove the rules:
- **SMS lag:** the bank SMS can be stamped minutes after the receipt (3 min measured) -> default tolerance 5 min.
- **12-hour clock:** Asan Pardakht printed `03:44` for a 15:44 transfer. A claimed time exactly half a day away is also tried
  (`accept_12h_clock`, decision reason `unique_candidate_clock12h`). It never overrides amount, request window or uniqueness; two
  receipts that fit only because of this stay `ambiguous`.
- Wepod prints Toman: the reader converts to Rial (x10) before comparing.

###### Security notes and known limit
- Webhook: token compared in constant time, one generic 401 for every failure, rate limited (120/min), body capped.
- Idempotent: every SMS has a fingerprint (serial + amount + time); forwarder retries create no second row or credit.
- Every decision is audited (`payment.bank_sms_matched`, `bank_sms.source_saved`, `bank_sms.token_rotated`).
- **Limit:** a bank SMS does not contain the payer. Two different people paying the same amount in the same minute is
  resolved only by the claimed time; if only one of them uploaded a receipt, that receipt is paid. Keep
  `require_claimed_time` on, set `max_auto_amount_rial`, and use unique amounts or small windows for high-value stores.

###### OCR settings in the panel
Admin -> Settings -> "خواندن خودکار رسید (OCR)" chooses the engine (vision / tesseract / auto / off), the vision API key (stored Fernet-encrypted,
write-only, never returned or audited), model, service URL (https only), timeout and tesseract languages, and has a live connection test
(`PUT /admin/integrations/receipt-ocr`, `POST .../test`). A panel-saved config wins; until then the `MELORIN_RECEIPT_OCR_*` env values apply.
The OCR config is platform-wide: reseller stores use the same engine.

###### Time-boxed manual review (provisional credit)
Anything ambiguous goes to manual review. The customer must not wait for an offline human: when a receipt has waited `minutes` (default 5)
without a decision, `receipt_grace_job` (every minute) credits the wallet **provisionally** and the payment moves to a fast-review queue
(`payment.meta.provisional.state = open`). A human then **confirms** (credit stays) or **revokes** (ledger reversal `payment:<id>:provisional_revoke`,
payment -> failed, customer notified; the wallet can go negative if the credit was already spent and the shortfall is shown). A bank SMS that
arrives later and matches the payment confirms it automatically.

* Per store, **off by default** (`payments.grace.<store_id>`): `enabled`, `minutes` (1-60), `max_amount_rial` (5,000,000), `max_exposure_rial` (20,000,000),
  `max_open_per_user` (1), `max_open_per_origin` (2: open credits per uploader network; a network with a revoked credit gets none). Admin: Payments -> "بازبینی سریع و تأیید موقت"; reseller: bank-SMS tab.
* Never provisional: read amount != request, same receipt image (sha256) or reference already used, amount/exposure/per-customer cap reached,
  customer with a previously revoked provisional credit. The reason is shown in the queue and notified once.
* API: `GET/PUT /admin/stores/{id}/receipt-review[/settings]`, `POST .../receipt-review/{payment_id}` `{approve, note}` (same under `/stores/{id}/reseller/`).
  The plain payment-review route also resolves a provisional payment.
* Residual risk: a forged receipt can hold a provisional credit for up to the review time and the cap; keep the caps low.

###### Duplicate receipt picture (fingerprint check)
Independent of the bank SMS: at upload time the picture is compared with every earlier receipt by two fingerprints stored in
`payment_receipt_fingerprints` - the `sha256` of the bytes (computed by Core, trusted) and Telegram's `file_unique_id` (sent by the bot; it also
catches the same picture re-sent from another chat, where the bytes differ after Telegram re-compresses it). It helps receipts that have no SMS
(no forwarder, unparsed bank, late SMS) and also the ones that do.

* Per-store policy `payments.receipt_dup.<store_id>`: **`warn`** (default) accepts the receipt, stores `payment.meta.receipt_duplicate`, adds the earlier
  payment ids to the review notice, shows a "تصویر تکراری" badge in the review queue and `receipt_duplicate` in the admin payment list;
  **`block`** answers `409 RECEIPT_DUPLICATE` *before* anything is stored, so the payment stays open for another picture.
* Never a duplicate: the same payment sending the same picture again (retry). `block` ignores matches that are only `failed`/`cancelled`
  (a wrongly rejected customer can try again); `warn` still lists them with their status.
* A flagged picture is never credited provisionally (the grace sweep reports `duplicate_image`).
* Scope: matches are searched across all stores; a store owner sees only own-store payment ids, other stores are only counted.
* API: `GET/PUT /admin/stores/{id}/receipt-duplicates/settings` `{policy}`, `GET /admin/payments/{id}/receipt-duplicates`; reseller:
  `GET/PUT /stores/{id}/reseller/receipt-duplicates/settings`, `GET /stores/{id}/reseller/payments/{pid}/receipt-duplicates`.
  `POST .../payments/{id}/receipt` accepts an optional form field `file_unique_id` (letters, digits, `_`, `-`; anything else is dropped).
* Migration 0043 backfills a `sha256` fingerprint for every receipt already attached, so older pictures are covered too.
* Known limits: a picture edited pixel-wise (re-screenshot, crop) has another hash - the SMS/reference check remains the proof; `file_unique_id` is
  client-supplied, so it is advisory next to the hash; two simultaneous uploads of one picture can both pass `block` (no unique constraint, by design).

##### فارسی

###### ایده
عکس رسید قابل جعل است، اما پیامک واریزی که بانک برای گوشی صاحب فروشگاه می‌فرستد نه. گوشی صاحب فروشگاه هر پیامک بانک را به
Core می‌فرستد؛ Core آن را تحلیل و فقط یک بار ذخیره می‌کند و به رسید مشتریِ منطبق وصل می‌کند و کیف پول را از مسیر
معمولی `mark_succeeded` (قفل ردیف + کلید یکتایی دفتر) شارژ می‌کند؛ پس پیامک تکراری، تلاش مجدد یا رقابت هم‌زمان هرگز دو بار
شارژ نمی‌کند. هر چیزی که صددرصد بدون ابهام نباشد در صف بررسی دستی می‌ماند: با پول حدس زده نمی‌شود.

###### جریان
۱. مشتری شارژ کیف پول (کارت‌به‌کارت) می‌سازد، پرداخت می‌کند و **فقط تصویر رسید** را می‌فرستد. زمان، مبلغ، ۴ رقم آخر کارت مبدأ و
   شماره مرجع را خودِ Core از روی تصویر می‌خواند (بخش «خواندن رسید»).
۲. پیامک بانک به `POST /api/v1/payments/bank-sms/{store_id}` می‌رسد (هدر `X-Webhook-Token`).
۳. شرط‌های تطبیق: مبلغ برابر (ریال؛ تومان × ۱۰) · زمان پیامک بعد از درخواست و داخل بازه · زمان رسید با زمان پیامک در حد
   تلورانس برابر · فقط یک کاندید (یا نزدیک‌ترین زمان اعلامی به‌طور یکتا). در غیر این صورت «نیاز به بررسی» یا «در انتظار رسید».
۴. ترتیب رسیدن مهم نیست (اول رسید یا اول پیامک)؛ کار زمان‌بندی‌شده‌ی `bank_sms_reconcile` هم واریزهای باز را دوباره بررسی می‌کند.

###### خواندن رسید (بدون ورود اطلاعات توسط مشتری)
موتور با `MELORIN_RECEIPT_OCR_ENGINE` انتخاب می‌شود: **`vision`** (مدل بینایی، مثلاً Claude؛ برای هر بانک و هر فونتی دقیق است؛ نیاز به
`MELORIN_RECEIPT_OCR_API_KEY` دارد و تصویر رسید برای آن سرویس فرستاده می‌شود) یا **`tesseract`** (محلی و رایگان؛ دقت ارقام فارسی به فونت
اپ بانک بستگی دارد). روی فیش نمونه‌ی شما (بلوبانک، تیره) tesseract فارسی مبلغ را ۱٬۰۰۰٬۰۰۰ خواند (به‌جای ۱٬۵۰۰٬۰۰۰) و ساعت و مرجع را
نخواند؛ پس برای محیط واقعی `vision` را فعال کنید. ایمنی به درستیِ خواندن وابسته نیست: مبلغ رسید باید با مبلغ درخواست برابر باشد
(وگرنه خودکار پرداخت نمی‌شود)، زمان آینده‌ی خوانده‌شده حذف می‌شود، خطای OCR آپلود را متوقف نمی‌کند، و اگر زمان خوانده نشد فقط یک
فیلد جایگزین به مشتری نشان داده می‌شود.

###### نمونه‌ی پیامک (قرض‌الحسنه مهر ایران)
شماره حساب `302570009152325001` (در همه‌ی پیامک‌ها یکی است، نه شناسه‌ی تراکنش) · مبلغ `1,500,000+` ریال · زمان `1405/8/2-22:50` (تهران) · مانده `107,923,032`.
رسید متناظر: «۱٬۵۰۰٬۰۰۰ ریال — ۲۲:۵۰ شنبه ۲ آبان ۱۴۰۵ — کارت به کارت».

###### راه‌اندازی
۱. پنل ادمین ← پرداخت‌ها ← «تأیید خودکار کارت‌به‌کارت با پیامک بانک» (نماینده: تب «تأیید خودکار بانک»). با اولین ذخیره،
   توکن وبهوک **فقط یک‌بار** نمایش داده می‌شود (فقط هش آن ذخیره می‌شود).
۲. در گوشی‌ای که پیامک بانک را می‌گیرد، یک برنامه‌ی SMS Forwarder نصب و وبهوک POST بسازید:
   آدرس `https://دامنه‌ی-شما/api/v1/payments/bank-sms/<store_id>` · هدر `X-Webhook-Token` · بدنه‌ی JSON با کلیدهای `text` و `sender`.
۳. شماره حساب (خط اول پیامک) را وارد کنید تا پیامک حساب‌های دیگر نادیده گرفته شود، در صورت نیاز فرستنده‌ی مجاز، سقف مبلغ خودکار و بازه را تنظیم و «شارژ خودکار» را روشن کنید (خاموش = فقط پیشنهاد).

###### راستی‌آزمایی با ۱۱ رسید واقعی
هر ۱۱ جفت رسید/پیامک نمونه (بلوبانک، ملی، ملت، ویپاد، آپ، رفاه) در `tests/test_bank_sms_real_samples.py` ثبت شده و خودکار پرداخت می‌شود. دو نکته‌ی واقعی
قوانین را شکل داد: ۱) پیامک بانک ممکن است چند دقیقه دیرتر از رسید مهر شود (۳ دقیقه در ملت) ← تلورانس پیش‌فرض ۵ دقیقه؛ ۲) آپ ساعت ۱۵:۴۴ را
`03:44` چاپ کرده (ساعت ۱۲ساعته)؛ زمان اعلامیِ دقیقاً ۱۲ ساعت دورتر هم بررسی می‌شود (`accept_12h_clock`) و هرگز جای مبلغ، بازه‌ی درخواست یا یکتا بودن را نمی‌گیرد؛
اگر دو رسید فقط به‌خاطر همین قاعده جور شوند، «نیاز به بررسی» می‌ماند. ویپاد تومان چاپ می‌کند و قبل از مقایسه ×۱۰ می‌شود.

###### نکات امنیتی و محدودیت
توکن با مقایسه‌ی زمان‌ثابت بررسی می‌شود و برای هر خطا یک پاسخ ۴۰۱ یکسان برمی‌گردد؛ نرخ درخواست محدود است؛ هر پیامک اثر انگشت
(حساب + مبلغ + زمان + مانده‌ی بعد از واریز) دارد و ارسال مجدد اثری ندارد؛ همه‌ی تصمیم‌ها در audit ثبت می‌شود. **محدودیت:** پیامک بانک نام واریزکننده را ندارد؛ اگر دو نفر در یک
دقیقه مبلغ یکسان بپردازند فقط «زمان اعلامی» تفکیک می‌کند و اگر فقط یکی رسید بفرستد همان شارژ می‌شود. گزینه‌ی «زمان رسید الزامی»
را روشن نگه دارید و برای فروشگاه‌های پرمبلغ سقف شارژ خودکار بگذارید.

###### تنظیمات OCR در پنل
ادمین ← تنظیمات ← «خواندن خودکار رسید (OCR)»: انتخاب موتور (بینایی / Tesseract / خودکار / خاموش)، کلید API (رمزنگاری‌شده، فقط‌نوشتنی، هرگز
برگردانده یا audit نمی‌شود)، مدل، آدرس سرویس (فقط https)، مهلت و زبان Tesseract، و آزمایش زنده‌ی اتصال. تنظیم پنل بر env برتری دارد. این تنظیم
برای کل پلتفرم است و فروشگاه نمایندگان هم از همین موتور استفاده می‌کنند.

###### بازبینی دستی زمان‌دار (تأیید موقت)
هر حالت مبهم به بررسی دستی می‌رود. اگر تا `minutes` (پیش‌فرض ۵) دقیقه کسی تصمیم نگیرد، job دقیقه‌ای `receipt_grace_job` کیف پول را **موقت**
شارژ می‌کند و رسید در صف بازبینی فوری می‌ماند. ادمین/نماینده **تأیید نهایی** می‌کند یا **لغو** (برگشت اعتبار از دفتر کل؛ اگر مشتری خرج کرده باشد
کیف پول منفی و «کسری» نمایش داده می‌شود). پیامک بانکی که بعداً برسد و مطابق باشد، شارژ موقت را خودکار نهایی می‌کند.
برای هر فروشگاه **پیش‌فرض خاموش** است؛ سقف هر رسید، سقف کل اعتبار موقت باز و حداکثر باز برای هر مشتری قابل تنظیم است. موقت تأیید نمی‌شود:
مبلغ رسید با درخواست فرق دارد، تصویر یا مرجع تکراری است، سقف‌ها پر است، یا مشتری قبلاً شارژ موقت لغوشده داشته است.

###### تصویر رسید تکراری (اثر انگشت تصویر)
مستقل از پیامک بانک: هنگام بارگذاری، تصویر با همه‌ی رسیدهای قبلی با دو اثر انگشت مقایسه می‌شود که در `payment_receipt_fingerprints` ذخیره‌اند:
`sha256` بایت‌ها (محاسبه‌ی Core، قابل اعتماد) و `file_unique_id` تلگرام (از ربات؛ همان تصویر را که از گفتگوی دیگر دوباره فرستاده شده و بایت‌هایش
بعد از فشرده‌سازی تلگرام فرق دارد هم می‌گیرد). هم برای رسیدهای بدون پیامک مفید است و هم برای آن‌هایی که پیامک دارند.

* سیاست هر فروشگاه `payments.receipt_dup.<store_id>`: **`warn`** (پیش‌فرض) رسید را می‌پذیرد، در `payment.meta.receipt_duplicate` ثبت می‌کند، شناسه‌ی
  پرداخت‌های قبلی را به اعلان بازبینی اضافه می‌کند و نشان «تصویر تکراری» در صف و فیلد `receipt_duplicate` در فهرست پرداخت‌ها می‌گذارد؛
  **`block`** پیش از ذخیره‌ی هر چیزی `409 RECEIPT_DUPLICATE` می‌دهد و پرداخت برای تصویر دیگر باز می‌ماند.
* تکراری حساب نمی‌شود: ارسال دوباره‌ی همان تصویر برای همان پرداخت. در `block` تطبیق با پرداخت‌های فقط `failed`/`cancelled` نادیده گرفته می‌شود
  (مشتری که اشتباهی رد شده بتواند دوباره بفرستد)؛ در `warn` با وضعیتشان فهرست می‌شوند.
* تصویر علامت‌خورده هرگز تأیید موقت نمی‌شود (job با دلیل `duplicate_image` رد می‌کند).
* دامنه: جست‌وجو در همه‌ی فروشگاه‌هاست؛ صاحب فروشگاه فقط شناسه‌ی پرداخت‌های فروشگاه خودش را می‌بیند و فروشگاه‌های دیگر فقط شمرده می‌شوند.
* مهاجرت ۰۰۴۰ برای رسیدهای قبلی هم اثر انگشت `sha256` می‌سازد.
* محدودیت: تصویر دستکاری‌شده (اسکرین‌شات دوباره، برش) هش دیگری دارد و اثبات اصلی همان پیامک/مرجع است؛ `file_unique_id` را کلاینت می‌فرستد پس
  در کنار هش فقط مشورتی است؛ دو بارگذاری هم‌زمان یک تصویر در `block` هر دو می‌توانند رد شوند (قید یکتایی عمداً نیست).

### منبع / Source: `history/I40_CURRENCY_PAYMENT_CONTRACT.md`

#### I40: currency/payment contract

Added executable coverage for the IRT/IRR boundary and every PGClockBot-style
payment destination family. The tests prove that:

- IRT is converted to rial only at the Zarinpal adapter boundary.
- Explicit IRR values are sent unchanged.
- Manual card, external gateway, crypto, and Telegram Stars destinations accept
  only their declared currencies.
- A destination/currency mismatch fails before a payment is created.

This closes the application-level audit gap. Real Zarinpal and Telegram Stars
callbacks still require sandbox credentials and runtime evidence.

## Refund workflow (durable) / گردش استرداد پایدار

`payments.service.refund_payment` never calls a gateway inside the transaction that locks the payment.

1. **Claim** (short transaction): lock the payment, create or reclaim the `refund_operations` row (one per payment, unique `idempotency_key = payment:<id>:refund`), take a lease (`REFUND_LEASE_SECONDS`), commit.
2. **Gateway** (no transaction, no lock): call the adapter; on success commit `external_ref` on the operation *before* touching the ledger.
3. **Finalize** (short transaction): reverse the wallet credit with the idempotent ledger key, set the payment `refunded`, close the operation (`succeeded`).

Zarinpal refunds need the store's **Access Token** next to its Merchant ID. It is write-only: `PUT .../payment-destinations/zarinpal` (admin) and `PUT .../reseller/payment-config/zarinpal` accept `secret: {merchant_id, access_token?, clear_access_token?}` (omitted/blank = keep, value = replace, `clear_access_token` = delete; both at once = `422 PAYMENT_CONFIG_INVALID`); the GET views return only `has_access_token`. Without a token the adapter refuses the refund as a permanent failure and the operation goes to manual review.

States: `pending -> processing -> succeeded | failed | manual_review`. `failed` may be retried (max `REFUND_MAX_ATTEMPTS`, then `manual_review`). Providers without refund support (manual card, destination) answer `409 REFUND_NOT_SUPPORTED` and park in `manual_review`.
Recovery: `refund_recovery_job` (every 10 minutes) finishes operations that have `external_ref` but an expired lease (no second gateway call) and moves operations with an expired lease and no `external_ref` to `manual_review` (unknown outcome - never resent blindly; reconcile with the gateway by hand).
API errors: `REFUND_IN_PROGRESS` (409, live lease), `REFUND_MANUAL_REVIEW` (409).

## Gateway payment reconciliation (missing callbacks)

`payment_inquiry_reconcile_job` (every 15 minutes) asks the provider about gateway payments that are still `pending` after `RECON_MIN_AGE` (15 min) and have a bound `external_ref`. Payments in `creating` / `create_unknown` / `unknown` / `create_abandoned` are never inquired (a callback authority alone cannot bind them, see `reconcile_unknown_create`).

- **Inquiry is read-only.** It never credits and never changes the payment by itself. `PAID` / `VERIFIED` hand over to the same `handle_callback` verify path the customer's callback uses (authority + amount re-checked, row lock, ledger idempotency key), so a late, duplicate or racing callback can credit at most once.
- `FAILED` -> `mark_failed`. `REVERSED`, unrecognised states, or `IN_BANK` older than `RECON_STALE_AFTER` (24 h) -> `meta.reconciliation.needs_review = true`, audit `payment.reconcile_needs_review` and a warning log (alert on it). `IN_BANK` (younger) and provider errors stay `pending` and are retried with exponential backoff (10 min base, 6 h cap); every inquiry writes a `payment_attempts` row (`action=inquiry`).
- Claim = a short row-locked stamp of `meta.reconciliation.{last_at,count}`; the provider is called with no DB lock held.

استرداد در سه تراکنش کوتاه انجام می‌شود: ثبت عملیات و lease، تماس با درگاه بدون قفل، سپس معکوس‌سازی یک‌باره دفتر کل. نتیجهٔ نامعلوم درگاه هرگز دوباره ارسال نمی‌شود و به بررسی دستی می‌رود.

## منابع و ارجاع‌ها / References

- کد و تست‌های مرتبط در `apps/` و `scripts/`؛ سند فهرست: [00](00-DOCUMENTATION-INDEX.md).


## Ledger audit (read-only)

`wallet.ledger_audit(session)` is the executable invariant check: every transaction sums to zero, every wallet `balance` equals the sum of its ledger entries, and every reversal is the exact negation of the transaction it reverses. `ledger_audit_job` runs it daily at 20:50 UTC (00:20 Tehran); any finding is logged at ERROR level as `LEDGER AUDIT FAILED` with the offending ids - alert on that line. The audit never writes or corrects anything: a finding is a manual-review item. On PostgreSQL the first invariant is also enforced at COMMIT by the `ledger_entries_balanced` trigger (docs/19).


### به‌روزرسانی اجرایی 2026-12-28 — اصلاحات کیف پول و top-up
- شارژ و کسر دستی کیف پول Main Store از مسیر مشترک Core و ledger دوطرفه انجام می‌شود؛ endpointهای ادمین `GET/POST /api/v1/admin/users/{customer_id}/wallet` و جزئیات کاربر در Admin UI آن را مصرف می‌کنند.
- حساب مقابل Main Store از نوع `store:{store_id}:manual_wallet_adjustment` است؛ کیف پول و cash account نمایندگی جدا باقی می‌مانند. دلیل، actor، store و customer در audit ثبت می‌شوند؛ overdraft و idempotency-key reuse رد می‌شوند.
- top-up اختیاری می‌تواند purchase intent را در `Payment.meta` نگه دارد. این intent فقط انتخاب‌ها را نگه می‌دارد، نه قیمت را؛ بعد از تأیید top-up، quote تازه و تأیید مشتری لازم است.
- اعلان تأیید top-up در صورت وجود intent دکمه «ادامه خرید» دارد؛ اعتبار کیف پول و سفارش همچنان دو تراکنش ledger مستقل و idempotent هستند.
