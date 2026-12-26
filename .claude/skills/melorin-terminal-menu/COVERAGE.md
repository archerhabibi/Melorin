# ماتریس پوشش منو

وضعیت آزمون: `-` هنوز ندارد، `stub` با docker/curl جعلی در کانتینر (`scripts/test_menu.sh`)، `real` روی سرور دورریختنی (workflow `Real server drill`: `scripts/e2e_menu.py` و `scripts/e2e_backup_restore.sh`).
«کلید» همان میان‌بر منو است.

## صفحه‌های تازه (`scripts/lib/menu.sh`)
| صفحه | کلید | گزینه‌ها | آزمون | هنوز آزموده نشده |
|---|---|---|---|---|
| Main | - | رسم، q/0/Esc، حالت ساده، 80×24 و 50 ستون، نصب‌نشده | stub + real (80×24) | 50 ستون و حالت ساده فقط stub |
| سربرگ | - | running/degraded/stopped/paused، سن بکاپ، آپدیت، بدون انتظار شبکه | stub | `unknown` (docker پاسخ ندهد) |
| Resume | r | فقط در حالت paused، اجرای resume و برداشتن pause | stub | `real` از منو (دستور `resume` واقعی آزموده شد) |
| Status & health | 1 | گزارش و بازگشت | stub + real | - |
| Logs | 2 | همه، یک سرویس، Ctrl-C وسط دنبال‌کردن | stub + real (همه، Ctrl-C) | یک سرویس `real` |
| Update | 6 | رد با Ctrl-C / Ctrl-D، پذیرش و اجرای دوباره‌ی منوی نسخهٔ تازه، پیام شکست پیش و پس از پشتیبان | stub + real (دنبال‌کردن شاخه) | رفتن به تگ release تازه `real` |
| Move server | 8 | Move away، Move here، لغو همهٔ پرسش‌ها | stub + real (Move away تمرینی) | Move here از منو `real` (`move` از CLI واقعی آزموده شد) |
| Doctor | 9 | گزارش و بازگشت | stub + real | - |
| Danger zone → Uninstall | d | تأیید تایپی، لغو، حذف کامل | stub + real | - |
| Services | 3 | Containers، Start / apply، Restart (همه/یکی)، Stop (تایپ STOP)، Repair (رد و پذیرش با نصب‌کنندهٔ جعلی)، پیام FAILED | stub + real (Containers، apply، Restart همه، Stop، Start، Repair) | Restart یک سرویس `real` |
| Settings | 4 | نمایش مقدارها، لغو هر پرسش، توکن بدون نمایش، Telegram ID با رقم فارسی، دامنهٔ فروشگاه و ادمین، ویرایشگر با و بدون تغییر | stub + real (Telegram ID، دامنهٔ فروشگاه) | توکن، دامنهٔ ادمین، ویرایشگر `real` |
| Web panel | 5 | health، allowlist (پیش‌فرض نه / بله)، reset password (فراخوانی) | stub + real (health، reset password، allowlist) | - |
| Backups | 7 | سن بکاپ و وضعیت کلید، Back up now، List، Verify، لغو Restore | stub + real (backup، list، verify، restore) | - |
| Backup key | 7 → 5 | لغو پرسش‌ها (و Enter)، تأیید نسخه، نمایش کلید، رد حذفِ تأییدنشده، حذف | stub + real (راهنما، تأیید نسخه، نمایش، حذف) | - |
| Install | 1 | نصب‌نشده: پرسش‌ها، لغو با Ctrl-C | stub + real (از منو) | از راه `get.sh`، دامنه و TLS واقعی، توکن ربات |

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
| restart [service] | stub؛ `real` در `e2e_backup_restore.sh` |
| logs [service] | stub |
| backup ... | `scripts/test_backup_cli.sh`؛ `real` در `e2e_backup_restore.sh` (`backup now`) |
| restore / resume | `scripts/test_backup_cli.sh`؛ `real` در `e2e_backup_restore.sh` |
| export / move | `scripts/test_move.sh`؛ `real` در `e2e_backup_restore.sh` |
| domain | `scripts/test_backup_cli.sh`؛ نصب‌نشده: stub |
| help / -h / --help / دستور ناشناخته | stub |

## آزمون زندهٔ فقط‌خواندنی (نه `real` به معنای بالا)
روی پشتهٔ در حال کار، از یک کپی موقت با guard روی docker: `version`، `status`، `doctor`، منوی اصلی، Services → Containers، Web panel → Health check.
هیچ کنش تغییردهنده‌ای اجرا نشد.
