# امنیت و مجوزها / Security & Authorization

> **وضعیت / Status:** مرجع جاری / Current canonical
> **آخرین بازبینی / Last review:** 2026-11-16
> **فهرست / Index:** [00](00-DOCUMENTATION-INDEX.md)

## بخش فارسی

**هدف:** مدل تهدید، احراز هویت، مجوزها، secrets و audit.

**احراز هویت:** ایمیل/رمز، Google OAuth و تلگرام (تأیید در ربات یا ورود مستقیم) با نشست‌های کوتاه‌عمر؛ ادمین با TOTP. اتصال هویت فقط با اثبات مالکیت و رضایت (سند 08).

**مجوزها:** نقش‌های ادمین با ماتریس r/rw و سطح `system` برای عملیات حساس (مثل دکمه‌های تلگرام)؛ دعوت‌نامه‌ها و حفاظت‌های تیم در سند 09. دسترسی هر فروشگاه از StoreContext می‌آید.

**Secrets و حریم خصوصی:** مقادیر حساس رمزنگاری‌شده و فقط‌نوشتنی، در audit نمی‌آیند؛ `scripts/check_secrets.sh` در CI. سخت‌سازی میزبان: `scripts/harden_host.sh` و چرخش توکن‌ها قبل از هر مرحلهٔ پاک‌سازی (مواد ادغام‌شده).

**Audit:** رویدادهای امنیتی و مالی ثبت می‌شوند؛ audit اتصال حساب‌ها فقط‌افزودنی است. اثبات مالکیت برای تغییرهای حساس بر اساس قوی‌ترین عامل واقعیِ حساب است (رمز، کد ایمیل، توکن تازهٔ Google یا کد ربات تلگرام؛ سند 08) و دیگر فقط به نشست تکیه نمی‌کند. اعلان‌ها هرگز به هویت تلگرام لغوشده ارسال نمی‌شوند.

## English section

**Purpose:** threat model, authentication, authorization, secrets and audit.

**Authentication:** e-mail/password, Google OAuth and Telegram (confirmation in the bot or direct login) with short-lived sessions; admins use TOTP. Identity linking needs proof of ownership and consent (doc 08).

**Authorization:** admin roles with an r/rw matrix and a `system` level for sensitive operations (for example the Telegram buttons); invitations and team safeguards are in doc 09. Store access comes from StoreContext.

**Secrets and privacy:** sensitive values are encrypted and write-only and never reach the audit log; `scripts/check_secrets.sh` runs in CI. Host hardening: `scripts/harden_host.sh` and token rotation before each cleanup phase (merged material).

**Audit:** security and financial events are recorded; the account-link audit is append-only. Ownership proof for sensitive changes uses the strongest factor the account really owns (password, e-mail code, a fresh Google token or a Telegram bot code; doc 08) instead of the session alone. Notifications are never sent to a revoked Telegram identity.

## مواد ادغام‌شده / Merged source material

> متن اصلی اسناد قبلی بدون حذف محتوا در این بخش حفظ شده است (هر متن به زبان اصلی خود). / Original text of the previous documents, preserved without dropping content (each in its original language).

### منبع / Source: `12-SECURITY-AUTHORIZATION.md`

