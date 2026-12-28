# طرح مدل داده و migration (Phase 1)

مرجع تصمیم: [ADR-001](../architecture/decisions/ADR-001-sales-destinations.md). هر گام یک revision و یک commit جدا است.

## جدول‌های هدف

### `destinations` (تغییر نام `servers`)
| ستون | معنی |
|---|---|
| `id`, `panel_id`, `name`, `location` | هویت داخلی |
| `target` (JSON) | پیکربندی صریح ساخت اکانت |
| `target_type` | `group` \| `template` \| `inbound` \| `none` (provider بدون مقصد قابل انتخاب) \| `legacy` |
| `remote_target_id` | شناسه پایدار مقصد روی پنل؛ برای `none` و `legacy` خالی |
| `remote_name`, `remote_state` | آخرین نام دیده‌شده؛ `present` \| `missing` \| `unknown` |
| `remote_usage`, `remote_usage_at` | شمارش خود پنل و زمان آن |
| `capacity`, `capacity_source` | سقف و منبع شمارش (`panel` \| `melorin`) |
| `is_enabled`, `allow_test`, `sellable`, `sellable_reason`, `destination_health` | وضعیت فروش و سلامت |

قید یکتا: `(panel_id, target_type, remote_target_id)` وقتی `remote_target_id` خالی نیست.

### `bundle_destinations` (جایگزین `bundle_members`)
`bundle_id`, `destination_id` (یکتا با هم), `is_enabled`, `sales_limit`, `sold_count`, `sort`, `label`. ظرفیت ندارد.

### `destination_reservations`
`order_id` (یکتا), `destination_id`, `bundle_id`, `status`: `held` → `consumed` | `released`.

### سایر کلیدها
| قبل | بعد |
|---|---|
| `vpn_accounts.server_id` | `vpn_accounts.destination_id` (همان مقادیر) |
| `orders.allocated_server_id` | `orders.destination_id` (همان مقادیر) |
| `orders.selected_panel_id` | `orders.selected_destination_id` |

## معنای ظرفیت
- `local`: اکانت‌های `active`/`provisioning` مقصد، بدون اکانتی که سفارشش هنوز رزرو `held` دارد.
- `held`: رزروهای `held` مقصد.
- `capacity_source=melorin`: `used = local + held`.
- `capacity_source=panel`: `used = max(local, remote_usage + اکانت‌های محلی ساخته‌شده پس از remote_usage_at) + held`.
  آمار ناموجود یا قدیمی‌تر از ۱۰ دقیقه یعنی **غیرقابل فروش**. template و inbound و `none` فقط `melorin`.
- سقف‌های فروش بسته و `bundle_destination`: `sold_count + held` همان بسته.

## شرایط قابل فروش بودن مقصد
فعال، پنل فعال و سالم، `target_type` معتبر (نه `legacy`)، `remote_state` غیر `missing`، `sellable`، ظرفیت معلوم و خالی،
و عضویت فعال در بسته با سقف فروش باز.

## ترتیب revisionها
1. `0006_destinations`: تغییر نام جدول، ستون‌ها، ایندکس‌ها و قیدها. بدون تغییر رفتار.
2. `0007_destination_identity`: ستون‌های هویت و مصرف remote؛ backfill فقط از Target صریح تک‌مقداری،
   بقیه `legacy`. برای هویت تکراری قدیمی‌ترین رکورد هویت را نگه می‌دارد.
3. `0008_bundle_destinations`: هر عضویت پنل به مقصدهای همان پنل باز می‌شود. `sold_count` و `sales_limit` فقط روی ردیف اول
   می‌مانند؛ اگر عضویت سقف داشت ردیف‌های بعدی غیرفعال ساخته می‌شوند تا سقف مؤثر زیاد نشود.
   `selected_panel_id` فقط وقتی پنل دقیقاً یک مقصد دارد نگاشت می‌شود.
4. `0009_destination_reservations`: جدول رزرو؛ برای سفارش ناتمامی که مقصد ثابت دارد رزرو `held` ساخته می‌شود.

هیچ سفارش یا اکانتی حذف نمی‌شود. مورد مبهم `legacy` می‌شود (غیرقابل فروش، اتصال اکانت‌ها حفظ) و حدس زده نمی‌شود.

## بازگشت
downgrade ساختار را برمی‌گرداند ولی نگاشت داده را نه؛ بازگشت داده = restore همان dump پیش از upgrade (اجباری).

## وضعیت داده نصب آزمایشی
۱ مقصد با Target خالی → `legacy`؛ ۱ بسته بدون عضو؛ سفارش و اکانت صفر. پس از ارتقا چیزی قابل فروش نیست تا مدیر
گروه‌های لازم را به‌عنوان مقصد ثبت و در بسته انتخاب کند (امروز هم خرید پس از پرداخت شکست می‌خورد).
