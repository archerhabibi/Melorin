# Backup/Restore Review — Progress

- Workdir (server): /root/melorin-py   (path also in ~/.melorin-review/WORKDIR)
- Branch: review/backup-restore-complete-2026-12-14   Everything up to 964836c0 is pushed (17 Dec 2026). Commits made after that stay local until pushed: pushing needs a GitHub token, passed for that one command only as `GITHUB_TOKEN` with `GIT_ASKPASS=~/.melorin-review/askpass.sh` (never in the remote URL, a file or a commit)
- Python venv for tests: ~/.melorin-review/venv   Test logs: ~/.melorin-review/logs/   PG/Redis test runner: ~/.melorin-review/run_pg_tests.sh (add `TEST_REDIS_URL=redis://127.0.0.1:6399/0`)
- Long commands (> ~60 s) must run detached (`setsid nohup … &`) and be polled: the MCP connection drops on long synchronous calls and kills the command.

## وضعیت فازها
| فاز | وضعیت |
|---|---|
| ۱ نقشه‌برداری | تمام (stack: compose + PostgreSQL 16 + age + Ed25519؛ موتور `melorin.backup`، CLI در `melorin.sh`، API/worker/پنل ادمین؛ طراحی در `docs/designs/backup-restore-v1.md`) |
| ۲ بازبینی ایستا | تمام برای موتور و CLI: `bundle.py`، `lock.py`، `restore.py`، `create.py`، `signing.py`، `pg.py`، `catalog.py`، `config.py`، `cli.py`، `scripts/lib/backup_cli.sh` (ارکستراسیون `melorin restore`)، `modules/admin/backups.py`، منطق پنل (`backups.ts`) و تطبیق مستندات (نام متغیرهای محیطی و پرچم‌ها با کد یکی است). `adopt.py` و `manifest.py` هم کامل خوانده شدند (F-008، F-009، F-010)؛ مانده: `BackupsView.tsx` فقط برای الگوهای خطرناک جست‌وجو شد (تست‌های وب روی سرور اجرا نمی‌شوند: Node نصب نیست) |
| ۳ اعتبارسنجی Docker | تمام: PG/Redis واقعی ✔، e2e پایه ✔، e2e کامل ✔، و شکست‌های عمدی زنده ✔ (kill -9، دیسک پر، دو restore هم‌زمان؛ جزئیات پایین) |
| ۴ اصلاح | F-001، F-002، F-004 تا F-010 رفع شد؛ فقط F-003 (P3) باز است و تصمیمش با صاحب پروژه |

