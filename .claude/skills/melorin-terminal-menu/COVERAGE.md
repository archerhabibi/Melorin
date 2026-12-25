# ماتریس پوشش منو

وضعیت آزمون: `-` هنوز ندارد، `stub` با docker/curl جعلی در کانتینر (`scripts/test_menu.sh`)، `real` روی سرور دورریختنی.
«کلید» همان میان‌بر منو است.

## صفحه‌های تازه (`scripts/lib/menu.sh`)
| صفحه | کلید | گزینه‌ها | آزمون | هنوز آزموده نشده |
|---|---|---|---|---|
| Main | - | رسم، q/0/Esc، حالت ساده، 80×24 و 50 ستون، نصب‌نشده | stub | - |
| سربرگ | - | running/degraded/stopped/paused، سن بکاپ، آپدیت، بدون انتظار شبکه | stub | `unknown` (docker پاسخ ندهد) |
| Resume | r | فقط در حالت paused | stub (نمایش) | اجرای `resume` از منو |
| Status & health | 1 | گزارش و بازگشت | stub | - |
| Logs | 2 | همه، یک سرویس | stub | Ctrl-C وسط دنبال‌کردن |
| Update | 6 | رد با Ctrl-C / Ctrl-D | stub | پذیرش و اجرای دوباره‌ی منو |
| Move server | 8 | Move away، Move here | stub (فهرست) | خود export/move از منو (`test_move.sh` تابع‌ها را می‌آزماید) |
| Doctor | 9 | گزارش و بازگشت | stub | - |
| Danger zone → Uninstall | d | تأیید تایپی، لغو، حذف کامل | stub | `real` |
| Services | 3 | Containers، Start / apply، Restart (همه/یکی)، Stop (تایپ STOP)، Repair (رد)، پیام FAILED | stub | اجرای Repair، `real` |
| Settings | 4 | نمایش مقدارها، لغو هر پرسش (Enter/Ctrl-C/Ctrl-D)، توکن بدون نمایش، تغییر دامنه و اعمال، ویرایشگر بدون تغییر | stub | ذخیرهٔ Telegram ID، تغییر دامنهٔ ادمین، ویرایشگر با تغییر، `real` |
| Web panel | 5 | health، allowlist (پیش‌فرض نه / بله)، reset password (فراخوانی) | stub | پرسش‌های مخفی رمز، `real` |
| Backups | 7 | سن بکاپ و وضعیت کلید، List، لغو Restore (Ctrl-C/Ctrl-D/q/واژهٔ نادرست) | stub | Back up now و Verify از صفحه، restore کامل (`test_backup_cli.sh` تابع‌ها را می‌آزماید)، `real` |
| Backup key | 7 → 5 | لغو پرسش‌ها، تأیید نسخه، رد حذف کلیدِ تأییدنشده | stub | نمایش کلید، حذف کلید، `real` |
| Install | 1 | نصب‌نشده: پرسش‌ها، لغو با Ctrl-C | stub | نصب کامل، `real` |

## دستورها
| دستور | آزمون |
|---|---|
| menu (با/بدون TTY) | stub (با TTY)؛ بدون TTY: `test_one_line_installer.py` |
| install [options] | stub (`--help`، گزینهٔ بد، مقدار نامعتبر)؛ نصب کامل نه stub و نه `real` |
| update [--latest] | stub (ترتیب build → migrate → up بدون پشتیبان پیش از آپدیت، آرگومان بد)؛ `--latest` و `real` نه |
| version / --version / -V | stub |
| status | stub |
| doctor | stub (فقط‌خواندنی بودن) |
| panel | stub (باز شدن صفحه) |
| apply | stub (عادی و paused)؛ رفتار `.env` با docker واقعی روی پروژهٔ دورریختنی بررسی شد |
| restart [service] | stub |
| logs [service] | stub |
| backup ... | `scripts/test_backup_cli.sh` |
| restore / resume | `scripts/test_backup_cli.sh` |
| export / move | `scripts/test_move.sh` |
| domain | `scripts/test_backup_cli.sh`؛ نصب‌نشده: stub |
| help / -h / --help / دستور ناشناخته | stub |