#### امنیت، هویت و مجوزها
##### اصول
Deny-by-default، least privilege، Core-enforced authorization و جداسازی StoreContext. پنهان‌کردن UI جایگزین Authorization نیست.
##### Authentication
Telegram identity باید معتبرسنجی شود. Website از Google و/یا Email استفاده می‌کند؛ روش دقیق Email باز است. Token/session دارای expiry، refresh/rotation، logout/revoke و محافظت replay باشد. Account linking: پس از تأیید ایمیل، تطبیق ایمیل تأییدشده می‌تواند هویت‌ها را به User مرکزی متصل کند. هر تعارض، چند حساب محتمل یا وضعیت مبهم باید اتصال خودکار را متوقف کرده، رخداد قابل Audit ایجاد و برای بازبینی دستی گزارش شود.
ورود Website با تأیید در ربات تلگرام (Device Authorization با اتصال به مرورگر، تطبیق عدد و نمایش دستگاه/IP) در `docs/08-IDENTITY-ACCOUNT-PERSON.md` توصیف شده است؛ ادمین‌ها از این مسیر وارد نمی‌شوند.
##### Authorization
- Admin: تمام Storeها.
- Reseller: فقط Store، مشتریان، گزارش و عملیات مجاز خودش.
- Customer: داده‌های خودش.
- API credential: scopes محدود و قابلیت disable/revoke.
تست IDOR و cross-store access اجباری.
##### Secrets
Bot token، Panel credential و gateway secrets با encryption-at-rest؛ کلید رمزنگاری جدا از DB. TLS، rotation و masking در log الزامی. Backup رمزنگاری‌شده.
##### Admin
2FA قابل فعال‌سازی و IP restriction اختیاری. Rate limit، anti-brute-force، expiry و ثبت تلاش ناموفق.
##### Audit/Security Events
Append-only audit برای تغییرات مالی، هویت، قیمت، تنظیمات، API credential، refund، provisioning و emergency control. رویدادهای brute force، API abuse، token abuse، linking غیرعادی و تلاش cross-store باید alert شوند. Hash-chain یا export خارج سرور می‌تواند برای tamper evidence قوی‌تر افزوده شود.
##### Coupon و Webhook Security
Coupon scope و quota در Core enforce شوند؛ هرگز به قیمت یا تخفیف ارسالی از Channel اعتماد نشود. Webhook خروجی با HMAC امضا، timestamp و شناسه رویداد یکتا ارسال شود؛ مقصدها allowlist/اعتبارسنجی شوند، SSRF کنترل شود، timeout و retry محدود باشد و secret امضا رمزنگاری‌شده نگهداری و قابل rotation باشد.
##### Privacy
حداقل‌سازی داده شخصی، کنترل دسترسی به Email/Telegram ID/اطلاعات پرداخت، Terms/Privacy versioning و retention. اطلاعات مالی و Audit با حذف عادی User پاک نمی‌شوند.

### منبع / Source: `12-SECURITY-AUTHORIZATION.md`

#### Ops hardening (audit phases P0 / P9)

Status: procedure. Source: `T-AUDIT-2026-11-09` (T17, T20, T21, T25, T28, T32, T33, T47, T48, T53).
Code-side parts of P0 (log redaction T20/T40, 429 handling T22) already live in `core/logging.py` and the bots; this page covers what only an operator can do on the server.

##### 1. Rotate credentials (do first, in this order)

| Credential | Why | How |
|---|---|---|
| GitHub token pasted into a chat (T21) | A token that was shared in text must be treated as leaked | GitHub -> Settings -> Developer settings -> revoke it. Create a **fine-grained** token limited to this repository (Contents + Pull requests: read/write), 30-day expiry |
| Main bot and every reseller bot token (T20) | Old tracebacks in `docker logs` contained the full token URL | BotFather `/revoke`, put the new token in `.env` / the store row, restart only that bot |
| Anything else that appeared in logs or `.env.bak.*` (T33) | Backup copies of `.env` keep old secrets alive | Rotate, then delete the backup file |

After rotating, confirm the logs are clean:

```bash
docker logs --since 24h telegram_main 2>&1 | grep -Eoi 'bot[0-9]{6,}:[A-Za-z0-9_-]{20,}' | head   # must print nothing
```

##### 2. Host hardening script

`scripts/harden_host.sh` is a dry run by default.

```bash
sudo scripts/harden_host.sh                      # shows every change
sudo SSH_PORT=22 NODE_IPS="203.0.113.10" scripts/harden_host.sh --apply
```

It: enables `ufw` (SSH is allowed first; 80/443 open; panel node ports only for `NODE_IPS`), adds a 2 GiB swap file (T25), encrypts or `chmod 600`s plaintext `.sql` dumps (T32) and **lists** (never deletes) untracked files in `/opt/melorin` and extra project copies (T33, T17).
Docker edits iptables itself, so also make sure containers publish `127.0.0.1:PORT` only.

##### 3. Before every cleanup phase

```bash
scripts/phase_snapshot.sh P2 --backup   # annotated tag + encrypted backup
git push origin pre-P2-<timestamp>
```

Test on `/opt/melorin-stage`, never on production first. Roll back by checking out the tag.

##### 4. Repository access