## یافته‌ها
| id | شدت | فایل:خط | شرح | وضعیت |
|---|---|---|---|---|
| F-001 | P3 | apps/api/tests/postgres/test_backup_hardening_postgres.py:33 | `test_import_with_identity_on_stdin` یک تست async بود که `cli.main()` (با `asyncio.run` داخلی) را روی loop در حال اجرا صدا می‌زد ← `RuntimeError`. باگ تست بود نه محصول. | رفع شد (`asyncio.to_thread`) |
| F-002 | P2 | apps/api/tests/unit/test_backup_manifest_bundle.py:100 | `read_bundle`/`_consume` هیچ‌وقت با عضو tar غیر معمولی (symlink، hardlink، دایرکتوری، FIFO، device)، نام با `..`/مطلق/`//`/`\`، عضو بیرون از چیدمان بندل، dump دوم یا mode خطرناک (setuid) تست نشده بود. کد درست بود، ولی نبود تست یعنی یک refactor می‌توانست zip-slip را بی‌صدا باز کند. | رفع شد: `tests/unit/test_backup_hostile_members.py` (20 تست؛ mutation: حذف `isreg` ← 7 شکست، حذف `chmod` ← 1 شکست؛ commit 0677cb1d) |
| F-003 | P3 | apps/api/melorin/modules/admin/backups.py:178 | `POST /admin/backups/run`: بررسی «در صف/در حال اجرا» و درج ردیف جدید یک مرحله نیستند و `backup_runs` ایندکس یکتای جزئی ندارد ← دو کلیک هم‌زمان دو پشتیبان دستی در صف می‌گذارد (اجرا پشت‌سرهم زیر قفل create؛ ضرر: یک backup اضافه). رفع درست = ایندکس یکتای جزئی روی `(target) where status in ('queued','running')` + migration + 409 روی IntegrityError؛ ولی worker هم ردیف می‌سازد و باید همزمان بازبینی شود، پس بدون تصمیم صاحب پروژه دست نخورد. | باز |
| F-004 | P3 | apps/api/melorin/backup/restore.py (`drill`) | `drill()` پایگاه موقت `melorin_restore_drill_<hex>` می‌ساخت و فقط در `finally` پاک می‌کرد؛ با `kill -9`/قطع برق وسط drill پایگاه (کپی کامل داده) برای همیشه می‌ماند. | رفع شد: نام با مهر شروع (`melorin_restore_drill_<stamp>_<hex>`) و جاروی پایگاه‌های drill قدیمی‌تر از ۲۴ ساعت در ابتدای هر drill؛ پایگاه drill در حال اجرا و پایگاه دستی با نام مشابه دست نمی‌خورد (تست PG؛ commit ecf5ddf7) |
| F-005 | P2 | apps/api/melorin/backup/config.py | `BackupConfig.from_env` مقدار `MELORIN_BACKUP_KEEP_MIN`/`MELORIN_BACKUP_RETENTION_DAYS` را بدون حداقل می‌پذیرفت (پنل ۱..۳۶۵ و ۱..۳۶۵۰ را اعمال می‌کند، موتور نه). با `0` (که اپراتور ممکن است «بدون محدودیت» بخواند) `prune` همهٔ پشتیبان‌ها را حذف می‌کرد. **روی سرور بازتولید شد**: سه backup قدیمی، `RETENTION_DAYS=0 KEEP_MIN=0` ← `prune` هر سه را پاک کرد. | رفع شد: `BackupConfig.__post_init__` مقدار زیر ۱ را با `bad_config` و نام متغیر رد می‌کند (هم `from_env` هم ساخت دستی؛ 14 تست؛ commit 011ccabc) |
| F-006 | P3 | apps/api/melorin/backup/create.py (`_write_bundle`, `_dump`) | وقتی دیسک درست بعد از بررسی فضای آزاد پر می‌شد (روی سرور دیده شد)، backup تمیز شکست می‌خورد ولی با کد `encrypt_failed`/`dump_failed` که اپراتور را سراغ کلید و recipient می‌فرستد نه دیسک. | رفع شد: «no space left on device» در خروجی age/pg_dump ← `disk_full` (5 تست؛ commit 6fcd880c) |
| F-007 | P3 | apps/api/melorin/backup/catalog.py (`resolve`) | docstring می‌گفت «یا مسیر بندل» ولی فقط نام فایل (آخرین جزء مسیر) داخل پوشهٔ backup جست‌وجو می‌شود؛ بندلِ بیرون از پوشه باید با `import` اضافه شود (رفتار درست است). | docstring اصلاح شد (6fcd880c) |
| F-008 | P3 | apps/api/melorin/backup/manifest.py (`from_json`) | اعداد manifest با `int()` پذیرفته می‌شدند: `Infinity`/`1e999` (که `json.loads` می‌پذیرد) `OverflowError` می‌داد و از مسیر `BackupError` بیرون می‌زد؛ همچنین منفی، `true`، `1.9` و `"keys_included": "false"` بی‌صدا قبول می‌شدند. **روی سرور بازتولید شد.** (امضا پیش از parse بررسی می‌شود، پس فقط امضاکننده می‌تواند چنین manifestی بسازد؛ شدت پایین.) | رفع شد: `_count`/`_flag` سخت‌گیر (عدد صحیح غیرمنفی، boolean واقعی)؛ 52 تست جدید در `test_backup_manifest_numbers.py`؛ commit 9075fa9e |
| F-009 | P3 | apps/api/melorin/backup/adopt.py:50-52 | `adopt_bundle` بندل را با `read_bundle` تأیید و sha256 را حساب می‌کند، ولی بعد با `shutil.copyfile` کپی می‌کند و کپی را دوباره با آن sha نمی‌سنجد (فایل مبدأ بین تأیید و کپی عوض شود یا کپی روی دیسک خراب شود، sidecar sha غلطی دارد). همچنین فایل با umask پیش‌فرض ساخته و بعد `chmod 0600` می‌شود (بندل age-رمزنگاری‌شده است، پس نشت راز نیست). رفع پیشنهادی: بعد از کپی `sha256_file(part)` با `sha` مقایسه شود (`bundle_damaged`) و فایل با `os.open(..., 0o600)` ساخته شود. | رفع شد: `_copy_verified` (فایل با `O_EXCL` و mode 0600 از اولین بایت، `fsync`، سپس `sha256_file(part)` با sha تأییدشده مقایسه می‌شود؛ ناهمخوانی ← `bundle_damaged` و هیچ فایلی نمی‌ماند؛ `tests/unit/test_backup_adopt_copy.py`؛ commit 964836c0) |
| F-010 | P3 | apps/api/melorin/backup/adopt.py:41 | نام فایل از `created_at` با پسوند `Z` ساخته می‌شود ولی `created_at` به UTC تبدیل نمی‌شود؛ `_aware_iso` هر offsetی را می‌پذیرد. فقط نام ظاهری اشتباه می‌شود (بندل‌های خود Melorin همیشه UTC‌اند). رفع: `.astimezone(dt.timezone.utc)` پیش از قالب‌بندی. | رفع شد: نام از زمان UTC ساخته می‌شود (sidecar همان `created_at` خود manifest را نگه می‌دارد؛ تست با `+03:30` ← `…T070000Z`؛ commit 964836c0) |

### بررسی‌شده و مشکلی نیست (برای اینکه دوباره کاوش نشود)
- `create.py:279` شرط فضای آزاد: بعد از کپی uploads اجرا می‌شود، پس باقی‌ماندهٔ دیسک را برابر dump + بندل می‌سنجد؛ کران درست است. (روی سرور: پوشهٔ ۱۰۰MB با ۳۰MB آپلود و ۱۹MB دیتابیس ← رد تمیز با `disk_full`.)
- `pg_dump` بدون `--no-acl`: در schema و migrationها هیچ `GRANT`/`CREATE ROLE`/`ALTER DATABASE … SET` نیست ← restore روی سرور جدید به نقش خاصی وابسته نیست.
- `parse_database_url` پارامترهای query (مثل `sslmode`) را دور می‌ریزد، ولی خود برنامه هم هیچ گزینهٔ SSL برای PostgreSQL ندارد (`core/db.py`، `alembic/env.py`) ← ناسازگاری وجود ندارد؛ اگر روزی SSL اضافه شد باید همین‌جا هم بیاید.
- `pg_environment`: رمز فقط در PGPASSFILE با mode 0600 (mkstemp) و پاک‌شدن در finally؛ هرگز در argv.
- مسیر rollback در `apply_restore`/`rollback()` در همهٔ نقطه‌های مرگ (قبل از rename اول، بین دو rename، بین جابه‌جایی DB و uploads) با state-file منطقی است و نام‌ها را `_checked_state` اعتبارسنجی می‌کند.
- `scripts/lib/backup_cli.sh` (`_do_restore`): نگاشت exit code (0 / 2 قبل از تغییر / 4 برگشت خودکار / 5 برگشت ناموفق / هر چیز دیگر ← `bk_after_crash` که state را از موتور می‌پرسد)، قفل میزبان `flock`، `trap '' HUP`، فهرست سفید تغییرات `.env` (فقط `MELORIN_JWT_SECRET` و `MELORIN_ENCRYPTION_KEY_PREVIOUS` با الگوی کاراکتر) پیش از دست‌زدن به `.env`، `env_set` بدون sed، jobها پس از تأیید سلامت داده بالا می‌آیند.
- دسترسی: `admin/backups` در `PATH_RULES` به ناحیهٔ `system` (فقط owner) نگاشت است و fallback هم `system` است (fail-closed)؛ مسیر دانلود با تیکت امضاشدهٔ ۶۰ ثانیه‌ای، یک‌بارمصرف (Redis)، و بازبینی دوبارهٔ نقش ادمین؛ حذف/دانلود/unpin/کاهش retention رمز عبور می‌خواهند و با rate-limit.
- پنل: کران‌های `backups.ts` (۱..۳۶۵۰، ۱..۳۶۵، حداکثر ۴ ساعت) و `KIND_LABEL` با `domain/backup_policy.py` و `manifest.KINDS` یکی‌اند؛ restore فقط CLI است؛ دانلود با لینک یک‌بارمصرف.
- شرط مسابقهٔ بسیار کوچک و پذیرفته‌شده: `sweep_leftovers` می‌تواند `.part`ِ موقتِ یک `pin` هم‌زمان را پاک کند (فقط همان pin شکست می‌خورد و دوباره زده می‌شود).

## نتایج آزمایش‌ها
| آزمایش | دستور (خلاصه) | نتیجه |
|---|---|---|
| تمام تست‌های غیر integration | `pytest -n 2 -m "not integration" tests` | قبول: 3724 passed, 56 skipped (۶ دقیقه و ۳۲ ثانیه) |
| واحد/قرارداد/HTTP/service مرتبط با backup | `pytest -n 2 -m "not integration" -k "backup or restore or signing or manifest or bundle or config or retention" tests/unit tests/contracts tests/http tests/service` | قبول: 451 passed |
| موتور backup/restore روی PostgreSQL 16 واقعی (+ Redis 7) | `TEST_REDIS_URL=… bash ~/.melorin-review/run_pg_tests.sh` | قبول: 52 passed (50 قبلی + تست SIGKILL + تست جاروی drill) |
| اعضای خصمانهٔ tar از خواننده‌ی واقعی بندل (F-002) | `pytest tests/unit/test_backup_hostile_members.py` | قبول: 20 passed؛ هر دو mutation شکست خوردند |
| کف retention (F-005) | `pytest tests/unit/test_backup_retention_floor.py` | قبول: 14 passed (10 تا قبل از رفع قرمز بودند) |
| age/pg_dump روی دیسک پر (F-006) | `pytest tests/unit/test_backup_tool_disk_full.py` | قبول: 5 passed (3 تا قبل از رفع قرمز بودند) |
| SIGKILL روی فرآیند واقعی `create` با dump متن‌ساده روی دیسک | `tests/postgres/test_backup_killed_postgres.py` (shim برای age، kill گروه فرآیند) | قبول؛ mutation (جاروب `.work-*` غیرفعال) شکست می‌خورد (dump خام روی دیسک می‌ماند) |
| e2e پایه روی compose واقعی | `make e2e-restore` (log: e2e_basic.log) | قبول: backup ← خراب‌کردن داده ← `melorin restore latest --yes` ← داده برگشت؛ نقطهٔ undo ساخته شد |
| e2e کامل روی compose واقعی | `E2E_FULL=1` (~۱۴ دقیقه؛ log: e2e_full.log) | قبول (`E2E FULL OK`): `--keep-previous` + `--commit`، `--keep-previous` + `--rollback`، بندل خراب رد شد، بندل امضاشده با کلید ناشناس رد شد، restore روی «سرور جدید» |
| زنده: پوشهٔ backup کوچک (tmpfs ۱۰۰MB؛ ۳۰MB آپلود، ۱۹MB دیتابیس) | `python -m melorin.backup create` | قبول: exit 2 با `disk_full`، پوشه بعدش خالی (کپی آپلودها جارو شد)، دیتابیس زنده دست‌نخورده |
| زنده: دیگری دیسک را درست بعد از بررسی فضا پر می‌کند (tmpfs ۱۹۰MB، shim برای age) | همان | قبول: exit 2، همهٔ فایل‌های موقت خودش پاک شد (فقط فایل مزاحم ماند)، با برداشتن مزاحم اجرای بعدی موفق شد. (کد خطا آن زمان `encrypt_failed` بود ← F-006) |
| زنده: دو `restore apply` هم‌زمان (tmpfs ۶۰۰MB، دیتابیس ۴۰هزار از ۱۰۰هزار ردیف خراب‌شده) | دومی ۲ ثانیه بعد از اولی | قبول: دومی در ۰٫۴ ثانیه با `busy` و exit 2 رد شد؛ اولی `swapped` شد و ۴۰٬۰۰۰ ← ۱۰۰٬۰۰۰ ردیف؛ نسخهٔ قبلی (`…_pre_restore_…`) تا `commit` ماند و با commit پاک شد. (در tmpfs ۱۹۰MB خود restore هم با «فضای کافی نیست: ۱۷۶MiB لازم، ۱۵۹MiB موجود» تمیز رد شد.) |
| اعداد manifest (F-008) | `pytest tests/unit/test_backup_manifest_numbers.py tests/unit/test_backup_manifest_bundle.py` | قبول: 79 passed (قبل از رفع `Infinity` قرمز بود: OverflowError) |
| بازگشت‌پذیری بعد از F-008 | واحد/قرارداد/HTTP/service مرتبط + PG/Redis واقعی | قبول: 503 passed و 52 passed (126 ثانیه) |
| adopt: کپی خصوصی، sha کپی، نام UTC (F-009/F-010) | `pytest tests/unit/test_backup_adopt_copy.py` | قبول: 4 passed (2 تا قبل از رفع قرمز بودند: «DID NOT RAISE BackupError»؛ نام +03:30) |
| بازگشت‌پذیری بعد از F-009/F-010 | واحد/قرارداد/HTTP/service مرتبط (`-k adopt` هم) + PG/Redis واقعی | قبول: 509 passed (49 ثانیه) و 52 passed (127 ثانیه) |

## تغییرات سرور
- clone یک‌باره‌ی ریپو در /root/melorin-py (هیچ کپی قبلی روی سرور نبود).
- نصب شد: docker.io 29.1.3، docker-compose-v2 2.40.3 (Docker از قبل نصب نبود)، age 1.1.1، rsync، postgresql-client-16، python3-venv/pip، build-essential، libpq-dev.
- ساخته شد: venv در ~/.melorin-review/venv؛ swap موقت ۴GB در `/swapfile-melorin-review` (برای e2e کامل که ~۴GB RAM می‌خواهد؛ سرور ۳.۷GB دارد) ← در پایان کار `swapoff` و حذف شود؛ اسکریپت‌های `~/.melorin-review/run_e2e.sh`، `run_pg_tests.sh` و `askpass.sh` (فقط `$GITHUB_TOKEN` را echo می‌کند، توکنی در آن نیست)؛ کانتینرهای یکبارمصرف `melorin-review-pg` (127.0.0.1:55432) و `melorin-review-redis` (127.0.0.1:6399) ← در پایان کار حذف شوند.
- آزمایش‌های زنده‌ی ۱۷ دسامبر tmpfs و پایگاه `bk_diskfull` را ساختند و در پایان پاک کردند (چیزی باقی نمانده).
- کانتینرها/volumeهای `melorin-e2e-*` را خود اسکریپت e2e پاک می‌کند (بعد از اجرا: صفر).

## گام بعدی
1. PR به main باز است یا باید باز شود؛ merge با صاحب پروژه (پیشنهاد، نه اجرا). توکنِ پیست‌شده در چت باید revoke شود.
2. تصمیم دربارهٔ F-003 (ایندکس یکتای جزئی + 409، یا advisory lock؛ هر دو باید با کار worker هم‌خوان شوند).
3. اگر وقت شد: اجرای تست‌های وب (`apps/admin-web`) روی ماشینی که Node دارد (`BackupsView.tsx` فقط با جست‌وجو بازبینی شد).
4. پاک‌سازی سرور در پایان: کانتینرهای `melorin-review-*`، swap (`/swapfile-melorin-review`) و (فقط با اجازهٔ صریح) شاخه‌های اضافهٔ backup/restore که در گزارش ۱۲-۰۳ خواسته شده پاک شوند.
