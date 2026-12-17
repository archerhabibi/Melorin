# Backup/Restore Review — Progress

- Workdir (server): /root/melorin-py   (path also in ~/.melorin-review/WORKDIR)
- Branch: review/backup-restore-complete-2026-12-14   Last pushed commit: d0ce15e9 (the commits after it are local until `GITHUB_TOKEN` is set in the server environment; then `git push` them)
- Python venv for tests: ~/.melorin-review/venv   Test logs: ~/.melorin-review/logs/

## وضعیت فازها
| فاز | وضعیت |
|---|---|
| ۱ نقشه‌برداری | تمام (stack: compose + PostgreSQL 16 + age + Ed25519؛ موتور `melorin.backup`، CLI در `melorin.sh`، API/worker/پنل ادمین؛ طراحی در `docs/designs/backup-restore-v1.md`) |
| ۲ بازبینی ایستا | در حال انجام: **خوانده و بازبینی شد** `bundle.py`، `lock.py`، `restore.py`، `create.py`، `modules/admin/backups.py` (+ نگاشت دسترسی). مانده: `signing.py`، `catalog.py`، `pg.py`، `cli.py`/`melorin.sh`، `adopt.py`، صفحهٔ پنل ادمین، مستندات |
| ۳ اعتبارسنجی Docker | در حال انجام: PG/Redis واقعی ✔، e2e پایه ✔، **e2e کامل ✔**؛ مانده: شکست‌های عمدی زنده روی compose (kill وسط backup، دیسک پر، دو restore هم‌زمان) |
| ۴ اصلاح | در حال انجام (F-001 و F-002 رفع شد؛ F-003/F-004 باز و P3) |

## یافته‌ها
| id | شدت | فایل:خط | شرح | وضعیت |
|---|---|---|---|---|
| F-001 | P3 | apps/api/tests/postgres/test_backup_hardening_postgres.py:33 | `test_import_with_identity_on_stdin` یک تست async بود که `cli.main()` (با `asyncio.run` داخلی) را روی loop در حال اجرا صدا می‌زد ← `RuntimeError`. باگ تست بود نه محصول. | رفع شد (`asyncio.to_thread`) |
| F-002 | P2 | apps/api/tests/unit/test_backup_manifest_bundle.py:100 | `read_bundle`/`_consume` هیچ‌وقت با عضو tar غیر معمولی (symlink، hardlink، دایرکتوری، FIFO، device)، نام با `..`/مطلق/`//`/`\`، عضو بیرون از چیدمان بندل، dump دوم یا mode خطرناک (setuid) تست نشده بود؛ فقط `safe_relative` روی رشته تست می‌شد و ساختن tar فقط عضو معمولی داشت. کد درست بود (`isreg()`، `safe_relative`، `chmod 0600`)، ولی نبود تست یعنی یک refactor می‌توانست zip-slip را بی‌صدا باز کند. | رفع شد: `tests/unit/test_backup_hostile_members.py` (20 تست؛ mutation: حذف `isreg` ← 7 شکست، حذف `chmod` ← 1 شکست؛ commit 0677cb1d) |
| F-003 | P3 | apps/api/melorin/modules/admin/backups.py:178 | `POST /admin/backups/run`: بررسی «در صف/در حال اجرا» و درج ردیف جدید یک مرحله نیستند و `backup_runs` ایندکس یکتای جزئی ندارد ← دو کلیک هم‌زمان دو پشتیبان دستی در صف می‌گذارد (اجرا پشت‌سرهم زیر قفل create؛ ضرر: یک backup اضافه). | باز (نیاز به migration یا advisory lock؛ تصمیم با صاحب پروژه) |
| F-004 | P3 | apps/api/melorin/backup/restore.py:704 | `drill()` پایگاه موقت `melorin_restore_drill_<hex>` می‌سازد و فقط در `finally` پاک می‌کند؛ با `kill -9`/قطع برق وسط drill، هم پایگاه می‌ماند (هیچ جاروی برایش نیست؛ `.work-drill-*` پس از یک روز جارو می‌شود) ← رشد دیسک اگر drill زمان‌بندی‌شده باشد. (کد جاروب در ریپو پیدا نشد؛ هنوز روی سیستم زنده تایید نشده.) | باز |

### بررسی‌شده و مشکلی نیست (برای اینکه دوباره کاوش نشود)
- `create.py:279` شرط فضای آزاد: بعد از کپی uploads اجرا می‌شود، پس باقی‌ماندهٔ دیسک را برابر dump + بندل می‌سنجد؛ کران درست است.
- `pg_dump` بدون `--no-acl`: در schema و migrationها هیچ `GRANT`/`CREATE ROLE`/`ALTER DATABASE … SET` نیست ← restore روی سرور جدید به نقش خاصی وابسته نیست.
- مسیر rollback در `apply_restore`/`rollback()` در همهٔ نقطه‌های مرگ (قبل از rename اول، بین دو rename، بین جابه‌جایی DB و uploads) با state-file منطقی است و نام‌ها را `_checked_state` اعتبارسنجی می‌کند.
- دسترسی: `admin/backups` در `PATH_RULES` به ناحیهٔ `system` (فقط owner) نگاشت است و fallback هم `system` است (fail-closed)؛ مسیر دانلود با تیکت امضاشدهٔ ۶۰ ثانیه‌ای، یک‌بارمصرف (Redis)، و بازبینی دوبارهٔ نقش ادمین؛ حذف/دانلود/unpin/کاهش retention رمز عبور می‌خواهند و با rate-limit.

## نتایج آزمایش‌ها
| آزمایش | دستور (خلاصه) | نتیجه |
|---|---|---|
| واحد/قرارداد/HTTP/service مرتبط با backup | `pytest -n 2 -m "not integration" -k "backup or restore or signing or manifest or bundle" tests/unit tests/contracts tests/http tests/service` | قبول: 352 passed (332 + 20 تست جدید F-002) |
| موتور backup/restore روی PostgreSQL 16 واقعی (کانتینر postgres:16) | `pytest -m integration -k "backup or restore" tests` | قبل از رفع F-001: 48 passed, 1 failed, 1 skipped؛ بعد از رفع: همه سبز |
| flush شدن Redis هنگام restore (کانتینر redis:7) | `TEST_REDIS_URL=redis://127.0.0.1:6399/0 pytest ... -k redis_is_flushed` | قبول |
| اعضای خصمانهٔ tar از خواننده‌ی واقعی بندل (F-002) | `pytest tests/unit/test_backup_hostile_members.py` | قبول: 20 passed؛ هر دو mutation شکست خوردند (تست‌ها واقعاً حفاظت می‌کنند) |
| e2e پایه روی compose واقعی | `make e2e-restore` (log: e2e_basic.log) | قبول: backup ← خراب‌کردن داده ← `melorin restore latest --yes` ← داده برگشت؛ نقطهٔ undo ساخته شد |
| e2e کامل روی compose واقعی | `E2E_FULL=1` (~۱۴ دقیقه؛ log: e2e_full.log) | قبول (`E2E FULL OK`): `--keep-previous` + `--commit`، `--keep-previous` + `--rollback` (سیستم خراب‌شده دقیقاً برگشت)، بندل خراب رد شد و چیزی تغییر نکرد، بندل امضاشده با کلید ناشناس رد شد، restore روی «سرور جدید» (کلیدهای age/امضا/رمزنگاری دیگر، پوشهٔ backup خالی) |
| شکست‌های عمدی زنده روی compose (kill وسط backup، دیسک پر، دو restore هم‌زمان) | — | **اجرا نشده** (در سطح تست PG/unit پوشش دارند: `test_a_backup_that_fails_while_the_bundle_is_written…`، `test_a_second_restore_operation_is_refused_while_one_runs`، `test_backup_disk_full.py`) |

