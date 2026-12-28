# گزارش بازطراحی مسیر فروش (Panel / Destination / Bundle)

شاخه: `refactor/sales-destination-architecture-r1` · مبنا: `v0.5.0` (`a363864a`) · تصمیم: [ADR-001](../architecture/decisions/ADR-001-sales-destinations.md) ·
جزئیات گام‌به‌گام: [پیشرفت](sales-destination-redesign-progress.md)

## معماری تحویل‌شده

| مفهوم | مسئولیت |
|---|---|
| Panel | فقط اتصال فنی به سرویس خارجی |
| Destination | یک شیء واقعی پنل (group / template / inbound)؛ تنها مالک ظرفیت، مصرف و سلامت |
| BundleDestination | عضویت مقصد در بسته (ترتیب، برچسب، سقف فروش همان بسته) |
| Bundle | سیاست تجاری: خودکار/دستی، توزیع، نام کاربری |
| BundleProduct | پکیج و قیمت در بسته |
| DestinationReservation | جای رزروشدهٔ یک سفارش تازه، در همان تراکنش برداشت وجه |

همهٔ کانال‌ها (وب، ربات اصلی، ربات نمایندگی) از یک قاعدهٔ واحد (`catalog/allocation`) استفاده می‌کنند.

## روش‌های توزیع (حالت خودکار)

| روش | مقصد انتخاب‌شده |
|---|---|
| `least_active` (کمترین اکانت فعال) | کمترین اکانت در حال سرویس به‌علاوهٔ خریدهای پرداخت‌شده؛ شمارش نامعلوم آخر صف |
| `round_robin` (پیش‌فرض) | مقصدی که دیرتر از بقیه نوبت گرفته |
| `least_fill` | کمترین نسبت پرشده به ظرفیت |
| `fill_first` | به ترتیب بسته تا پر شدن |

قاعدهٔ واجد شرایط بودن (فعال، سالم، دارای ظرفیت معلوم) پیش از هر روش و برای همه یکسان است. جزئیات: ADR-001.

## راه‌اندازی فروش روی نصبی که از v0.5.0 ارتقا یافته

مقصدهای قدیمیِ بدون Target مشخص، `legacy` می‌شوند و **فروخته نمی‌شوند**؛ بسته‌ای هم که مقصد ندارد عرضه نمی‌شود. پس از ارتقا:

1. «پنل‌ها و مقصدهای فروش» ← «پنل‌های متصل» ← «ساخت از روی گروه/اینباندها»: گروه‌های فروشی را انتخاب و ظرفیت هرکدام را تعیین کنید.
2. مقصد قدیمی `legacy` را ویرایش و به یک گروه وصل کنید، یا حذفش کنید.
3. «بسته‌های فروش»: مقصدها را به بسته اضافه و حالت خودکار/دستی را تعیین کنید.
4. در «مقصدهای فروش» مطمئن شوید وضعیت «آماده فروش» است (در غیر این صورت دلیلش کنار مقصد نوشته می‌شود).
5. یک خرید آزمایشی انجام دهید و اکانت ساخته‌شده را روی پنل بررسی کنید.

## ماتریس پذیرش

| # | سناریو | تست |
|---|---|---|
| 1 | هر گروه انتخاب‌شده دقیقاً یک مقصد | `wizard_creates_one_destination_per_group_skips_existing_and_uses_default_capacity` |
| 2 | sync دوباره مقصد تکراری نمی‌سازد | `one_panel_object_can_only_be_registered_once` |
| 3 | تغییر نام گروه همان مقصد را نگه می‌دارد | `refresh_follows_the_panel_object_through_rename_and_removal` |
| 4 | مقصد مشترک، ظرفیت مشترک (با دو بسته آزموده شده) | `one_destination_in_two_bundles_has_one_capacity` |
| 5 | خاموش‌کردن عضویت در یک بسته بر بقیه اثر ندارد | `admin_changes_one_membership_without_touching_the_other_bundles` |
| 6 | بستهٔ بدون مقصد فعال فروخته نمی‌شود | `a_bundle_without_any_destination_is_refused_before_payment` |
| 7 | مقصد ناسالم/غیرفعال/پر/آمار کهنه فروخته نمی‌شود | `unhealthy_or_disabled_servers_are_rejected`، `full_server_is_rejected`، `a_missing_or_old_count_stops_new_sales_and_shows_no_free_room` |
| 8، 9 | انتخاب دستی فقط از مقصدهای همان بسته | `manual_bundle_requires_one_of_its_own_destinations` |
| 10، 13 | مقصد در سفارش ثابت می‌ماند و worker همان را می‌سازد | `the_worker_gets_the_reserved_destination_and_never_another` |
| 11 | دو خرید هم‌زمان آخرین جا را نمی‌گیرند | `only_one_of_two_parallel_payments_gets_the_last_place` |
| 12 | پرداخت ناموفق جایی را نگه نمی‌دارد | `a_payment_that_fails_leaves_no_place_held` |
| 14 | خطای موقت تکرار، خطای دائمی برگشت وجه | `transient_panel_error_schedules_a_delayed_retry_and_keeps_the_money`، `permanent_panel_error_is_refunded_at_once_instead_of_retried` |
| 15 | refund تکراری دوباره پرداخت نمی‌کند | `admin_refund_restores_wallet_once_and_is_idempotent`، `repeated_refund_after_success_is_a_noop_on_real_locks` |
| 16 | تمدید، مقصد اکانت را نگه می‌دارد | `three_renewals_stay_on_the_original_destination_and_never_allocate` |
| 17 | قواعد یکسان در هر سه کانال | `bot_and_site_share_one_core_order_endpoint`، `reseller_bot_sends_the_chosen_destination` |
| 18 | داده و اکانت‌های قدیمی پس از migration سالم‌اند | تست‌های `0006` تا `0009`، `an_account_sold_before_the_redesign_renews_after_the_upgrade` |
| 19 | Target مقصد تازه دقیقاً یک شیء است | `a_new_destination_names_exactly_one_panel_object`، `a_legacy_destination_covers_a_group_without_owning_it` |
| 20 | ظرفیت نامعلوم هرگز ظرفیت آزاد نیست | `a_missing_or_old_count_stops_new_sales_and_shows_no_free_room` |