* Give each collaborator **write** access; never share your own token.
* Branch protection on `main`: one approving review, required CI checks (`ruff`, `lint-imports`, `pytest`, `gen_docs --check`), no force-push.

##### 5. Verify (T48, T53)

* Admin panel -> backup settings: confirm `backup_s3` (off-server copy) is enabled.
* Run `scripts/restore_drill_latest.sh` on staging and record the date in `docs/STATUS.md`.

## منابع و ارجاع‌ها / References

- کد و تست‌های مرتبط در `apps/` و `scripts/`؛ سند فهرست: [00](00-DOCUMENTATION-INDEX.md).

## Audit notes (V-AUDIT / V01 closure)

- **Silent Telegram web sign-in network heuristic (V-13).** "Same network" is IPv4 `/24` or IPv6 `/48`. A shared `/24` (VPS provider, campus, VPN) can make unrelated users "same network", and mobile NAT can move one user across `/24`s. This is acceptable because silent sign-in ALSO requires the browser-held device key and the same client label; the network is only a third factor. Shrink the exposure with `MELORIN_TELEGRAM_WEB_LOGIN_SILENT_DAYS`, or disable silent/auto sign-in with `MELORIN_TELEGRAM_WEB_LOGIN_TRUST_DAYS=0`.
- **Idempotency-Key semantics (V-25).** Retrying `POST /stores/{id}/wallet/topups` with the same `Idempotency-Key` and same body returns the original payment, including a failed one. To start a new attempt after a failure, send a new key. The same key with a different amount/provider answers 409 `IDEMPOTENCY_KEY_REUSE`.
- **`/metrics` response headers (V-38).** The API-wide CSP (`default-src 'none'`) also appears on `/metrics`; it is harmless for a text endpoint scraped by Prometheus and is kept for uniformity.
- **An access token dies with its login (pre-release audit R-03).** The access token carries `fam`, the id of the refresh-token family (the login) it belongs to, and `core.deps.auth_session` refuses it as soon as that family has no live refresh token left. Logout (the whole login, not only the presented token), refresh-token theft detection, an admin's «sign out everywhere» / suspend / remove / reset-access and a password change therefore end the access token immediately instead of after `jwt_access_ttl_seconds` (default 900 s). A password change (`POST /me/password`, `POST /auth/admin/password`) ends every OTHER login of the account and keeps the one that made the change. Cost: one indexed lookup per authenticated request. A token without `fam` (never produced by `identity.service.issue_tokens`, only by code that holds the signing key) is not tied to a login. Each request also still re-checks that the user is active, that an admin is still a super-admin and that admin 2FA is on.
- **Replacing an armed second factor (pre-release audit R-13).** `POST /me/2fa/setup` on an account whose 2FA is already on needs the current authenticator code in the optional body `{"code": "..."}`; a missing, wrong or already-used code answers 401 `REAUTH_REQUIRED` with `{"method": "totp"}`, at most 5 attempts per 15 minutes per account. First enrolment (2FA off) is unchanged. So an access token alone, even an admin panel one, cannot swap the authenticator. The password has the same rule: `POST /me/password` needs `current_password` (an account that has one) or `reauth_code` (the code mailed to its verified e-mail, for an account that has none yet, e.g. Google / Telegram sign-up), at most 5 attempts per 15 minutes per account; an admin account's password changes only through `POST /auth/admin/password` (`/me/password` answers 403 `ADMIN_PASSWORD_ELSEWHERE`).
- **The S3 backup endpoint is an outbound target (pre-release audit R-10).** The endpoint typed into Settings -> Backup is contacted by the server itself, so it must be `https`, carry no credentials, be a public host name and resolve only to public addresses (`domain/backup_endpoint.py` on top of `domain/netpolicy.py`). It is checked when saved, before the connection test and before every backup (a name re-pointed at an internal address later is refused at the next use; the worker then records the backup as `partial`, local copy kept). A self-hosted MinIO on a private network or plain http needs the operator setting `MELORIN_BACKUP_S3_ALLOW_PRIVATE_ENDPOINT=true`; it is deliberately not a field of the admin form. Residual: rclone resolves the name again when it connects, so a DNS answer that changes between our check and its connection is not caught.