## تغییرات سرور
- clone یک‌باره‌ی ریپو در /root/melorin-py (هیچ کپی قبلی روی سرور نبود).
- نصب شد: docker.io 29.1.3، docker-compose-v2 2.40.3 (Docker از قبل نصب نبود)، age 1.1.1، rsync، postgresql-client-16، python3-venv/pip، build-essential، libpq-dev.
- ساخته شد: venv در ~/.melorin-review/venv؛ swap موقت ۴GB در `/swapfile-melorin-review` (برای e2e کامل که ~۴GB RAM می‌خواهد؛ سرور ۳.۷GB دارد) ← در پایان کار `swapoff` و حذف شود؛ اسکریپت `~/.melorin-review/run_e2e.sh` (اجرای e2e با nohup)؛ کانتینرهای یکبارمصرف `melorin-review-pg` (127.0.0.1:55432) و `melorin-review-redis` (127.0.0.1:6399) ← در پایان کار حذف شوند.
- کانتینرها/volumeهای `melorin-e2e-*` را خود اسکریپت e2e پاک کرد (بعد از اجرای ۱۷ دسامبر: صفر باقی مانده).

## گام بعدی
1. push: وقتی `GITHUB_TOKEN` (توکن تازه، نه توکنی که در چت پیست شده) در محیط MCP/سرور هست: `GIT_ASKPASS` طبق قانون ۳ اسکیل، `git push` روی همین برنچ، و بررسی `git status -sb`.
2. بازبینی ایستای باقی‌مانده: `signing.py` (بارگذاری/چرخش کلید، مجوز فایل)، `catalog.py` (`sweep_leftovers`، retention با pinned/safety، `delete_backup`، `write_json_atomic`)، `pg.py` (`pg_environment`: رمز نباید در argv/لاگ بیاید)، `cli.py` + `melorin.sh` (ترتیب stop/start سرویس‌ها، پروتکل exit، `--yes`، ENV KEY=VALUE به `.env`)، `adopt.py`، worker `backup_run`، صفحهٔ پنل ادمین (apps/admin-web) در برابر API.
3. شکست‌های عمدی زنده (روی یک compose جدا با `-p melorin-review`، نه با پروژهٔ e2e): `docker kill` وسط `backup now` ← بعد از آن `.work-*`/`*.part` نباید در catalog دیده شوند و backup بعدی باید جارو کند؛ پوشهٔ backup روی tmpfs کوچک (دیسک پر)؛ دو `melorin restore` هم‌زمان (دومی باید `busy` بدهد).
4. تصمیم دربارهٔ F-003 (ایندکس یکتای جزئی یا advisory lock) و F-004 (جاروب `melorin_restore_drill_*` قدیمی‌تر از یک روز در ابتدای drill/restore).
5. مستندات (۱۸/۱۹) و راهنمای پنل ادمین با رفتار واقعی تطبیق داده شوند؛ سپس PR به main (پیشنهاد، نه merge) و پاک‌سازی سرور (کانتینرهای `melorin-review-*`، swap).