## محدودیت‌های شناخته‌شده

- مقصد از نوع **template یا inbound** فقط با شمارش خود ملورین سنجیده می‌شود. اگر تمپلیتی و همان گروه‌های آن هم‌زمان مقصد باشند،
  فروش تمپلیت می‌تواند کاربران گروه را از ظرفیت تعیین‌شدهٔ مقصد گروهی بالاتر ببرد. برای ظرفیت دقیق، مقصد گروهی بسازید.
- روی پنل واقعی PasarGuard خرید و تمدید با مقصد گروهی (کلون دیتابیس) و صف‌کردن، شروع پکیج بعدی و تغییر پلن (سطح آداپتر،
  گروه اکانت ثابت ماند) آزموده شده است؛ مقصد template و inbound روی پنل واقعی آزموده نشده.
- تست‌های backup گاهی زیر بار با `age ... exit -13` شکست می‌خورند (ایراد از پیش موجود در `backup/bundle.py`).

- ربات‌ها در تست واقعی با کلاینت ساختگی تلگرام اجرا شده‌اند و رابط مرورگر وب‌سایت روی پنل واقعی آزموده نشده است.
- **تصمیم باز مالک:** با منبع ظرفیت `panel` آیا اکانت‌های منقضی و تمام‌حجم باید ظرفیت مقصد را پر کنند؟

## ارتقا

1. backup (`melorin backup now` یا `pg_dump -Fc`) و بررسی checksum.
2. `umask 022 && docker compose build`
3. `docker compose run -T --rm api alembic upgrade head` (مقصد: `0010_destination_live_users`)
4. `docker compose up -d` و سپس مراحل «راه‌اندازی فروش».

## بازگشت (rollback)

**الف) بلافاصله پس از ارتقا، پیش از تنظیم بسته‌ها و فروش** (رفت‌وبرگشت `0005 ↔ 0010` روی کلون دیتابیس آزموده شده است):

```bash
cd /opt/melorin && umask 022
docker compose stop api worker telegram_main telegram_reseller backup
docker compose run -T --rm --no-deps api alembic downgrade 0005_upstream_bot_ops
git switch --detach v0.5.0 && docker compose build && docker compose up -d
```

توجه: downgrade مرحلهٔ `0008` عضویت «مقصد در بسته» را به «کل پنل در بسته» برمی‌گرداند `0009` رزروها را حذف می‌کند و `0010` بسته‌های `least_active` را به `round_robin` برمی‌گرداند.
پس از تنظیم بسته‌ها یا شروع فروش، از downgrade استفاده نکنید.

**ب) بازگردانی backup پیش از بازطراحی** (هر چه پس از آن ثبت شده از دست می‌رود؛ روی دیتابیس موقت آزموده شده که فایل
بازیابی می‌شود و به `0005` می‌رسد؛ جابه‌جایی نام دیتابیس زیر روی نصب اجرا نشده است):

```bash
cd /opt/melorin && umask 022
docker compose stop api worker telegram_main telegram_reseller backup
docker compose exec -T postgres psql -U melorin -d postgres -c 'ALTER DATABASE melorin RENAME TO melorin_before_rollback'
docker compose exec -T postgres createdb -U melorin melorin
docker compose exec -T postgres pg_restore -U melorin -d melorin --no-owner --exit-on-error \
  < /root/melorin-redesign-backups/pre-redesign-20261226T063029Z.dump
docker compose exec -T redis redis-cli flushdb
git switch --detach v0.5.0 && docker compose build && docker compose up -d
```
