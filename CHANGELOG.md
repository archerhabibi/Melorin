# Changelog

All notable changes to Melorin. The detailed, dated engineering log lives in
[docs/06-ARCHITECTURE-DECISIONS.md](docs/06-ARCHITECTURE-DECISIONS.md) ("Melorin Change Log"); this file is the short,
release-oriented summary. Until v0.1.0 the project was pre-release and breaking changes were allowed; from v0.1.0 on, schema changes are forward-only Alembic migrations and the HTTP API is kept compatible. Versions follow [Semantic Versioning](https://semver.org) (`vMAJOR.MINOR.PATCH`; the policy and the release steps are in [docs/20](docs/20-TESTING-QUALITY-RELEASE.md)); before 1.0.0 a breaking change may only ship in a MINOR release and is always listed here under **Breaking**.

## [Unreleased]

## [0.7.0] - 2026-12-31

Reseller stores now run their own money, refunds, returns and tickets; customers can return accounts.

### Upgrading
- Back up the database first (`melorin backup now`). The update applies migrations `0011_account_return_refund` and `0012_ticket_author_kind`.

### Breaking
- A reseller store's customer money is the reseller's alone. The platform admin no longer lists, opens, approves, rejects or refunds its payments, or changes its payment settings or customer wallets; a read-only archive remains.
- Refunds and account returns of a reseller store are decided by the reseller. The platform admin decides them for the main store only.
- A reseller's website and store management from the reseller's bot are both off by default; only the owner admin role switches them on. Resellers cannot.

### Added
- Account returns with a partial refund: the panel account is disabled and rechecked, a manager queue, a wallet refund that cannot be paid twice, retryable cleanup, and reversal of club points, referral and commission.
- One manual wallet adjustment form for main-store customers, with a balance preview and a safe resend.
- A purchase continues after the wallet top-up is approved (bot and website).
- Several accounts per reseller store, with permissions and notifications.
- Resellers list, answer and close their customers' tickets, and handle orders, refunds and returns, on the website and in the store bot.
- Typed store settings (colour, support link, contact, headline, intro) shown on the website and in the reseller bot.
- The admin chooses whether a group destination is filled by the panel's user count or by Melorin's active accounts.

### Changed
- A reseller store starts with its Telegram bot only: the application asks for the bot token, not a domain. The admin adds a domain later.
- The reseller owner can manage the store inside the bot (payment card, bot texts, customer wallets and store broadcasts, each confirmed before it is saved) once the main administrator switches it on.
- While bot management is off, a reseller's notices carry no management button and point to the reseller panel on the website.
- The renewal grace period after expiry is configurable (default 30 days, 0 turns it off).

### Fixed
- Retrying a stuck account return from the admin panel reported success but queued nothing. The retry is now saved and audited.
- A package hidden from the storefront could still be bought as a new purchase.
- Platform sales reports counted money paid to resellers.
- A replaced reseller bot could lose messages.
- A failed outbox event could store a bot token; public store answers carried internal branding records.

## [0.6.0] - 2026-12-28

Sales are redesigned around panels, destinations and bundles ([ADR-001](docs/architecture/decisions/ADR-001-sales-destinations.md)).

### Upgrading
- Back up the database first (`melorin backup now`). The update applies migrations `0006` to `0010`.
- Old destinations that do not name one panel object become `legacy` and are **not sold**, and a bundle without a destination is not offered. After upgrading, create destinations from the panel's groups or inbounds, add them to your bundles and make a test purchase ([steps and rollback](docs/implementation/sales-destination-redesign-report.md)).

### Breaking
- The capacity slot "server" is now a **destination** (database revision `0006_destinations`): `/admin/servers` is `/admin/destinations`, `server_id` / `allocated_server_id` are `destination_id`, and the metric `melorin_server_capacity_ratio` is `melorin_destination_capacity_ratio`.
- A destination names exactly one panel object (group, template or inbound) and is the only owner of its capacity, usage and health.
- Bundles sell destinations instead of whole panels; an order stores `selected_destination_id` instead of `selected_panel_id`.
- No payment is taken without a reserved place on a destination. A panel count that is missing or older than 10 minutes stops new sales there.
- A manual account assignment must name a destination.

### Added
- "Panels and sales destinations": two views of one screen, showing shared usage, the bundles and why a destination cannot be sold.
- Destinations and the distribution method are chosen in the bundle form, with a preview of the customer's buying path.
- Distribution method `least_active`: new sales go to the destination with the fewest accounts in service.
- The web store, the main bot and reseller bots let the customer pick a destination when a bundle is manual; the bots page long lists.

### Changed
- A bundle can only be switched on when it has a listed package and a valid destination.
- An order the panel itself rejects is refunded at once instead of being retried (paid bot renewals and upstream-bot purchases still retry).

### Fixed
- A package hidden in a bundle, or a bundle closed to resellers, could still be bought through an old button or a direct request.
- A queued renewal and an admin's plan change could move a PasarGuard account out of its destination.
- Attaching an account by hand accepted renewal orders, and did not record when the order was completed.
- Renewing an account that has no destination took the money before failing.

## [0.5.0] - 2026-12-26

The server menu (`melorin`) is new.

### Breaking
- Menu numbers changed: Status `1`, Logs `2`, Services `3`, Settings `4`, Web panel `5`, Update `6`, Backups `7`, Move server `8`, Doctor `9`; Uninstall moved to `d` (Danger zone). Automation should use the commands, not menu numbers.

### Added
- Arrows or j/k and Enter, or the key itself; `q` / Esc goes back on every screen; Persian and Arabic digits work.
- A header with the state of the stack, the domains, the version and the age of the last backup.
- `MELORIN_PLAIN=1` (numbered list), `NO_COLOR=1`, `MELORIN_ASCII=1`; readable at 80x24 and on a phone.
- `melorin apply` (start the services and apply `.env` changes) and `melorin restart SERVICE`.

### Fixed
- A checkout without the release tag no longer announces the installed release as an update.
- After an update that stopped half way, the menu, `version` and `doctor` say so instead of "up to date", and Update offers to run it again.
- Ctrl-C at a question now cancels it (before, the next Enter could start an update).
- Messages no longer advise `melorin restart` to apply `.env` changes: a restart does not re-read it.
- The backup list, the containers table and the backup key warnings no longer wrap mid-word on a narrow terminal.
- `melorin restart api` restarted everything; `restart` and `logs` without an installation now say so.
- Giving up a question under Move server or Backup key (`q` or Enter) no longer reports `OK Finished` or `FAILED`.
- Services → Containers shows one line per service instead of the raw `docker compose ps` output with image digests.

## [0.4.0] - 2026-12-25

PasarGuard groups are chosen by name instead of typing numeric ids.

### Added
- Choose PasarGuard groups by name, with search, select all and each group's users, hosts and inbounds: while adding or editing a panel, in the server form and in the setup wizard. Numeric ids can still be typed when the panel cannot be read.
- In that list, search also finds groups by inbound name (Persian digits work), an inbound filter lists one inbound's groups with their count, and Shift-click takes a whole range.
- From nine groups on, the list is a compact grid of name tiles sized by the longest name, so dozens of groups fit on one screen; a switch brings back the detailed cards and the browser remembers it. The count and bulk buttons stay on screen while scrolling, and the chosen names fold after eight.
- The list counts the choice (`10 of 48`) and can show only the chosen groups; while it is narrowed, the bulk buttons select or clear just the rows on screen.
- Server cards name their PasarGuard groups or template (`VIP1, VIP2, VIP10` and a count of the rest) instead of numeric ids; so does the account detail.
- The server wizard also marks the groups that the panel's default destination already sells on.
- A panel with no destination yet offers the wizard on its card, so one destination per group needs no first manual destination.
- A destination that inherits from the panel says which groups (or template) that currently means, by name.

### Fixed
- PasarGuard groups made of single hosts (`host_ids`, no `inbound_tags`) are no longer treated as serving nothing, which blocked sales to them.
- A pasted PasarGuard dashboard address or API key is accepted as copied.
- Clicking the already open type tab of a destination no longer empties the chosen groups or resets the template.
- Escape in the group search clears the search; it no longer asks to close the form and lose the choice.
- The location field of a destination no longer draws its pin icon over the text.
- Typing group or template ids by hand takes Persian digits, and a pasted list (`1, 2, 3`, or one per line) is no longer glued into a single wrong id.
- In the dark theme, the admin's checkboxes, drop-down menus and scrollbars are now dark; unchecked boxes no longer show as bright white squares.
- A panel's templates tab shows how a template differs from its package in gigabytes, days and group names, not raw bytes, seconds and ids.

## [0.3.0] - 2026-12-24

Moving to a new server is now two commands.

### Added
- `melorin export` (menu 11) on the old server: one sealed transfer file with a fresh backup, its key and your settings (bot token, alerts, OCR, offsite copy), opened only by a code shown once.
- `melorin move` (menu 10) on the new server, also straight from the installer: `get.sh ... move /root/FILE.kit`. It installs Melorin when the server is empty, restores paused, copies the settings, shows the health check and asks before starting the bots.
- `melorin move root@OLD-SERVER` fetches the backup, key and settings over SSH (also from older installations without `export`).
- The menu and `melorin status` show the installed version and whether a newer release exists.
- `melorin move` on a server whose images are older than its files (an old installation, newest installer) updates it before restoring.

### Changed
- **Breaking:** `melorin move` no longer prints a step-by-step guide and waits for files; it takes a transfer file, a server address or a backup file.
- `melorin restore --from` finds the key by itself; `--identity` is only needed when the key file is somewhere else.
- `melorin update` follows releases: an installation made from a release tag moves to the newest release instead of staying on its tag.

### Fixed
- An image build that fails because Docker Compose raced on the shared API image is retried.
- A paused system no longer shows a raw `503` in `melorin status`.
- A first-login file left over from installing is marked as not valid once another server's database replaces the accounts.

## [0.2.0] - 2026-12-22

Moving an installation to another server ([design](docs/designs/restore-migration-ux-v1.md)). The backup format stays at version 2: existing backups keep working.

### Added
- `melorin move` (menu: Backups → 6): a guided move to a new server, and a "what to do now" list after restoring another server's backup.
- `melorin backup key` guides you to an off-server copy of the key (fingerprint, ready `scp` command, `saved`, `show`, `remove`); `status` and `doctor` remind you until it is confirmed.
- Backups record the store and admin domains. `restore` shows both when they differ (`--domain keep|backup`; this server's are kept by default).
- `restore --start-paused` and `melorin resume`: the panel comes up, the Telegram bots and background jobs wait.
- `melorin domain [show|set]`: change a domain without the menu, DNS checked before anything is written.
- Admin panel, Backups page: where the key is and how to move to another server.

### Fixed
- The restore menu asks for the key file, a relative path is read from the folder you ran `melorin` in, and a wrong key explains which key is needed.
- The admin panel and docs no longer say the private key is never on the server.
- The READMEs, the product overview and `get.sh --help` show the real one-line installer from the latest release.

### Security
- CI ignores one `pillow` advisory (GHSA-rr9w-vmjp-9cg9, `ImageMath`, which Melorin does not use) until a fixed release exists ([ADR-R4](docs/06-ARCHITECTURE-DECISIONS.md)).

## [0.1.0] - 2026-12-20

First release. The dated entries below are the pre-release development history, newest first.

### Known limitations (0.1.0)
- **Verified by hand by the owner (2026-12-20):** creating a panel, three products and a package; enabling card-to-card; topping up a Telegram account, sending a receipt image and approving it by hand; buying a product; renewing a service; the Telegram bot buttons; backup and restore.
- **Not verified end to end in this release:** the Zarinpal gateway against its Sandbox, Telegram login, the store logo on a live install (unit/service/HTTP tests cover it), off-site (S3) backup delivery, and a restore on a physically separate host. A restore on a "new server" (fresh age/signing keys, other encryption key and JWT secret) is covered on one host by `make e2e-restore-full`. Treat these as unproven until a later release records evidence.
- **Reseller API path.** The reseller API is versioned on its own, so its routes read `/api/v1/reseller-api/v1/...` (5 of 414 paths). It may be renamed in a MINOR release before 1.0.0 (listed as **Breaking**).
- **Provisional receipt approval** (off by default): a `blocked` mark is sticky and temporary reasons are not released automatically, so they need a human review; the duplicate-reference check looks at a store's last 400 payments only.
- **Dependencies:** major upgrades (for example Vite 8, ESLint 10, Redis 8, Prometheus 3) are deliberately deferred to a later release.

### Release preparation
- **License.** Proprietary, all rights reserved (owner: archerhabibi); package metadata is `UNLICENSED` / `LicenseRef-Melorin-Proprietary`.
- **Repository.** Renamed from `melorin-py` to `Melorin`; installers, README and docs use the new URLs (the old ones redirect).
- **Payments / upstream bot.** Financial reconciliation hardening and a durable PostgreSQL purchase journal for the upstream-bot adapter (new migration `0005_upstream_bot_ops`, `orders.panel_operation_state`); database errors on that journal are caught narrowly (`SQLAlchemyError`, `OSError`).
- **Operations.** `scripts/ops_watch.sh` no longer logs a phantom "new container" entry every five minutes; the Deploy workflow runs through a restricted SSH key with a forced command.
- **Security.** The whole git history was scanned with gitleaks: five findings, all false positives, recorded in `.gitleaksignore`.
- **Security.** Outside development, a secret, token, database password or first-admin password that still carries a template marker from `.env.example` (`replace-…`, `change-me`, …) is now refused at start-up and at bootstrap, however long it is. Before, the template JWT secret, metrics/health tokens, database password and admin password passed the length check.
- `@melorin/api-client`: متد `raw(path, init)`؛ `authFetch` و `useCall` در admin-web روی آن اجرا می‌شوند (ترنسپورت واحد).

### 2026-12-19 — Store logo: the main store and every reseller set, replace and remove their own logo
- **Website.** The header badge, footer, login card and hero card show the store's logo; the browser tab icon (favicon) and the home-screen icon come from it too. A store without a logo keeps the first-letter badge and a neutral tab icon, so nothing changes until a logo is uploaded.
- **Admin panel.** The main store's drawer has a «لوگوی فروشگاه» card: choose a PNG/JPG/WebP, see it live on a light and a dark badge and as the tab icon, pick whole logo (contain) or square crop (cover), save or remove it. It only talks to `admin/stores/main/logo`.
- **Reseller panel.** A reseller sets their own store's logo from «تنظیمات» with the same live preview; one reseller can neither see nor change another store's logo.
- **Telegram.** `/start` greets with the store's logo (main bot and each reseller bot) and falls back to the plain text welcome on any problem; a renamed store or a new logo applies within a minute without a restart.
- **API.** `GET|PUT|DELETE /admin/stores/main/logo`, `GET|PUT|DELETE /stores/{id}/reseller/logo`, the public `GET /stores/{id}/logo/{size}?v=` (cached for a year under its versioned URL) and `GET /site/icon` (the tab icon of the visited host); `StoreOut.logo`.
- **Security.** SVG is refused (it is code). The real content is decoded, never trusted by extension, then re-encoded to square PNG renditions with no metadata; file names are random and the original upload is never stored.
- **Database.** New `store_logos` table and `stores.logo_version` (migration `0004_store_logos`).

### 2026-12-02 — Product pictures: the admin gives each product a picture, the store's main page shows it
- **Admin panel.** The product drawer has a «تصویر محصول» section: choose or drop a JPG/PNG/WebP, see it in the 4:3 box of the store card, replace it, remove it, or back out; it is applied with the drawer's save button («ذخیره تغییرات» / «ساخت محصول»). «نحوه‌ی نمایش در کارت فروشگاه» decides how the card frames it: «پر کردن کادر» (crop, with a horizontal and/or vertical slider for the part that stays in view - only for the axis the picture really loses) or «نمایش کامل تصویر» (whole picture over a blurred copy of itself, for logos, flags and posters). Changing only the framing sends one `PATCH` and uploads nothing; a replacement starts from the default framing (fill, centred), never the old picture's. Product cards and the product table show the picture. Checks the API would make anyway (type, 5 MB, 200 px, pixel count) run before the upload; a failed upload never creates a second product. Documented in the Help Center (topic «محصولات VPN»).
- **Store.** Package cards in the «سرویس‌ها» section of the main page show the picture edge to edge in a reserved 4:3 box (no layout shift), lazy-loaded, with an 800 px / 1600 px `srcset`, framed the way the admin chose. A product without a picture (or whose file cannot be loaded) never shows a broken icon: next to cards that have a picture it gets a quiet same-size placeholder so the grid stays level, and while no product has a picture the store looks exactly as before. Reseller domains use the same cards, so they show it too.
- **API.** `PUT` / `PATCH` / `DELETE /admin/products/{id}/image` (catalog write, row-locked, audited as `product.image_set` / `_replaced` / `_framed` / `_removed`) and the public `GET /products/{id}/image/{card|full}?v=` (WebP renditions, ETag, one-year immutable cache per version). Products and catalog items carry an `image` object (`url`, `full_url`, `version`, sizes, `fit`, `focus_x`, `focus_y`). Uploads are fully decoded without exhausting a worker (JPEG at reduced scale, bounded to 40 MP; PNG/WebP to 16 MP), converted to sRGB, stripped of EXIF/GPS and re-encoded; only the renditions are stored, as `file_objects` rows, and are removed with the picture or the product.
- **Database.** A new `product_images` table (one row per product, `fit` / `focus` check constraints) is part of the `0001_initial_baseline` migration (pre-release, edited in place): recreate pre-release development databases.

### 2026-11-30 — Admin panel: Help Center («راهنما»)
- **Persian help for every page, tab and drawer** of the web admin panel: 26 topics (one per menu entry, with each hub tab and each drawer explained on its own), 11 guides (getting started, how the system works, roles and access, money flow, daily routine, troubleshooting, sign-in and access recovery, first sign-in with an invitation link, shortcuts, security, reseller journey) and a glossary of the terms the panel shows. Each topic has what-it-is, field/status tables, step-by-step common tasks, FAQ, pitfalls and the role access matrix.
- **Reachable from anywhere:** the «راهنما» button in the top bar, `?` / `F1` (help of the current page and tab, or of the open drawer), the «راهنمای این بخش» button beside hub tabs, the full page `#/help`, and Persian search (`Ctrl K`). The sign-in screen has a «ورود نمی‌شود؟» button that opens the sign-in and recovery guide without a session, and the invitation page (`#/accept-invite`) has «راهنمای این صفحه» for the invitee's first sign-in. Help opened before sign-in is standalone: no link to the Help Center, no «go to the screen» button and no F1 hint, because anything that changes the URL hash there would drop the one-time invitation token and the half-finished set-up. Deep links: `#/help?topic=<slug>&anchor=<id>`.
- **Cannot rot silently:** `tests/help-content` fails on a menu entry, `?tab=` value or `<Drawer>` without help and checks every quoted «label» against the real UI text. Content schema and authoring rules: `apps/admin-web/src/help/README.md`; design notes in docs/09.

### 2026-11-27 — Prelaunch hardening
- **Read-only ledger audit (PRE-007).** `wallet.ledger_audit` reports unbalanced transactions, wallet balance drift against the sum of entries, and reversals that are not the exact negation of the original; `ledger_audit_job` runs it daily (00:20 Tehran) and logs `LEDGER AUDIT FAILED` as an error (alert on it). It never writes. Tests on SQLite plus a real-PostgreSQL check after concurrent refunds.
- **Ledger/payment invariants in the database (PRE-007).** Baseline (pre-release, edited in place) adds `ck_ledger_entries_amount_nonzero`, `ck_ledger_transactions_not_self_reversal`, `ck_payments_amount_positive`, `ck_payments_status_valid`, `ck_wallets_status_valid`, and on PostgreSQL a deferred constraint trigger `ledger_entries_balanced` that rejects, at COMMIT, any ledger transaction whose entries do not sum to zero. `tests/postgres/test_ledger_db_constraints.py` proves each guard against a real PostgreSQL built from the baseline. Recreate pre-release development databases from the baseline.
- **Reproducible install (PRE-011).** New `release.yml`: pushing a plain `vX.Y.Z` tag runs `scripts/check_release_version.py` (tag must equal the canonical API version) and publishes a GitHub Release with `get.sh`, `melorin.sh` and `SHA256SUMS`. Both READMEs now show download -> `sha256sum -c` -> `get.sh --ref vX.Y.Z` instead of piping `main`. `get.sh` already refuses moving `main` once a tag exists. No tag has been created yet: tagging `v0.1.0` is the owner's release decision.
- **API version single source (PRE-010).** `melorin._version` reads `[project].version` from `apps/api/pyproject.toml`; `app.version`, OpenAPI `info.version` and the committed snapshot are `0.1.0` (was a hardcoded `1.0.0`). `tests/unit/test_version_single_source.py` fails on any disagreement.
- **Gateway payment reconciliation (PRE-006).** New `payment_inquiry_reconcile_job` (every 15 min): read-only provider inquiry for old pending gateway payments; only the shared verify path credits (once); `FAILED` closes the payment; ambiguous/stale cases are flagged `needs_review`; provider errors back off. See docs/15.

### Telegram bot: ONE account button that opens Google's «Choose an account» page, then the account on the site
- **One button, one destination.** The bot has a single «🌐 حساب من در سایت» entry (reply menu, inline menu, `/me`). It lists which sign-in methods (Telegram, Google, e-mail) the one account has - only what Core reports - and gives ONE link button, «🔐 ورود با Google و باز کردن حساب». The separate «اتصال Google» / «باز کردن حساب» / «✉️ افزودن ایمیل» variants are gone, and so is the `next` field of `POST /me/web-handoff` (and `&n=<dest>` in the URL): nothing a client sends can steer the link. The response is `{url, google_linked, google_flow}`.
- **Straight to Google.** With the redirect flow configured the URL is `/api/v1/auth/google/start?h=<single-use token>`: the person's own browser goes directly to Google's «Choose an account» page (`prompt=select_account`, `login_hint` when a Google is already linked). A Telegram reply-keyboard button can only send text, so the shortest path Telegram allows is two taps (menu, then this button).
- **Only a proven Google opens the account.** OAuth authorization code + PKCE (`modules/identity/google_oidc.py`, same shape as the Telegram OIDC flow): signed HttpOnly flow cookie with `state`, `nonce`, the PKCE verifier and the Telegram account the hand-off proved; the callback swaps the code (Client ID + Client Secret + verifier), verifies the `id_token` like the one-tap flow, and checks that Google echoed OUR nonce. Any failure - denied, expired, forged state, wrong nonce, Google unreachable, rejected secret - ends on `/?g=<reason>` with the visitor a **guest** (the shop without an account) and a Persian message; no login pop-up is forced.
- **First link needs one tap.** A Google account that is not linked yet asks ONE confirmation on the site that names both accounts (`GET /auth/google/pending`, `POST /auth/google/confirm|cancel`, held in a separate 5-minute HttpOnly cookie, never in the URL). Without it, a hand-off link an attacker forwarded would silently attach the victim's Google to the attacker's account. An already-linked Google goes straight in.
- **Identity stays coherent.** A Google account that belongs to another person is never merged: it opens the existing `IdentityLinkReview` (admin «هویت» > «نیاز به بررسی»); the visitor stays a guest (`?g=review`). Plain Google sign-in from the site shares the same callback and the one-tap button's rules; admins never get a storefront session from it. `google.py` is split into claim-level `link_google_claims` / `login_with_google_claims` / `google_link_state`, so every Google entry point applies the same link/conflict rules.
- **Admin settings** (Settings > Google): write-only, encrypted **Client Secret**, a `redirect_login` switch with a live status line, and every storefront **Redirect URI** (main store + each reseller domain) ready to copy into Google Cloud Console. Without a Client Secret the bot's button falls back to the earlier direct hand-off (`/#/auth/handoff?t=`), so nothing breaks while Google is not set up.
- Still true from before: when the customer confirms a link, `link_persons` closes every open review between the two persons' accounts (`person_link:user`; an admin's own decision records `person_link:admin`). Removed earlier (never released): the Telegram Mini App pop-up.
- Breaking (pre-release): `POST /me/web-handoff` loses `next`, gains `google_flow`; `GET /auth/google/config` gains `redirect_login`; the admin Google settings gain `redirect_login`, `client_secret` (in), `client_secret_set`, `redirect_uris` (out); store-web's handoff hash accepts only `#/auth/handoff?t=<token>`. OpenAPI snapshot and generated types are regenerated. Tests: `tests/http/test_google_redirect_flow.py` (18 end-to-end cases with Google faked at the two network seams), store-web `google-redirect` / `google-confirm`, admin-web `google-login-settings`.

### Store identity is no longer the product name (ADR-R3)
- "Melorin" is the platform's name, not any store's. The main store is named at install (`MELORIN_BOOTSTRAP_MAIN_STORE_NAME`, installer question, `MAIN_STORE_NAME`; empty = «فروشگاه اصلی») and renamed later with the new audited `PATCH /admin/stores/main`; a bootstrap re-run never renames it. The bootstrap admin is `Admin`, not `Melorin Admin`.
- Customer-facing text carries the store's own name: login-code, link-e-mail and re-authentication e-mails (store of the website the request came through; product name only when no store can be determined) and the Zarinpal payment description. `core/brand.py` is the single place for the name rules.
- A customer's authenticator app (`POST /me/2fa/setup`) shows the store's name instead of «Melorin» (issuer and label are now percent-encoded); a worker notice without a title is headed by its store's name. `melorin install --store-name` / `MAIN_STORE_NAME` set the name unattended.
- Breaking (pre-release): the Zarinpal description changes from `Melorin <id>` to `<store name> <id>`; the OpenAPI snapshot and generated types carry `PATCH /admin/stores/main`.
- Storefront (`store-web`) renders the store's own name in the header, footer, page title and description, the sign-in dialog and the "why us" section (neutral placeholder while loading or when Core is down); the static HTML shell is neutral. The admin «فروشگاه‌ها» drawer gets a rename form for the main store. The Telegram bot greets in the store's name and no longer falls back to a guessed `MelorinBot` link in the referral screen (it shows the referral code instead).

### Admins are ordinary customers in the main store (bot and website) and still admins
- Bug: the admin's own account was refused everywhere a customer signs in («این ربات مخصوص مشتریان است», `ADMIN_USE_PANEL`): the admin could not buy, renew or open the account page, neither in the bot nor on the store website.
- Now one admin account is both. Signing in to the **main store** (main bot, Mini App, web handoff, Telegram website login / OIDC, e-mail code) opens a normal **customer session**: own wallet, orders, accounts, tickets, renewals. The session is bound to its channel, so it carries no admin rights (`AuthSession.is_admin_session`); `/admin/*` stays closed to it and the admin panel (password + TOTP) stays the only way to an admin session. Every admin can do this; Google sign-in keeps its admin-panel meaning; a **reseller's** bot / website still refuses admin accounts (`domain.admin_access.may_shop_as_customer`: a reseller is a third party who sees its customers).
- **Security (found in review of the first version of this branch, fixed here):** a customer session of an admin account is proven by a Telegram ID or an e-mail code, never by password + TOTP, yet `/me/password`, `/me/2fa/*`, `/me/identities/*`, `/me/link-codes/telegram` and the `/identity/*` link/unlink/reauth/consolidation POSTs only asked for "a user". Reproduced: Telegram session -> `POST /me/password` (no current password) -> `POST /me/2fa/setup` + `/enable` with the attacker's own secret -> `POST /auth/password/login` = an admin-panel session. New dependency `CredentialUser` (`core/deps.py`): for an admin account those routes answer `403 ADMIN_USE_PANEL` unless the session is an admin-panel session; each refusal writes a `admin_credential_change_refused` security event. Everybody who is not an admin is unaffected.
- `GET/PATCH /me`: `is_admin` is now what *this session* may do (false in the bot / store), the new `admin_account` says the account belongs to an admin (as `TokenPair.admin_account`, now set by `issue_tokens`). The bot `/start` still adds one line saying admin alerts arrive in this chat.
- Tests: `tests/http/test_admin_customer_session_sealed.py` (the attack, a fail-closed enumeration of every mutating `/me` and `/identity` route, plain customers untouched, panel session still works, security log, reseller bot refused), `test_admin_as_customer_http.py` (customer session, `/admin` closed, several admins, top-up -> purchase -> provisioning), and the updated sign-in / handoff / binding / Telegram-login tests. `ruff format` of the two test files CI flagged.

### Admin web: payments screen redesigned as a four-tab hub
- The «پرداخت‌ها» menu was one endless page (KPIs, review queue, list, bank-SMS settings and inbox, fast receipt review, duplicate-picture policy, gateway settings, OCR). It is now a hub with four tabs, split by what the admin is doing: **تراکنش‌ها** (KPIs, receipts waiting for a decision, filters, list, refunds), **رسیدها** (fast review and provisional approval, duplicate-picture policy, OCR), **پیامک بانک** (automatic card-to-card verification) and **درگاه‌ها** (card and Zarinpal of the main store, forms always open instead of an accordion at the bottom).
- Deep links: `#/payments`, `#/payments?tab=receipts|sms|gateways` (an unknown tab falls back to transactions). The transactions tab shows how many receipts wait for a decision and the receipts tab how many provisional charges wait for a final one, so urgent work is visible from any tab.
- Each tab fetches only its own data (gateway destinations and bank SMS are not requested while the admin looks at transactions); the payments list, the main store lookup and the typed receipt download are shared by the hub (`usePaymentsData.ts`). `BankSmsPanel` no longer embeds `ReceiptReviewPanel`.
- No API or permission change. Tests: `payments-hub.test.jsx` (tabs, badges, deep links, lazy loading per tab); typing ratchet lowered to 1956.

### Installer: one-line install redesigned (get.sh, melorin.sh, install_server.sh)
- `get.sh` is a function-wrapped bootstrapper (a truncated download does nothing), re-runs itself through sudo, checks apt/OS/network, installs the prerequisites with a lock- and dialog-safe apt, clones atomically with retries, accepts only strict `vX.Y.Z` release tags and a full 40-char `--commit` pin, and sets `core.fileMode=false` (its own `chmod +x` used to leave the checkout git-dirty).
- Unattended mode: `melorin install --domain D --admin-domain A --email E --yes` (bot token via `MAIN_BOT_TOKEN` / `--bot-token-file`, never argv); inputs and DNS are validated before anything starts. `melorin doctor` is a read-only check of the server and the installation.
- No terminal (ssh without `-t`, cloud-init) no longer ends with exit code 0 and nothing installed: the menu explains and exits 2 (`has_tty` really opens `/dev/tty`).
- The install runs detached (`setsid`, log `/var/log/melorin-install.log`, lock, exit code file) and is followed live; a dropped connection no longer kills it, and the one-time admin password is saved to `/root/melorin-credentials.txt` before the build.
- Docker: Compose v2 plugin, minimum version and a running daemon are verified; installed from the official apt repository. Image builds stream live, retry network errors and explain Docker Hub rate limits, blocked registries, full disks and out-of-memory.
- Fixes: a repair re-run of an installed server no longer dies in `bootstrap`; `melorin update` exits 0 when already current and picks only `vX.Y.Z` tags; `ufw` is never enabled without a confirmed SSH port; `uninstall` refuses a non-checkout directory (a copied `melorin.sh` would have deleted its own folder).
- Not root with a password-protected sudo and no terminal (cloud-init, ssh without `-t`) now gets an actionable message instead of sudo's bare "a terminal is required"; the `doctor` help no longer claims it "installs nothing" (it fetches the project and the download prerequisites, but installs no Melorin component).
- Tests: `tests/contracts/test_one_line_installer.py` runs the scripts (truncated download, no-tty, validation, retry, port owner, failure hints).

### Telegram: mandatory channel membership (force join) for the main bot
- Admin switch «عضویت اجباری کانال» (system area): up to 5 public or private channels, custom message, membership cache, live preview and a Telegram check (bot must be a channel admin).
- Enforced by Core at `POST /auth/telegram/bot`: `403 CHANNEL_JOIN_REQUIRED` with the channels still to join; sign-up and referral are kept; fail-open when a channel cannot be read; reseller bots are never gated.
- Main bot shows a join screen with one link button per channel and «✅ عضو شدم»; a `/start` deep link received while gated is replayed after joining.

### Bank SMS: end-to-end typed API (admin-web + API contract)
- Core declares response models for every admin and reseller bank-SMS route (`BankSmsOverviewOut`, `BankSmsSourceSavedOut`, `BankSmsMessageOut`, `BankSmsTokenOut`, `BankSmsReconcileOut`); the OpenAPI snapshot and generated TS types now carry real bodies instead of `{}`, and `status` / `direction` / `matched_by` are literal unions. The save body types the tuning knobs (`BankSmsSettingsIn`); ranges and unknown keys are still rejected by `clean_settings` with `BANK_SMS_SETTING_INVALID`.
- admin-web `BankSmsPanel` reads every response from the generated types (no `Json`, no casts); `@melorin/web-kit/bankSms` has real `BankSmsForm` / `BankSmsSourceBody` types; shared `errMsg()` in `shared/kit.tsx` (also understands FastAPI 422 lists).
- Fixed: changing the status filter, pairing, ignoring or reconciling no longer wipes the unsaved settings form; stale or aborted loads cannot overwrite newer data; a 422 validation message is shown instead of the generic failure text.
- Tests: typed GET/PUT/POST requests, form preservation, 422 message, OpenAPI contract guard for all bank-SMS routes; typing ratchet lowered to 1993.

### Admin web: typed receipt downloads
- `@melorin/api-client` gets `rawGet(path, init)`: a typed GET for binary endpoints (receipt images). The path must exist in the OpenAPI snapshot, path parameters are required exactly when the operation declares them, `query` is typed, and a missing parameter is a rejected promise. It shares the bearer-token / single-refresh transport with every other verb.
- Payments screen: the three receipt viewers (payment list, drawer, receipt-review queue) use that typed download and one `openBlobInTab` helper instead of hand-built `/api/v1/admin/payments/${id}/receipt` strings; the drawer ignores a download that finishes after the admin moved to another payment; the destinations effect depends on the typed client it actually uses.

### Zarinpal refund credential (fix/zarinpal-refund-credentials)
- The Zarinpal `access_token` (needed only for refunds) can now be added, replaced and deleted from the admin payments screen and the reseller store settings; it stays write-only: the API only reports `has_access_token`.
- `store_config.upsert` validates Zarinpal secrets with a typed model (`ZarinpalSecretIn`, unknown fields refused): omitted/blank keeps the token, a value replaces it, `clear_access_token: true` deletes it, and replace + delete in one request is a 422 `PAYMENT_CONFIG_INVALID`. A refused request changes nothing (validation runs before the row is touched); the audit record carries `access_token_changed`.
- `GET /stores/{id}/reseller/payment-config` now uses the same view as the admin API (`merchant_id`, `has_access_token` for Zarinpal), and the reseller form no longer wipes `public_config` on save.

### Audit remediation (V-AUDIT / V01 reports)
- Worker job lock fails closed: when Redis cannot confirm the per-job overlap lock (not configured, error, timeout after 3 short attempts) the job does not run, `JobLockUnavailableError` reaches ARQ and `melorin_job_runs_total{outcome="lock_error"}` counts it; new alert `MelorinJobLockUnavailable`; `lock_ttl` must exceed `timeout`; the worker refuses to start without `MELORIN_REDIS_URL`; lock failures log one line instead of a traceback per tick.
- Receipt OCR is a worker job (`payments.receipt_ocr`, `modules/payments/ocr_job.py`), no longer part of the upload request (V01 V-21): the upload answers at once (`receipt_read.ocr_state = pending`), the per-store daily vision budget is spent in the worker, and the grace credit waits (`ocr_pending`, at most 1 h) for a pending reading.
- One outbound-address policy (`domain/netpolicy.py`): CGNAT, NAT64, 6to4, Teredo and mapped forms are refused; numeric hosts (`127.1`, `0x7f.1`, `2130706433`) are parsed; used by webhooks, domain verification and panel URLs (V-011).
- Webhook delivery resolves once (non-blocking), validates every address and connects to that address with the real SNI/Host; a refusal is a counted failure that auto-disables the endpoint instead of an endless re-claim (V-012, V-013, V-014).
- `admin_area_guard` fails closed for a customer session on an `/admin/` path (V-08).
- Second pass: an admin session is refused once the account's second factor was reset (V-07); a future-dated Telegram `auth_date` is refused (V-12); Zarinpal's echoed amount must equal the request (V-24); `telethon` added to `pyproject.toml` (V-01); wallet lock-order invariant documented (V-29).
- Installer: `melorin update` takes an encrypted backup before `alembic upgrade head` and prints the rollback command (V-020); `get.sh` explains a non-empty non-git `APP_DIR` (V-33); the Dockerfile verifies the PGDG key fingerprint (V-04/V-025).
- Tests: the admin route walk now reads the real OpenAPI route table and pins the owner-only families (V-09/V-10).
- Order/ticket codes work on SQLite (dev default) as well as PostgreSQL sequences (V-26).
- Installer: no hidden commit pin (newest tag, else `main`); `melorin update` moves to the newest release tag; `secrets/` is git-ignored and `secrets_init` creates the bind-mounted files so Compose never creates directories (V-32, V-32a, V-34, V-35).
- Web nginx: 6 MB bodies, 404 for missing assets, gzip; Prometheus lifecycle endpoint off (V-008, V-009, V-024).
- Alerts: `MelorinApiDown` and `MelorinAlertSeriesAbsent`; the main Telegram bot idles (healthy) when no token is configured (V-006, V-005).
- Python 3.12 is enforced at import (V-02); grace credit has a `min_account_age_hours` setting and needs a proof signal (V-22).
- Third pass: the OCR base URL goes through the shared outbound policy at save time and (resolved, non-blocking) before every vision call (V-021); a per-store daily cap (`MELORIN_RECEIPT_OCR_DAILY_CAP`, default 300) stops a customer burning the paid OCR budget (V-21); a failed Google sign-in also drops the single-use nonce cookie (V-11).
- API runs 2 uvicorn workers by default (`MELORIN_API_WORKERS`) with a concurrency limit and 2 concurrent KDFs per process (V-028); CI gets a SQLite lane (V-40) and a gitleaks allow-list for fake fixtures (V-029).

- Fourth pass (remaining V-AUDIT gaps): the admin bootstrap validates the e-mail with the same `email-validator` the login schema uses and the installer menu refuses `.test/.local/.invalid/.onion` up front, so an install can no longer create an admin who is locked out with HTTP 422 (V-004); in external-proxy mode the post-install check probes the loopback ports instead of `https://<domain>/` (no more ~1 min false warning per domain) and the "reseller bots disabled by default" message is corrected (V-010); backup checksums store the archive basename and the drill/verify scripts check from the archive's directory, and the restore drill now also requires an `alembic_version`, a non-empty `users` table and the same revision as the live database (V-027); `target="_blank"` links all carry `rel="noopener noreferrer"` (V-030); the compose memory comment states the 3584 MiB steady-state budget vs. the 3856 MiB sum of every cap (V-05).

- Fifth pass (last open V-AUDIT items; V-023/V-024 image refresh and container hardening are deliberately deferred): a refresh token is bound to the client family that received it (user-agent with version numbers stripped), so a token replayed from another kind of client burns the whole family instead of minting one free pair, while a browser auto-update keeps its session (V-06); the 2-second `poll_tick` heartbeat no longer writes two log lines per run, failures stay visible (V-026); `pyproject.toml` now declares `tzdata` and a unit test keeps it equal to `requirements.in` (V-01); the Caddy CSP `connect-src` is `'self'` plus Google sign-in instead of any https origin (set it for a separate API origin, `VITE_MELORIN_API_URL`) (V-032); the API image copies only the backup/restore scripts it runs (V-025); the installer ends with a loud warning when no off-site backup target is set (V-027); `melorin update` can require a signed release tag (`MELORIN_REQUIRE_SIGNED_TAGS=1`, `git verify-tag`) (V-020); the deliberate missing `-e` in `melorin.sh` is documented (V-036).
- Sixth pass (closure): documented the silent-sign-in network heuristic (V-13), Idempotency-Key retry semantics (V-25) and the `/metrics` CSP (V-38) in `docs/12-SECURITY-AUTHORIZATION.md`; full API suite re-run green (2798 passed, 11 skipped). V-023/V-024 remain deliberately deferred.

- Seventh pass (V-006 remainder): `scripts/host_watch.sh` is an out-of-stack watchdog installed with ops-watch (cron, every 5 min): it messages Telegram directly when disk or RAM run low, when any Compose service (API, worker, main/reseller bots, db, redis) is down or unhealthy for more than 10 minutes, or when a TLS certificate is close to expiry, so a dead API/Prometheus or a permanently broken main bot can no longer go unnoticed; the installer ends with a loud warning when no alert receiver is configured. The full API suite was run on PostgreSQL for the first time (2811 passed, 1 skipped; `tests/postgres` 12/12 with the migration baseline), closing the open V-031 lane. Closure table: docs/21-ROADMAP-TECHNICAL-DEBT.md.

- Eighth pass (V-022 remainder, V01 V-21/V-22 regressions): the grace-credit sweep now also refuses a receipt whose uploader network (keyed HMAC tag of the IPv4 / IPv6 /64, never the raw address; website sessions only, because a bot session arrives from the bot container) already holds `max_open_per_origin` (default 2) open provisional credits or a revoked one (`origin_open_limit`, `origin_revoked_before`), closing the "fresh account bypasses the per-user guard" gap; admin panel field added. A known duplicate-image verdict now wins over `ocr_pending`, and the receipt tests no longer depend on `tesseract` being installed (conftest forces the OCR engine off).
- Ninth pass (V-023/V-024, no Docker daemon was available to run containers, so only statically verifiable parts were done): Postgres, Redis and both web containers now drop every capability (`cap_drop: [ALL]`, plus only the documented `cap_add` set), refuse privilege gain, and the web containers run with a read-only root and tmpfs for nginx state; the bridge subnet is `MELORIN_SUBNET` (default `172.28.0.0/16`) and the installer picks the first candidate that overlaps no host route and writes the matching `MELORIN_TRUSTED_PROXY_IPS`; a weekly Trivy workflow (`image-scan.yml`) reports fixable HIGH/CRITICAL findings in the pinned base images next to Dependabot's digest bumps. Not done on purpose: swapping nginx for `nginx-unprivileged` (no digest could be resolved offline) and narrowing `env_file: .env` per service (every service validates the full production settings, so it needs a live Compose run). `docker compose up` on a real host is the first test of the cap sets.

### 2026-11-18 — Security / reliability
- Local rate-limit fallback is bounded (monotonic clock, per-key window, sweep, 10,000-key cap) (audit M-04).
- `/health` reports `rate_limit: fail_closed` in staging/production when Redis is down (M-11).

### Payments
- **Breaking (schema):** new `refund_operations` table in the baseline migration; recreate development databases.
- Gateway refunds are a durable three-phase workflow with idempotency, lease and state machine; the gateway is never called
  inside a locked transaction (M-10).
- `refund_recovery_job` finishes interrupted refunds without a second gateway call; unknown gateway outcomes go to
  `manual_review`; manual-card refunds answer `409 REFUND_NOT_SUPPORTED` instead of a 500 (M-03).

### CI / tooling
- Web E2E (Playwright) is a blocking CI job (M-05).
- `npm audit`: runtime dependencies block at `high`, dev tooling at `critical` while picomatch (GHSA-fc5q-39xc-vjpf) has no
  patched release (ADR-R2).
- `scripts/gen_docs.py` fails with an explicit "install the API dependencies" message instead of a bare ImportError (M-02).

### Verification
- PostgreSQL lane incl. real-lock refund concurrency test, Compose stack from an empty DB and `scripts/e2e_smoke.py` pass on a real host (details in docs/06).
- `deploy.yml` diagnoses SSH/secret problems before the deploy step instead of a bare exit 255 (M-09).

### Docs
- ADR-R1 (open business decisions: refund, commission, FX, identity), refund workflow in docs/15, regenerated `docs/STATUS.md`.
