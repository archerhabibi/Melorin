# Backup/Restore Review — Progress

- Workdir (server): /root/melorin-py   (path also in ~/.melorin-review/WORKDIR)
- Branch: review/backup-restore-complete-2026-12-14   Last pushed commit before this session: 832239af
- Python venv for tests: ~/.melorin-review/venv   Test logs: ~/.melorin-review/logs/

## وضعیت فازها
| فاز | وضعیت |
|---|---|
| ۱ نقشه‌برداری | تمام (stack: compose + PostgreSQL 16 + age + Ed25519؛ موتور `melorin.backup`، CLI در `melorin.sh`، API/worker/پنل ادمین؛ طراحی در `docs/designs/backup-restore-v1.md`) |
| ۲ بازبینی ایستا | **در حال انجام — هنوز شروع عمیق نشده** (چک‌لیست بخش «گام بعدی») |
| ۳ اعتبارسنجی Docker | در حال انجام: تست‌های PG/Redis واقعی انجام شد؛ **e2e روی compose واقعی هنوز اجرا نشده** |
| ۴ اصلاح | در حال انجام (۱ مورد رفع شد) |

## یافته‌ها
| id | شدت | فایل:خط | شرح | وضعیت |
|---|---|---|---|---|
| F-001 | P3 | apps/api/tests/postgres/test_backup_hardening_postgres.py:33 | `test_import_with_identity_on_stdin` یک تست async بود که `cli.main()` (با `asyncio.run` داخلی) را روی loop در حال اجرا صدا می‌زد ← `RuntimeError`. باگ تست بود نه محصول. | رفع شد (`asyncio.to_thread`) |

## نتایج آزمایش‌ها
| آزمایش | دستور (خلاصه) | نتیجه |
|---|---|---|
| واحد/قرارداد/HTTP/service مرتبط با backup | `pytest -n 2 -m "not integration" -k "backup or restore or signing or manifest or bundle" tests/unit tests/contracts tests/http tests/service` | قبول: 332 passed |
| موتور backup/restore روی PostgreSQL 16 واقعی (کانتینر postgres:16) | `pytest -m integration -k "backup or restore" tests` | قبل از رفع F-001: 48 passed, 1 failed, 1 skipped؛ بعد از رفع: همه سبز |
| flush شدن Redis هنگام restore (کانتینر redis:7) | `TEST_REDIS_URL=redis://127.0.0.1:6399/0 pytest ... -k redis_is_flushed` | قبول (قبلاً skip بود: Redis نبود) |
| round-trip و شکست‌های عمدی روی compose واقعی | `make e2e-restore` / `E2E_FULL=1` | **اجرا نشده** |

## تغییرات سرور
- clone یک‌باره‌ی ریپو در /root/melorin-py (هیچ کپی قبلی روی سرور نبود).
- نصب شد: docker.io 29.1.3، docker-compose-v2 2.40.3 (Docker از قبل نصب نبود)، age 1.1.1، rsync، postgresql-client-16، python3-venv/pip، build-essential، libpq-dev.
- ساخته شد: venv در ~/.melorin-review/venv؛ کانتینرهای یکبارمصرف `melorin-review-pg` (127.0.0.1:55432) و `melorin-review-redis` (127.0.0.1:6399) ← در پایان کار حذف شوند.

## گام بعدی
1. e2e واقعی: `make e2e-restore` سپس `E2E_FULL=1` (حدود ۱۰–۱۵ دقیقه، ~۴GB RAM؛ سرور ۳.۷GB دارد ← در صورت OOM swap موقت بساز و در «تغییرات سرور» ثبت کن). با nohup و لاگ در ~/.melorin-review/logs اجرا شود، نه در یک فراخوانی همگام (اتصال MCP قطع می‌شود).
2. بازبینی ایستا با اولویت: `melorin/backup/restore.py` (tar/zip-slip و symlink، rename-swap، rollback، حالت pending)، `create.py` (snapshot، فایل موقت+rename، 0600)، `bundle.py`/`signing.py`، `lock.py`، `modules/admin/backups.py` (authz، دانلود، حذف).
3. شکست‌های عمدی که هنوز آزمایش دستی نشده‌اند: `docker kill` وسط backup، پر شدن دیسک، دو restore هم‌زمان، آرشیو مخرب (path traversal، symlink).
4. مستندات (۱۸/۱۹) و راهنمای پنل ادمین با رفتار واقعی تطبیق داده شوند.
