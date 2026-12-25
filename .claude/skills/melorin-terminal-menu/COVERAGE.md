# ماتریس پوشش منو (مبنای `v0.4.0`)

وضعیت آزمون: `-` هنوز ندارد، `stub` با docker/curl جعلی در کانتینر، `real` روی سرور دورریختنی.

## صفحه‌ها
| صفحه (کد فعلی) | گزینه‌ها | آزمون |
|---|---|---|
| Main (`main_menu`) | 1 Install، 2 Update، 3 Edit .env، 4 Web panel، 5 Service، 6 Status، 7 Uninstall، 8 Doctor، 9 Backups، 10 Move here، 11 Move away، 0/q/Enter خروج، نامعتبر | - |
| Edit .env (`edit_env`) | توکن ربات، دامنهٔ فروشگاه، دامنهٔ ادمین، ویرایشگر، Telegram ID ادمین، بازگشت | - |
| Web panel (`web_panel`) | health، reset password، خاموش‌کردن IP allowlist، بازگشت | - |
| Service (`service_menu`) | ps، start، stop (با تأیید)، restart همه، restart یک سرویس، logs، بازگشت | - |
| Backups (`backup_menu`) | now، list، verify، restore، key، move، export، بازگشت | - |
| Backup key (`bk_key_menu`) | زیرگزینه‌ها | - |
| Restore (`bk_menu_restore`) | نام یا مسیر، کلید | - |
| Install | پنج پرسش و نام فروشگاه؛ نسخهٔ نصب‌شده: اجرای دوباره | - |
| Uninstall (`do_uninstall`) | تأیید با تایپ DELETE | - |

## دستورها
| دستور | آزمون |
|---|---|
| menu (با/بدون TTY) | - |
| install [options] | - |
| update [--latest] | - |
| version / --version / -V | - |
| status | - |
| doctor | - |
| panel | - |
| backup ... | `scripts/test_backup_cli.sh` |
| restore / resume | `scripts/test_backup_cli.sh` |
| export / move | `scripts/test_move.sh` |
| domain | `scripts/test_backup_cli.sh` |
| restart / logs [service] | - |
| help / -h / --help / دستور ناشناخته | - |
