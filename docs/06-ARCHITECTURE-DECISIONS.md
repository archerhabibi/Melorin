# تصمیم‌های معماری / Architecture Decisions

> **وضعیت / Status:** مرجع جاری / Current canonical
> **آخرین بازبینی / Last review:** 2026-11-27
> **فهرست / Index:** [00](00-DOCUMENTATION-INDEX.md)

## بخش فارسی

**هدف:** ثبت تصمیم‌های معماری، دلیل‌ها، پیامدها و تصمیم‌های جایگزین‌شده (superseded). تصمیم جدید و صریح کاربر بر تصمیم قدیمی متعارض اولویت دارد؛ قدیمی با علت ثبت می‌شود نه اینکه بی‌صدا ناپدید شود.

**تصمیم‌های تأییدشدهٔ جاری**
1. **Modular Monolith:** فقط Core مالک PostgreSQL و قواعد کسب‌وکار است؛ مرزها با import-linter (۸ قرارداد) اعمال می‌شوند.
2. **دفترکل append-only** منبع حقیقت مالی است؛ `balance` فقط یک اسقاط قفل‌شده است. ریال ایرانی پیش‌فرض و مبالغ عدد صحیح هستند.
3. **Outbox داخلی** با worker polling؛ آداپترهای Sanaei و PasarGuard یک انترفیس استاندارد دارند.
4. **همهٔ خریدها از Wallet همان Store**؛ درگاه/پرداخت دستی فقط Wallet را شارژ می‌کند. شکست provisioning هرگز بازپرداخت خودکار ندارد.
5. **پنل ادمین:** هشت گروه اصلی حفظ شود؛ دکمه‌های تلگرام در «سیستم و امنیت» با دسترسی `system`؛ تیکت‌ها در «اعلان‌ها، ارتباطات و پشتیبانی» با دامنهٔ بک‌اند مستقل؛ Store Hub و Panel Operations Hub حفظ شده‌اند.
6. **Person-centric:** یک شخص، یک حساب مرکزی، یک کیف پول به ازای هر (Store، Currency) — نگاه به سند 08. اتصال فقط با اثبات مالکیت و رضایت؛ یکپارچه‌سازی خودکار است مگر مانع وجود داشته باشد.
7. **حذف `product_codes` سطح Server:** سازگاری محصول←سرور فقط از Bundle (تست‌های ضدبازگشت در `tests/contracts/test_core_allocation_contract.py`).
8. **مهاجرت‌ها:** یک baseline (`0001_initial_baseline`) به جای ۵۷ مهاجرت قدیمی؛ Git history حفظ می‌شود.
9. **مسیردهی اعلان‌های ادمین (2026-11-27؛ تکمیل‌شدهٔ 2026-11-26):** DM ربات به ادمین فقط برای موارد خیلی مهم (خرابی/گیرکردن پنل، نود، فروش مقصد، Outbox، بکاپ؛ ساخت اکانت ناموفق؛ پرداخت و رسید مشتری که به ادمین نیاز دارد)؛ بقیهٔ اعلان‌های ادمین فقط در Topicهای سوپرگروه (Event Center). یک جدول (`domain/messaging_policy.py`) و یک نقطهٔ ورود (`events.emit_admin_notice`)؛ kindِ ناشناخته فقط گروه است. دامنه فعلاً فقط تلگرام. جزئیات: [16](16-COMMUNICATION-SUPPORT.md).

**تصمیم‌های جایگزین‌شده (Superseded)**
- پیشنهاد گزارش قبلی برای حذف `Account Consolidation`، `WalletTransfer` و `Person.central_user_id` → **رد شد**؛ همه حفظ و تکمیل شدند.
- «تأیید دستی ادمین برای هر انتقال مالی» (`identity_consolidation_auto_approve=False`) → **جایگزین شد** با انتقال خودکار پس از preflight موفق (پیش‌فرض روشن).
- «محصولات مجاز» روی سرور (`product_codes`) → **حذف شد**.
- زنجیرهٔ ۵۷گانهٔ مهاجرت‌ها → جایگزین با baseline.

**تاریخچه:** تصمیم‌های مرحله‌ای r5 تا r23 و T-کدها در «مواد ادغام‌شده» همین سند هستند. تصمیم‌های باز قبل از production: ارائه‌دهندهٔ SMTP/Google OAuth، مرز debt limit، استراتژی نگهداری داده/RPO–RTO و سیاست 2FA.

## English section

**Purpose:** record architecture decisions, their reasons and consequences, and the superseded ones. A new explicit user decision beats an old conflicting one; the old one is recorded with its reason instead of silently disappearing.

**Current confirmed decisions**
1. **Modular monolith:** only Core owns PostgreSQL and business rules; boundaries are enforced by import-linter (8 contracts).
2. **Append-only ledger** is the financial source of truth; `balance` is only a locked projection. Iranian Rial is the default currency and amounts are integers.
3. **Internal outbox** with a polling worker; the Sanaei and PasarGuard adapters share one standard interface.
4. **Every purchase is paid from the Wallet of the same Store**; gateway/manual payments only top up the Wallet. A provisioning failure never auto-refunds.
5. **Admin panel:** the eight main groups stay; Telegram buttons stay in "System & Security" with `system` access; Tickets live in "Notifications, Communication & Support" while the backend domain stays separate; Store Hub and Panel Operations Hub stay.
6. **Person-centric model:** one person, one central account, one wallet per (Store, Currency) — see doc 08. Linking needs proof of ownership and consent; consolidation is automatic unless a blocker exists.
7. **Server-level `product_codes` removed:** product→server compatibility derives only from the Bundle (anti-regression tests in `tests/contracts/test_core_allocation_contract.py`).
8. **Migrations:** one baseline (`0001_initial_baseline`) replaces the 57 old migrations; Git history is kept.
9. **Admin notice routing (2026-11-27, refined 2026-11-26):** the admin's bot DM is only for what is very important (a panel, node, destination, outbox event or backup that is down or stuck; a failed provisioning; a customer's payment or receipt that needs the admin); every other admin notice goes only to a Topic of the supergroup (Event Center). One table (`domain/messaging_policy.py`) and one entry point (`events.emit_admin_notice`); an unknown kind is group-only. Telegram only for now. Details: [16](16-COMMUNICATION-SUPPORT.md).

**Superseded decisions**
- The earlier report's proposal to remove `Account Consolidation`, `WalletTransfer` and `Person.central_user_id` → **rejected**; all are kept and completed.
- "Manual admin approval for every money transfer" (`identity_consolidation_auto_approve=False`) → **replaced** by automatic transfer after a clean preflight (default on).
- Per-server "allowed products" (`product_codes`) → **removed**.
- The 57-step migration chain → replaced by the baseline.

**History:** the r5 to r23 and T-code decisions are in the merged material of this document. Decisions still open before production: SMTP/Google OAuth provider, debt-limit boundary, backup RPO/RTO strategy and the 2FA policy.

## مواد ادغام‌شده / Merged source material

> متن اصلی اسناد قبلی بدون حذف محتوا در این بخش حفظ شده است (هر متن به زبان اصلی خود). / Original text of the previous documents, preserved without dropping content (each in its original language).

### منبع / Source: `06-ARCHITECTURE-DECISIONS.md`

#### Melorin ADR / open decisions

##### Decided in V1
- Modular monolith; only Core owns PostgreSQL and business rules.
- PostgreSQL ledger is append-only source of truth; balance is a locked projection.
- Internal transactional outbox, polling worker in V1; broker remains replaceable.
- Sanaei and PasarGuard adapters implement one standard interface.
- Manual card receipt flow ships; online gateway adapter is optional and disabled until configured.
- Admin can manually review/retry/attach/refund; provisioning failure never auto-refunds.
- Iranian Rial is default currency, amounts are integers in smallest canonical unit.

##### Must be approved before production
- Exact email authentication provider/SMTP and Google OAuth production settings.
- Final debt-limit boundary, reseller wallet funding/adjustment policy, commission debt policy.
- Referral attribution scope (platform vs store).
- JWT/session policy, Celery/ARQ choice, Caddy/Nginx, Sentry and metrics stack.
- S3-compatible storage, RPO/RTO, backup target and restore-test schedule.
- Telegram Event Center group/topic permissions and bot token ownership.
- Admin account bootstrap and mandatory/optional 2FA policy.

Open decisions are runtime-configurable where safe, but are not silently treated as requirements.

##### v1.1 decisions applied (2026-10-09)

_Merged from the former 12-Change-Log-v1.1.md._

تاریخ: 2026-10-09

این نسخه بر اساس پاسخ‌های مالک محصول به سؤالات باز به‌روزرسانی شده است.

###### تصمیم‌های اعمال‌شده
- ارز قابل تنظیم به تفکیک Store.
- Reseller باید از قبل عضو/مشتری Main Store باشد.
- مشتری هر Reseller فقط Wallet همان Store را شارژ می‌کند و مقصد پرداخت متعلق به همان Store است.
- تمام خریدها فقط از Wallet همان Store پرداخت می‌شوند؛ پرداخت خارجی فقط شارژ Wallet است.
- Reseller مجاز به شارژ Wallet مشتریان خودش است.
- کمیسیون/پاداش قابل انتخاب برای هر طرح؛ انتساب بر اساس اولین معرف ثبت‌شده.
- اتصال خودکار هویت‌ها در صورت تطبیق ایمیل تأییدشده؛ تعارض‌ها برای بازبینی دستی گزارش می‌شوند.
- تغییر مالک VPN Account توسط Admin غیرمجاز.
- ARQ + Redis برای کارهای پس‌زمینه.
- RPO <= 24 ساعت و RTO <= 8 ساعت.
- Reseller API و Outgoing Webhook در V1 پیاده‌سازی می‌شوند.
- Coupon V1 با محدوده Store/دامنه مجاز، creator roles، محدودیت مصرف، بازه اعتبار، سقف تخفیف، عدم ترکیب پیش‌فرض و اعتبارسنجی مرکزی Core.
- Debt limit با شرط توقف `balance <= -debt_limit`.

###### موارد باز باقی‌مانده
در سند `21-ROADMAP-TECHNICAL-DEBT.md` ثبت شده‌اند؛ از جمله درگاه پرداخت، Email Auth، روش تمدید، Reverse Proxy، Storage، Session/JWT، Monitoring stack، بازیافت کمیسیون خرج‌شده، تنظیم گروه‌های تلگرام و سیاست‌های تکمیلی ارز و شارژ دستی.

##### T39 / T36 - coverage floors and migration formatting (2026-11-10)
- Money-handling code has its own line-coverage floors enforced by `scripts/check_coverage_floors.py` in CI (domain 92%, wallet 88%, payments 85%, orders 88%, `core/uow.py` 90%), on top of the global 75% net. Measured on 2026-11-10: 97.4 / 93.2 / 91.0 / 93.1 / 100. Raise floors as coverage grows; do not lower one without recording why here.
- `alembic/` is now covered by `ruff format --check` (CI and `make lint`). The 37 migration files were reformatted only; the full non-integration suite (2390 tests, incl. the migration baseline contract) passes unchanged.

##### T16 / T65 - panel families kept, as plug-in adapters (2026-11-10)
- Decision: `sanaei`, `pasarguard` and `upstream_bot` all stay. None is removed; each is a provider adapter declared in `modules/panel_integrations/adapters/providers.py` (`ProviderSpec`: label, transport, features, target kinds, adapter path, contract path).
- Adapter classes and each family's `contract.py` (settings/target validation, capacity label, listing warnings) are imported lazily; `upstream_bot` therefore needs Telethon only when a call is made.
- Core code asks `providers.supports(kind, feature)` / `target_kinds(kind)` instead of comparing `panel.kind` with a string. A new family is one `register_provider(...)` call.
- Guarded by `tests/test_provider_adapters.py` (no concrete family is imported outside the adapter layer, except the PasarGuard wire parsers listed in the test).

##### T-R10 - `reportsLogic.js` stays in admin-web; branch hygiene (2026-11-10)
- Review of `apps/admin-web/src/reportsLogic.js` (194 lines): it only formats numbers (`fmt*`), maps labels, draws donut/heat geometry and derives percentage shares and insight sentences from figures that Core already returned. It never computes balances, prices, fees or ledger values, so it is presentation logic and stays in the UI.
- Rule going forward: if a report needs a *new* monetary figure (a total, margin, balance), Core's reports module must return it as a field; the browser may only format and compare it. Same rule as the quote's `balance_after` / `shortfall` (T-R10).
- Branch hygiene (T-W16): the 19 remote branches fully merged into `main` were deleted on 2026-11-10; every commit remains reachable from `main`. Unmerged branches were kept for the owner to decide.

##### T-R05 / T-R07 / T-R12 / T-R13 / T-R14 / T-R15 - remediation close-out and deferred work (2026-11-10)
- Done: pasarguard test files are named by feature (`admin_api`, `service_db`, `events`, `account_tools`, `capacity`, `bulk_ops`, `ops_governance`, `ops_maturity`, ...) instead of `phaseN`; `test_q02_bot_inquiry` became `test_bot_inquiry`; panel documents live in `docs/panels/`.
- Done: the PostgreSQL lane (`postgres-lane` in `ci.yml`) is a normal required job (no `continue-on-error`); broad `except Exception` handlers are ratcheted by `test_broad_except_exception_count_only_ratchets_down` (ceiling 104, lower it when you narrow one).
- Deferred on purpose, each needs a real Docker host or product input that this remediation did not have:
  - T-R14 backup out of the Worker: moving `backup_job`/`panel_backup_job` into a dedicated ops container changes the compose topology and the restore drill; do it together with a first compose run on a Docker host.
  - T-R13 OpenTelemetry exporter and a CI performance budget: tracing now exists without new dependencies (see "Trace context" below); an exporter needs a collector decision and hash-locked packages. The `load_probe.py` budget needs the full stack.
  - T-R11 remaining: `store-web/App.jsx` still holds the 1,000-line `App` component and the three admin views were split by block, not by feature; keep going one view per PR with the vitest suites as the safety net. Gradual TypeScript is not started.
  - T-W08 ESLint ceilings stay at 13 / 25: each remaining warning is a `react-hooks/exhaustive-deps` case where a blind fix can loop or refetch, so they need a browser check, not a bulk edit.
  - Merging the pasarguard test files into ~6 files: renames are done; physical merging is cosmetic and was left out to keep git history of each suite readable.

##### Trace context (T-G06, 2026-11-10)
- `CorrelationMiddleware` honours an inbound W3C `traceparent` (or creates a trace id), echoes `traceparent` on the response, and every JSON log line carries `trace_id`. `core/http.outbound_client` forwards the same trace id to peers. No SDK, collector or new dependency; `traceparent` is in the CORS allow-list. Tests: `tests/unit/test_tracing.py`.

##### T-R11 first split (2026-11-10)
- `store-web/App.jsx`: static copy, constants, `Logo` and `HeroVisual` moved to `landing.jsx`.
- `admin-web`: `TicketsView` -> `ticketsShared.jsx` + `TicketConversation.jsx`; `PaymentsView` -> `paymentsShared.jsx` + `PaymentParts.jsx`; `ProductsView` -> `productsShared.jsx` + `ProductParts.jsx`. Pure moves: vitest 79 / 215 pass and both builds are unchanged in size.

##### T-R11 close-out: App split + gradual TypeScript (2026-11-10)
- `store-web/App.jsx` 1,084 -> ~545 lines: header, hero, plans, how/why, account banner, footer, mobile nav and the five dialog bodies (`StoreDialogs.jsx`) are components now; state and effects stay in `App` on purpose (no behaviour change, no new hooks).
- Safety net is a real browser, not only jsdom: `e2e/tests/store.purchase.spec.js` (email-code login, quote -> wallet payment -> delivery dialog, insufficient funds, bot handoff, expired handoff, Tg error redirect, mobile menu) was written and passing BEFORE the split and is identical after it (Playwright + Chromium, Core mocked with `page.route`). Run: `cd e2e && npm ci && npx playwright install --with-deps chromium && npx playwright test`. Needs Node >= 20.19 (Vite 7).
- TypeScript is started in `store-web` (strict, `allowJs`, `checkJs: false`): `coreApi.ts`, `storeProgram.ts`, `loyaltyFormat.ts` are typed; `npm run typecheck` is a CI step. Convert one leaf module per PR; do not turn on `checkJs` until the JSX components are typed.
- Source-contract guards (`check_g001_g010.py`, `check_frontend_contracts.py`, `tests/_source.read_store_shell`) read the storefront shell as App.jsx + the split files, so a guard cannot pass by looking at only half the code. First-load budget for store-web raised 272 -> 273 kB for the extra component boundaries, then 273 -> 274 kB after referral/tokens moved into packages/web-kit (measured 273.2 kB).
- Still open: admin-web has no TypeScript yet; `App` still owns session/catalog state (a `useSession` / `useCatalog` hook extraction is the next safe step, now covered by the browser specs).

##### T-R11 step 2: session and catalog hooks (2026-11-10)
- `useCoreFetch` (authenticated fetch + one silent refresh) and `useStoreCatalog` (store, bundles, packages) moved out of `App`; `App.jsx` is ~470 lines.
- The first attempt put the hook calls after a line that already used `hasBot`: lint, vitest (jsdom) and `vite build` all passed, but the real browser showed a white screen (`Cannot access ... before initialization`). The Playwright specs caught it; fixed by calling the hooks before first use. Lesson: for `App` refactors the browser specs are the gate, not vitest.

##### T-R11 finished: store-web fully on TypeScript (2026-11-11)
- All 48 store-web source files are `.ts`/`.tsx` (`allowJs: false`, `strict`, `tsc` 0 errors); `typecheck` is a CI step for both web apps. ESLint now parses `.ts/.tsx` too (typescript-eslint parser) with the same `--max-warnings 0` ceiling, so type migration did not drop hook/a11y linting.
- Honest limit: component props and server payloads that are not yet bound to generated `@melorin/api-client` schemas are typed `Json` / `Rec` (aliases in `src/types.ts`, same markers as admin-web). They are greppable; tighten one view per PR. This is a typed shell, not full type safety.
- Verified in a real browser, not only jsdom: Playwright 10 passed / 2 skipped (the skipped two need a seeded staging stack), vitest 79, `vite build` OK (main bundle ~272 KB, gzip ~85 KB).
- Source-contract guards (api tests, `check_g001_g010.py`, `check_frontend_contracts.py`) were repointed from `.jsx`/`.js` to `.tsx`/`.ts` for BOTH apps; the earlier admin-web migration had left 16 contract tests red because they still read the old names.

##### Architecture overlap review (2026-11-13)
- `vpn` keeps the customer account lifecycle and the adapter/session layer; everything an admin does to a panel lives in `panelops`
  (`panel_admins`, `governance`, `store_usage`, `service_access`, `panel_events_admin`, `bulk`, `subscription_check`, `recreate`, `digest`).
  `vpn` never imports `panelops` (layer contract).
- Reconciliation issue actions have one owner: `panelops/reconciliation_actions.py`. The admin router validates, authorizes and serializes only.
- Payment destination has ONE model: `StorePaymentConfiguration`, for the main store too. The global `card.info` / `gateway.zarinpal` settings and the
  main-store fallback in `payments/service.store_payment_settings` are gone; alembic `0056` converts existing values once (forward-only).
  The admin edits the main store through `GET/PUT /admin/payment-destinations[/{provider}]` (area `payments`); `/admin/settings` refuses the legacy keys.
  A main store with no configuration now answers `PAYMENT_METHOD_DISABLED`, exactly like a reseller store.
- Admin menu: stores, resellers, panel access (panel admins + sub branding) and volume governance are tabs of the single `فروشگاه‌ها` hub (`#/stores?tab=...`).
- Reward stacking is written down in `domain/order_rewards.py`: coupon is already inside `order.total`; referral then loyalty settle from that charged total in a fixed order, refunds reverse loyalty then referral; the worker calls one `_settle_rewards`.
- `domain/order_state.VPN_TRANSITIONS` + `assert_vpn_transition` define the account lifecycle table; every writer goes through `set_vpn_status` (enforced by a contract test).
- Panel read cycle: `panel_health_job` takes the metrics snapshot on the SAME adapter/login as the health check (one session per panel per 2 minutes). `panel_metrics_job` no longer has its own cron (function kept for manual runs).
- Account status writes in provisioning, account_tools, bulk and reconciliation_actions go through `set_vpn_status` (guarded by `VPN_TRANSITIONS`). Renewal/returns/recreate/expiry paths that write status by other means are still to be moved.
- Notification dedup: `domain/notification_dedup.py`. The outbox hands its event id to every handler (`_event_id`); `_notify` dedupes on `event_id + recipient + channel` unless the caller already gave an explicit `dedup_key`. An outbox retry can no longer re-send to a recipient/channel that already got it.
- Guarded status writes now also cover expiry (worker/jobs), revoke (worker/runner) and panel sync (`vpn/sync.apply_remote`). Menu URLs were already stable slugs (`#/orders`, ...); the Persian label stays an internal key. Panel cards link to `#/panel-ops?panel=<id>[&tab=]`, which preselects the panel.
- Telegram: the shared bot core is `tgmain.core` (the former body of `apps/telegram-main/runner.py`). The main runner and the reseller runner are thin entry points over it; the reseller no longer loads the main `runner.py` by file path and its image copies only `tgmain`.
- Operations Center: `GET /admin/dashboard` (previously unused) now carries `attention`, a read-only roll-up of the queues other modules own (failed provisioning, discrepancies, orphans, failed panel events and bulk runs, receipt reviews, pending refunds, identity conflicts, reseller applications, open tickets). Each item names the admin section that resolves it; no remediation logic lives in the aggregate. The dashboard shows it as a card and loads it once instead of recomputing the counts client-side.
- Account status: provisioning's create/extend path now also writes through `set_vpn_status`; renewal, returns and recreate only read the status, their writes already go through guarded paths.
- Cleanup: `domain/referral.py` is folded into `domain/commission.py`, `vpn/bundles.py` became `domain/account_name.py`; dead `DataTable` branches in `AdminSections.tsx` were removed (payments and tickets are routed through `extraRoutes`).
- Panel detail: the panel-scoped tabs of the old panel-ops screen (nodes, console and subscription, live events, capacity and sales, templates, indicators and backup) are tabs of a panel detail drawer opened from the panel card (`#/panels?detail=<id>[&tab=]`). `#/panel-ops` keeps only cross-panel work: discrepancies, unknown panel users and per-store volume-notice levels (with a link to the selected panel's detail).
- Integration boundary: `modules/panel_integrations` (adapters, session, reader, capabilities, targets) is the lowest feature layer in the import-linter contract. `vpn` (customer accounts) and `panelops` (admin actions) depend on it, never the reverse.
- Shared frontend logic: `@melorin/web-kit` now holds `format.js` (digit/err helpers) and `eventCenter.js` (headless Event Center state and Core calls). Admin-web and store-web keep their own markup; the scope (main store vs reseller store) is just the `url` passed in. Backend scope enforcement is unchanged.
- Panel state has one read model: `domain/panel_snapshot.PanelSnapshot` (`snapshot_of(panel)`): health, sellable flag, live reading and freshness. Metrics endpoint and analytics read it instead of picking fields from the row. No new table: the row already stores the single per-panel read cycle's output.
- Account status writes: `tests/contracts/test_vpn_status_writes.py` fails the build on any direct `account.status = ...` outside `set_vpn_status`.
- Messaging policy: `domain/messaging_policy.py` classifies every notification kind (technical vs commercial, severity, audience, channels). Technical alerts never go to customers. It is the contract for the delivery paths; wiring each path to `allowed()` is incremental.
- Bank SMS rules (status labels, form mapping, request body) live in `@melorin/web-kit/bankSms.js` for both apps.
- Telegram DM delivery (`worker/runner._notify`) now asks `messaging_policy.dm_allowed(kind)`: kinds routed only to the Event Center (panel, backup, infra, outbox alerts) are never sent as a DM.
- VPN notices already reach customers only through `_notify` (policy-gated). Event Center keeps its own topic routing (`ADMIN_ONLY_TOPICS`, `ADMIN_COPY_TOPICS`): it never talks to customers, so `messaging_policy.allowed` adds nothing there.
- Broadcast composer logic (draft, confirm, POST, error text, delivery polling) lives in `@melorin/web-kit/broadcast.js`; both apps keep their own markup.
- Referral plan form (parsing, validation, save flow, `unitOf/toInt/percentToBp`) lives in `@melorin/web-kit/referralPlan.js`; `store-web/storeProgram.ts` re-exports the parsers.
- Loyalty club data layer (load program/rewards/summary, revision counter, write helper, default-tier fallback) lives in `@melorin/web-kit/loyaltyClub.js`; the per-card edit forms stay in each app.
- Design tokens: `@melorin/web-kit/tokens.css` holds only values identical in both skins (font stack, settle easing, pill radius, brand navy/gold) and both apps import it, so no pixel changes. The palettes still differ (admin hex variables, store RGB triplets); merging them would restyle both apps and is a product decision, not a refactor.
- Admin sync is event-driven: panel create already pushed the Operator admins at once; reseller-store creation now plans its (panel, store) rows in the same transaction. `panel_admin_sync_job` runs every 15 minutes as retry/fallback (was every minute); "sync now" stays.
- Wording: "admin" had four meanings. The UI now says «تیم مدیریت» (who signs in to Melorin) and «اپراتور پنل فروشگاه» (the PasarGuard operator of a store). Section keys changed with the labels; `SECTION_AREA` and the tests follow.
- Store Hub gained the «اعلان‌ها» tab (per-store low-traffic notice levels, moved out of panel operations; `#/panel-ops?tab=notices` is rewritten by `legacyHash`).
- `@melorin/web-kit` now also holds `PasswordInput` (inline SVG icons, no icon dependency) and the base types (`Rec`, `Json`, `CallFn`, `WithChildren`, `Toast`, `Id`); both apps' `ui.tsx`/`types.ts` re-export them. `@melorin/api-client` is already used by both apps (`getJson`, `publicGet`).
- Store Hub now has eight tabs: stores, reseller profile and bot (the former «نمایندگان» editor), panel access, volume, prices, API, notices, bot bindings. Prices is READ-ONLY (`GET /admin/stores/{id}/reseller-prices`, area catalog): only the reseller sets retail prices. API is the per-store switch (`PUT /admin/reseller-stores/{id}/api`, area resellers); both endpoints had no UI before.
- Still open (needs product input): merging the two palettes (would restyle both apps).
- Browser check: `e2e/tests/admin.storehub.spec.js` (Playwright, Core mocked) opens the Store Hub tabs, flips the API switch, follows the old notices bookmark and visits every admin menu route looking for uncaught page errors. Real-browser evidence for the mocked API only; the full stack is still unrun here.
- Worker jobs are split by domain (T10 1.3): `jobs_backup`, `jobs_panels`, `jobs_accounts`, `jobs_identity`, `jobs_payments`, `jobs_reports`. `worker/jobs.py` (516 lines before) is a 69-line facade that re-exports the 20 job functions for `arq_app` and `backup_main`; no job body changed. Collaborators (`session_factory`, `integrations`, `close_adapter` ...) are patched on the module that owns the job; tests use `tests/_jobs.patch_jobs` / `jobs_source()` for that. Verified with the full backend suite (2655 passed) and `lint-imports` (6 kept).
- Panel notices (health, nodes, settings drift, sell-guard/capacity text builders) moved from `eventcenter/rules.py` to `panelops/panel_notices.py` (T10 1.6). `eventcenter.rules` keeps only outbox-event rules (orders, payments, tickets, failures, backup). The panel module emits to the Event Center `errors` topic; delivery routing stays with the Event Center. Callers: health job, manual health check, drift job.
- Identity verification ownership (T09 1.11): `identity/auto_link` verifies CUSTOMER identity links (docs/23); `reseller/auto_verify`, `recheck`, `auto_approve` and `reseller/identity` verify RESELLER applicants during onboarding. They share domain rules in `domain/`, not code paths, so they stay separate on purpose; merging them would couple two lifecycles.
- Palette merge of admin-web and store-web is explicitly postponed by the owner (2026-11-14).
- Gate on r3 (2026-11-14): lint-imports 6/6 kept, api pytest 2655 passed / 11 skipped, admin-web typecheck+build+vitest 289 passed, store-web 79 passed. Docker stack, bots and payment gateway not run.
- UI-less admin endpoints (T09/T10 inventory, 2026-11-14) now have screens (`tools/connections` had no route, so it was a stale heuristic entry): Store Hub «اعلان‌ها» tab holds `vpn-notice-texts` (per-kind customer wording) and `vpn-digest` (owner daily digest switch; `GET vpn-notices` now also returns `daily_digest` and `has_owner`); new Store Hub «ربات‌ها» tab lists/creates `bot-store-bindings`; the bundles screen warns about `bundle-products/unassigned`; the product drawer has a per-store availability section (`products/{id}/availability`); the order drawer has an attach-account form for orders in provisioning_failed / manual_review (`orders/{id}/attach-account`); the panel detail has an «دسترسی» tab for `store-role-plan` and `service-access` (provision, rotate, keys, store role apply/revert; owner credential is sent once and cleared from the form, panel name must be typed). Vitest covers the four read/write paths; the panel-access writes need a real panel and were not exercised. Docs numbering gaps 12 and 15 are intentional (docs/00-README).

##### 2026-11-14 Admin UI audit follow-up (r5)

- **Sign-in methods (Google / Telegram) moved from «هویت» to «تنظیمات» (tab `#/settings?tab=login`).** The API (`admin/integrations/*`) lives in the owner-only `system` area, while «هویت» is a `customers` screen, so support/manager roles saw a tab that answered 403. The old `#/identity?tab=login` bookmark is rewritten by `legacyHash`.
- **«هویت» now sits in the customers group** (renamed «مشتریان و فروشگاه‌ها»), no longer under «سیستم».
- **Store Hub is the only entry** for resellers, shop panel operators and volume governance: the stand-alone `extraRoutes` entries were removed; `legacyHash` keeps old bookmarks working. `SECTION_AREA` keeps their areas for the hub's tab gating.
- Server stays the authority for RBAC (`PATH_RULES` / `admin_area_guard`); the menu only hides screens.
- Not changed (needs a product decision): `bulk-operations` stays in the `infrastructure` area.
- Deferred: splitting `App.tsx` / `AdminExtra.tsx` and migrating views to `@melorin/api-client` (pure moves, own PRs).
- r5 (phase 2, first step): `AdminExtra.tsx` (750 -> 72 lines) is now only the route registry. Coupons, Settings (+ integrations, sign-in methods, change-password) and the shared table/form primitives moved verbatim to `CouponsView.tsx`, `SettingsView.tsx`, `adminExtraKit.tsx`. No behaviour change.
- r5 (phase 2, second step): `App.tsx` (987 -> ~230 lines) split verbatim into `adminNav.ts` (menu groups + hash routing), `AdminNavigation.tsx`, `AdminShell.tsx` (brand, user menu, mobile nav, clock), `AdminSession.tsx` (`useCore`, downloads/refund helpers) and `Dashboard.tsx`. The G002/G003 and frontend-contract guards now read the sum of these files.
- r5 (phase 4): browser E2E for the role matrix (`e2e/tests/admin.roles.spec.js`): menu per role, identity hub without sign-in tab, Settings sign-in tab (owner only), old bookmarks. It found that a role without access still mounted the screen (and fired its API calls) for one render before App redirected it: `AdminSectionView` now renders nothing for a forbidden section.

- r5 (verification, 2026-11-14): admin-web lint, typecheck, 299 tests (38 files), build and prettier all pass on this branch. Phase 3 (moving views to the typed api-client) is deliberately left for later, per the audit: gradual, endpoint by endpoint, not in this PR. Patch files: `patches/fix-arch-admin-ui-r5-identity-nav.*`.

- r5 (phase 3, first step): `typedClient(base)` in `admin-web/src/api/api.ts` is the typed `@melorin/api-client` on the same transport rules as `authFetch` (in-memory bearer token, one shared refresh on 401). Identity reviews (list/dismiss/reopen) and Payments (list, destinations get/put) now use it; the remaining dynamic-path calls stay on `authFetch` until each endpoint is migrated. Note: the OpenAPI schema renders free-form objects as `Record<string, never>`, so destination bodies are cast once at the call site.
- r5 (phase 4, real stack, 2026-11-14): Docker Compose (postgres, redis, api, worker, store-web, admin-web) built and run from an empty DB through migration 0056; `scripts/e2e_smoke.py` (mock panel) passed all checks (wallet top-up approval, purchase, provisioning, outbox, 401/403, throttling). Finding fixed: refunding a payment whose provider has no automatic refund (manual card) raised an unhandled `NotImplementedError` (HTTP 500); it is now a 409 `REFUND_NOT_SUPPORTED` with the money untouched, with a regression test. Selected API tests (payments, wallet ledger, order money, contracts): 548 passed, 1 skipped; `lint-imports` 8/8. Still NOT run: a real PasarGuard panel, Telegram bots, Caddy/Prometheus/Alertmanager, a live Zarinpal sandbox, the Playwright suite against Compose, and the full API suite.

- r5 (phase 4, real PasarGuard, 2026-11-14): a live PasarGuard panel was registered in the Compose stack with an API key (read-only checks only, no accounts created or changed on the panel). Panel registration, adapter health check and reconciliation all worked: health reported `degraded` because 4 of 8 panel nodes could not be reached from the panel itself (panel-side), reconciliation completed with 0 errors and listed the 2 panel users Melorin does not know as orphans. Not covered: provisioning/renewal/deletion of a real account, node traffic, and `scripts/pasarguard_contract.py diff` (the panel hides its public OpenAPI; export it inside the container as the script documents).

- r5 (phase 4, real PasarGuard lifecycle, 2026-11-14): on a dedicated test panel the full customer flow ran twice end to end: top-up approval -> wallet purchase -> worker provisioning -> the panel user exists with the right group, 1 GB quota and expiry -> admin suspend (panel `disabled`) -> resume (panel `active`) -> subscription rotate -> usage read -> customer return (wallet refunded, panel user deleted). No leftover panel users after either run. The first renewal attempt failed only because the test script sent the wrong field name (`account_id` instead of `vpn_account_id`); with the right field, a renewal order on the real panel completed and moved the panel expiry to now + the package duration (`replace` mode). Returning an account after a renewal is refused by design (`RETURN_RENEWED`). The panel test users were removed afterwards.

- r5 (phase 4, browser): the Playwright suite (`e2e/`, real Chromium, mocked Core API) passed on a clean server: 26 passed, 2 skipped, including the role matrix, every admin menu route and Store Hub deep links. It runs against the Vite preview builds, not against the Compose stack.
- r5 (menu, 2026-11-14): bulk operations stays in the `infrastructure` permission area (it changes accounts on the external panel); the menu label is now «عملیات گروهی روی پنل» so the label matches who may use it. The URL slug `bulk-operations` is unchanged.
- r6 (phase 3, second step, 2026-11-14): Orders actions (retry / manual-review / refund) moved to `typedClient`, one literal path per action so the schema checks each body. The client consumes the response body, so failures read the message from its parsed `error`. Remaining on `authFetch`: Panel Operations and the other views, migrated endpoint by endpoint.
- r6 (phase 3, third step, 2026-11-14): Panel Operations write calls (reconciliation issue action, panel reconcile, orphan ignore) moved to `typedClient`; no new loose Json/Rec types (typing ratchet stays green). Panel Operations reads and the capacity/events tabs stay on `authFetch` for now.
- r6 (phase 3, fourth step, 2026-11-14): Panel Operations reads (panels, reconciliation summary/issues, orphans) go through `getJson` from `@melorin/api-client`; PanelOpsView no longer uses `authFetch`. The capacity and events tabs of the panel drawer still take an `authFetch`-based `call` prop.
- r6 (verification, 2026-11-14, base 0ffcef6): full API suite 2720 passed, 11 skipped (9 min, Python 3.12, locked requirements); lint-imports 8/8 kept; admin-web typecheck, lint, build, prettier and the frontend/G001-G010 guards pass. Still not run in this round: migrations from the previous version, full Compose with the new commits, Playwright against Compose.
- r6 (verification, PostgreSQL, 2026-11-14): on a throwaway postgres:16-alpine, `scripts/migration_smoke.sh` ran from an empty database to the current head (see docs/STATUS.md) and passed; the PostgreSQL lane (`tests/postgres`, via TEST_PG_URL) passed 8/8. Not run: upgrade from a previous-version database, full Compose with the r6 commits, Playwright against Compose.

- r7 (phase 3, fifth step, 2026-11-14): the panel drawer's capacity and live-events tabs no longer take the `authFetch`-based `call` prop. They receive `api` and read through `getJson` and write through `typedClient` (one literal path per action, so the schema checks each body). Same transport rules as before (in-memory bearer token, one shared refresh on 401). Capacity/events tests now mock `fetch`. Still on `authFetch` `call`: nodes, console, templates, observe (phase 5) and access tabs, and the remaining non-panel views; they move endpoint by endpoint.

- r8 (phase 3, sixth step, 2026-11-14): the panel drawer's nodes and observe (metrics, settings drift, lifecycle policy, panel backups) tabs take `api` and use `getJson` / `typedClient` (drift check POST and lifecycle-policy PUT are typed). Still on the `authFetch` `call` prop: console and subscription, templates, access tabs (dynamic paths and error-body handling; migrate with their own tests), plus the non-panel views.

- r9 (phase 3, seventh step, 2026-11-14): the panel drawer's templates tab takes `api`; list reads use `getJson`, and create / link / sync / enable / disable / unlink are typed calls with one literal path each. Still on the `authFetch` `call` prop: console and subscription (family-dependent toggle paths and the LAST_NODE retry) and access tabs, plus the non-panel views.

- r10 (phase 3, eighth step, 2026-11-14): the last panel drawer tabs, console/subscription and access, take `api` and use the typed client (literal paths; the node action and family toggle use the schema's `{action}` / `{family}` path params; the LAST_NODE confirm-and-retry is kept). `PanelDetailTabs` no longer builds an `authFetch` `call`: every tab of the panel drawer is on `getJson` / `typedClient`. Access-tab writes (provision, rotate, store role apply/revert, list keys) need a real panel and were not exercised, only type-checked and covered by the existing tests. Remaining on `authFetch`: the non-panel views (see `grep authFetch apps/admin-web/src`).

- r10 verification (2026-11-14, Python 3.12, locked requirements): full API suite 2720 passed, 11 skipped (9 min); `lint-imports` 8/8 kept.
- r11 (phase 3, ninth step, 2026-11-14): Payments review (approve/reject) and refund are typed `client.post` calls with one literal path each. The receipt image stays on `authFetch` (binary body). The slow `panels-upstream-bot` creation test got a 20 s timeout: it timed out at the 5 s default when the box was loaded, unrelated to the code. Remaining on `authFetch`: receipt review/OCR/duplicate-policy/bank-SMS panels, Settings, products, bundles, tickets, reports and other views.
- r12 (phase 1 + 3, 2026-11-14): (a) Settings gets its own owner-only tab «امنیت دسترسی ادمین» (`#/settings?tab=security`) for the admin IP allowlist: it is a security policy, not an integration, so the first tab is now only SMTP/backup. Same server area (`system`), same endpoint; only the UI placement moved. (b) The last nav group is renamed «سیستم و امنیت» (labels only, section keys and permission areas unchanged). (c) Identity hub: trusted-device summary and the revoke / revoke-account actions use the typed client (literal path per action); list reads stay on `useRows`. Remaining on `authFetch`: see `grep authFetch apps/admin-web/src`.
- r12 verification (2026-11-15, Python 3.12, Node 22, Docker 29): full API suite 2720 passed, 11 skipped; admin tests 301 passed; `lint-imports` 8/8; fresh-DB `migration_smoke.sh` to head passed on PostgreSQL 16; `docker compose up --build` brought every service healthy (run `alembic upgrade head` BEFORE the first start, as `melorin.sh` does; the api logs `relation stores does not exist` otherwise); live `scripts/e2e_smoke.py` against the stack: ALL PASSED; Playwright (store + admin, mocked Core): 26 passed, 2 skipped (need a seeded staging stack). Fix: `ChangeAdminPassword` moved out of `SettingsView.tsx` into its own file, so Settings is a real lazy chunk (Vite warned it was imported both statically and dynamically). Bot, payment-gateway and real-panel flows remain unexercised.

##### 2026-11-15 Pre-release architecture audit follow-up (r13, branch `refactor/audit-pre-release-r12`)

Source: `Melorin_Architecture_Admin_Audit.md` (the project has never been released, so menu and compose structure may change freely; money, security and state machines still need tests).

- **Menu regrouped by the admin's job** (`adminNav.ts`): نمای کلی / فروش و عملیات / مشتریان / فروشگاه‌ها و نمایندگان / کاتالوگ و بازاریابی / زیرساخت و عملیات پنل / اعلان‌ها، ارتباطات و پشتیبانی (پیام همگانی، مرکز رویداد، تیکت‌ها؛ فقط گروه‌بندی UI و بدون ادغام ماژول‌های backend) / سیستم و امنیت. Section keys (Persian labels) and slugs are unchanged except the removed one below, so permissions and deep links keep working.
- **«عملیات گروهی روی پنل» moved to the infrastructure group** (it already used the `infrastructure` permission). Whether support may also run bulk operations stays a product decision: if yes, add a narrow dedicated permission, never the whole `infrastructure` area.
- **«کارهای دستی» has no menu entry any more**: it is the tab «اقدامات تکمیلی» of «درخواست‌های نمایندگی» (`ResellerOnboardingView`, `#/reseller-applications?tab=tasks`). The tab is shown only to roles with the `customers` area (the manual-tasks API rule); the menu badge sums pending applications and open tasks. `legacyHash` rewrites `#/manual-tasks`. The API is untouched.
- **«دکمه‌های تلگرام» moved to «سیستم و امنیت»**: its permission is `system` (owner only), so it now sits with the owner-only settings instead of the communications group where a manager would see a wall of 403s.
- **Compose: one-shot `migrate` service** (`alembic upgrade head`). `api`, `worker` and `backup` wait for `service_completed_successfully`, so a bare `docker compose up -d` on a fresh host cannot start against an empty schema. `check_ops_p0.py` skips `restart: "no"` one-shot jobs in the memory sum (it has exited before the others start) and allows that policy for `migrate` only. `melorin.sh` / `deploy.sh` keep their explicit migration step (idempotent, and deploy needs it for rollback).
- **web-kit has a lockfile**; `check_web_lockfiles.py` covers it and CI runs `npm ci` + `npm audit --omit=dev` there.
- **Typed-client ratchet** (`tests/authfetch-ratchet.test.js`): `authFetch(` call sites may only shrink (budget 2 after three batches: every view now reaches the network through `typedClient` (literal paths) or the single `useCall` hook in `api.ts` (generic paths fed to shared helpers such as `useRows` and the web-kit hooks); the two remaining raw `authFetch` calls are binary downloads (orders.csv, report exports). Migration order from the audit: Settings, Products, Bundles, Tickets, Reports, Store tabs, Resellers.
- **Vulture findings were false positives, now explicit**: `initiator` is the mandatory SQLAlchemy listener argument (renamed `_initiator`); `CursorResult` is named only inside a string `cast`, so it moved under `TYPE_CHECKING`.
- Kept on purpose (audit §4, §7.6): Payments / Wallet, Orders / Provisioning, Identity / Authentication, PanelOps / Panel Integrations, Event Center / Notifications stay separate.
- Still open (own PRs, not done here): move `/admin/reports/summary` and `/timeseries` into the analytics contract and switch `AdminSession.tsx` / `Trend.tsx` first; split `PanelAdminsView`, `kit.tsx`, `UpstreamBotFields`, `TicketConversation`, `ReportsView` as pure moves; widen mypy module by module (orders, identity, reseller, payments); drop `modules/admin/router.py` re-exports once no import uses them; split `panelops` files by capability.

##### r13b - mypy scope widened to orders, identity, reseller (audit 8.5)
- **Decision:** orders, identity and reseller are now inside the mypy gate. 9 files (14 at first; 4 cleaned in r13d via crypto overloads, orders payment in r13e with None-guard tests) that still carry Optional-narrowing errors (61 in total, mostly session.get() results used without a None check, in payment/provisioning/identity-merge paths) sit in an ignore_errors override list.
- **Why a ratchet and not a mass fix:** these are money and provisioning paths; a blind assert or default value could change behaviour. Each file is cleaned together with a test that proves the None case, then removed from the list.
- **Rule:** the list may only shrink. tests/contracts/test_mypy_ratchet.py fails if it grows.

##### r14 - audit follow-up (branch `refactor/audit-pre-release-r14`)
- `modules/admin/router.py` is now only the composition root: the `__getattr__` re-export shim is removed and every test imports from the owning route module.
- Pure moves (no logic change): `PanelAdminsView` -> `panelAdminsShared`, `PanelAdminDrawer`, `PanelRequestDrawer`; `TicketConversation` -> `TicketBubble`, `TicketComposer`; `UpstreamBotFields` -> `UpstreamFlowParts`; `kit.tsx` -> `kitFormat`, `kitDisplay`, `kitFilters`, `kitOverlays` (re-exported from `kit.tsx`).
- Reports vs Overview: the `/admin/reports/summary` calculation moved to `modules/reports/summary.py`; the Overview route only composes it. Paths and payloads are unchanged, because `AdminSession.tsx` and `Trend.tsx` still consume `/summary` and `/timeseries`; retiring them means moving both screens onto the analytics payload first.
- mypy now covers `modules/payments` with no ratchet entries (66 errors fixed). Behaviour changes, all failure paths: `mark_succeeded` / `mark_failed` on an unknown payment and `refund_payment` / callback on a vanished store return a 404 AppError instead of an AttributeError; the gateway callback keeps only string form fields; the receipt upload stores `""` instead of `None` as content type. Tests: `tests/unit/test_payments_service_guards.py`.
- Still open: move `AdminSession.tsx` / `Trend.tsx` to the analytics payload and then retire `/summary` and `/timeseries`; clear the last ratchet file (`orders/provisioning.py`, 14 Optional-narrowing errors on panel/server placement: needs a design decision on what a missing panel means mid-provisioning); a limited support permission for bulk panel operations (product decision).
- r14c: eight of nine ratchet files are clean and out of the list (`MAX_RATCHET` 9 -> 1). Failure-path behaviour only: a dangling identity/link-code user is a 404 `USER_NOT_FOUND` (`identity/service._owner_of`, Google login), `try_auto_merge` returns nothing when a merge result carries no keeper/shell, reseller auto-approval passes `""` for a missing domain/bot key, the DNS TXT check treats a missing `Answer` as no records. Test: `tests/unit/test_identity_dangling_user.py`.

##### r15 - audit follow-up (branch `refactor/audit-r15-impl`)
- `orders/provisioning.py` is typed and the mypy ratchet is empty (`MAX_RATCHET = 0`, no `[[tool.mypy.overrides]]`). Design decision for the open question "what does a missing panel mean mid-provisioning": an order whose account points at a deleted panel or server stops in `provisioning_failed` with `needs_review = true` (a data defect no retry can fix), exactly like the existing renewal-without-template case; it never crashes with `AttributeError` and never guesses a replacement panel.
- Legacy hash aliases are gone (`legacyHash`, `LEGACY` in `infra.tsx`): Melorin has never been released, so no bookmark needs a rewrite. Menu slugs are the only addresses. `infraHref` stays for building deep links.
- Reports own `/admin/reports/*`: `summary`, `timeseries`, `analytics`, `analytics.csv` and `orders.csv` moved from `admin/overview.py` to `modules/reports/admin_router.py` (paths and payloads unchanged, attached to the admin composition root). Overview keeps only the dashboard queue, health and backup status. `/summary` and `/timeseries` are NOT retired: they are the all-time, every-currency dashboard contract, while `/analytics` is one currency over one period, so the analytics payload cannot replace them without losing the multi-currency headline cards. They stay documented here as the dashboard contract of Reports.
- Store hub: the eight tabs are drawn as three captioned groups (profile, operational settings, integrations and access) under the heading «مدیریت فروشگاه‌ها و نمایندگان». Tab ids, permissions and `?tab=` deep links are unchanged.
- Admin Team permission matrix, final: bulk panel operations stay `infrastructure` only; support gets no bulk operation. If support ever needs one, add a narrow dedicated permission, never the whole `infrastructure` area. Telegram buttons stay `system` (owner) and sit in «سیستم و امنیت».
- Remaining `authFetch(` call sites (2) are binary CSV downloads (`reports/orders.csv`, report export), which need the raw `Response` and so cannot go through the JSON typed client; they keep the same transport rules.
- r15 verification (2026-11-15, Ubuntu, Python 3.12, Node 22, PostgreSQL 16 from apt, no Docker): API suite (`-m 'not integration and not concurrency'`) 2726 passed, 1 skipped; `tests/postgres` lane 8 passed against a real PostgreSQL; `alembic upgrade head` from an empty database reached the current head (see docs/STATUS.md) and `alembic check` reported no model drift; `mypy` clean with an empty ratchet; admin-web `tsc`, `eslint`, vitest 303 passed. Downgrade is intentionally blocked (restore from backup). Still NOT run here: Docker Compose, real panels, Telegram bots, backup/restore drill, Playwright; run `make deploy-test` on a Docker host before the first release.
- r15 real-stack evidence (2026-11-15, Docker 29 + Compose 2.40 on the test server): `docker compose build` of all 8 images; a bare `up` ran the one-shot `migrate` to exit 0 on an empty database before api/worker/backup started (audit 8.2 confirmed live); `scripts/e2e_smoke.py` against the real stack: ALL PASSED (wallet top-up, purchase, provisioning via worker, outbox, 401/403, channel mismatch, throttling); Playwright (store + admin, built apps with mocked Core): 24 passed, 2 skipped; real encrypted backup (`backup_secure.sh`) and restore drill (`backup_restore_drill.sh` + `backup_restore_verify.sh`): passed, 76 tables restored.
- **Restore-drill finding, fixed:** `backup_secure.sh` called the `pg_dump` wrapper, which picks client 17 in the image (clients 16 and 17 are installed); that archive could NOT be restored into the PostgreSQL 16 server (`unrecognized configuration parameter "transaction_timeout"`). The script now asks the server for `server_version_num` and runs the matching `/usr/lib/postgresql/<major>/bin/pg_dump`. Guarded by `tests/contracts/test_backup_dump_client_matches_server.py`. Backups already made before this fix by the 17 client must be restored with a 17 server or client.
- Playwright specs for the removed legacy bookmarks were deleted; the store-hub spec now expects three captioned groups with eight tabs.
- Still NOT run: a real PasarGuard panel, Telegram bots against Telegram, Caddy/Prometheus/Alertmanager profile, Zarinpal sandbox.

##### r16 - audit follow-up (branch `refactor/audit-r16-impl`)
- **mypy now gates the whole backend** (`files = ["melorin"]`, no ratchet entries): reports, tickets, notifications, loyalty, webhooks, vpn_accounts, admin, panelops, channels and the panel_integrations adapters joined the earlier packages (audit 8.5). Type-only fixes except the failure paths below.
- Adapter mixins (`pasarguard/*`, `sanaei/*`) declare what their host class provides inside `if TYPE_CHECKING:` blocks (no runtime change). Optional adapter capabilities (`ensure_role`, `list_hosts`, ...) are reached through `optional_ops(adapter)` in `adapters/base.py`, always after a `supports()` gate.
- Failure-path behaviour changes (a missing row used to raise `AttributeError`, now a clean answer): `reconcile_account` returns `missing` for a deleted panel; admin ticket message edit, panel admin password reset, server patch with a vanished panel, reconciliation issue action without an account and reseller approval without a target store answer 404 `NotFound`; the panel webhook for a vanished panel answers 401.
- `panelops/bulk.py` is split: lifecycle and reporting stay in `bulk.py`, the worker side (`claim_next`, `execute`, `run_next`) moved unchanged to `panelops/bulk_runner.py`. The commit ratchet follows (6 + 6 = the old 12).
- Infrastructure menu (audit 5.6): three entries, «پنل‌ها و سرورها», «پایش و سلامت» (was «سلامت زیرساخت») and «عملیات مدیریتی» (one hub, tabs «عملیات پنل» and «عملیات گروهی»; `#/panel-ops?tab=bulk`). The stand-alone bulk entry and its slug `bulk-operations` are gone; the dashboard queue «failed_bulk_operations» now links to `panel-ops`. Permission stays `infrastructure` for all three.

##### r17 - audit verification (branch refactor/audit-r17-impl)
- Re-checked every audit item against the r16 code: sections 5, 6, 7, 8.1-8.3, 8.5 and 9 have nothing left open. Menu regroup, Store hub, migrate compose service, web-kit lockfile, whole-backend mypy, panelops split by capability, no router re-exports, no legacy hash aliases, Reports owning /admin/reports/* are in place and test-guarded.
- Kept on purpose (audit 7.3): /admin/reports/summary and /timeseries are the all-time multi-currency dashboard contract, not duplicates of /analytics.
- Product decisions unchanged from r15: bulk panel operations stay infrastructure-only, Telegram buttons stay system (owner).
- r17 verification (2026-11-15, Ubuntu 24.04, Python 3.12, Node 22): lint-imports 8 contracts kept, ruff check and format clean, mypy clean on 349 files, admin-web eslint clean and vitest 303 passed, API suite (not integration, not concurrency) 2728 passed, 1 skipped after fixing 3 bulk tests that now patch bulk_runner.CHUNK.
- r17 stabilization evidence: tests/postgres lane 8 passed on real PostgreSQL 16; alembic upgrade head from an empty DB reached the current head (see docs/STATUS.md) and alembic check found no drift. Not run here: upgrade from an older DB, real panels, Telegram bots, Playwright, backup restore drill (needs a Docker host).

##### r18 - audit implementation (branch refactor/audit-r18-impl)
- Tickets moved to the menu group «اعلان‌ها، ارتباطات و پشتیبانی» (with broadcasts and the event center). UI grouping only: no backend module is merged. Still 8 groups; role matrix pinned by `nav-role-matrix.test.js`.
- Large backend files split behind unchanged facades (`payments.bank_sms` package, `loyalty.service`, `referral.service`, `reports.analytics`). Public names, worker patch points and API contracts are unchanged. `upstream_bot/adapter.py` is intentionally left whole (ordered bot protocol).
- Dead code removed (unreferenced functions, schemas and admin-web exports). Backend modules are kept.
- admin-web moved to `app/`, `api/`, `features/*` (pure moves). `docs/21-ROADMAP-TECHNICAL-DEBT.md` is the live audit status and debt register; `docs/21-ROADMAP-TECHNICAL-DEBT.md` is historical.

##### r19 - audit leftovers (branch refactor/audit-r19-impl)
- `upstream_bot/adapter.py`: defaults moved to `config.py`, mapping store and chat lock to `state.py` (the test patch point is now `upstream_bot.state`). Flows deliberately stay in one class.
- admin-web: shared kit/ui/charts/theme/types/useDialog moved to `src/shared/` (pure move, imports rewritten, tsc/eslint/vitest green).

##### r20 - audit follow-up (branch refactor/audit-r20-impl)
- admin-web PanelsView: the KPI strip, search/filter/sort toolbar and scope banner moved to PanelsToolbar.tsx (pure move, 638 to 562 lines). No behaviour change.
- Re-verified on a clean checkout: lint-imports 8 kept, ruff clean, mypy clean (371 files), admin-web tsc, eslint and vitest (42 files, 309 tests) green.
- Still open on purpose: remaining 500-600 line admin-web bodies (see docs/21-ROADMAP-TECHNICAL-DEBT.md debt register); rotate the GitHub token that was pasted into chat.

- r20 (2): ServerForm to ServerImport, UpstreamBotFields to UpstreamGuide and UpstreamEditors, TelegramLoginSettings to TelegramLoginParts, infra to InfraChain, ReportsView to ReportsSections (typed ReportModel props). Pure moves; typing ratchet lowered 2031 to 2029; tsc, eslint, vitest 309 and 210 UI contract tests green.

##### r21 - final verification (branch refactor/audit-r21-verified)
- Re-ran on the server from branch r20: lint-imports 8 kept, ruff clean (684 files), mypy clean (371 files), API suite 2728 passed / 1 skipped, admin-web tsc and eslint clean, vitest 309 passed (42 files). No code change; all audit items are implemented (see docs/21-ROADMAP-TECHNICAL-DEBT.md). Not run: real panels, Telegram bots, Playwright, restore drill.

##### Person account linking follow-up

- Re-authentication for sensitive linking changes: password if the account has one, else a single-use e-mail code (purpose identity_reauth, bound to the user id). Accounts with neither keep session proof plus the last-login-method guard: accepted for now because the access token is short-lived and a stronger proof (fresh Google sign-in or bot confirmation) would need a product call.
- Audit 13 and 14 stay as decided in r15/r17: bulk panel operations infrastructure-only, Telegram buttons in the system area.

### منبع / Source: `06-ARCHITECTURE-DECISIONS.md`

#### ADR-R1 (2026-11-18): decisions taken for the open business items of audit M-12

Pre-release defaults, recorded so schema and API match; any of them can change before the first release.

| Topic | Decision |
|---|---|
| Refund | Gateway refund is an asynchronous-safe workflow (`refund_operations`). Providers without a refund API (manual card, destination) answer `REFUND_NOT_SUPPORTED` and park in `manual_review`; the admin compensates through an audited wallet reversal. An unknown gateway outcome is never resent blindly. |
| Commission on refund | Commission already paid out is not clawed back automatically; it is flagged for manual review. |
| Currency / FX | No implicit conversion between stores or currencies (unchanged, see I39). Cross-store transfers stay forbidden until a rate source and accounting document exist. |
| Identity linking | Accounts with the same e-mail are never auto-linked without a verified e-mail proof; linking stays an explicit, audited action. |
| Online gateway V1 | Zarinpal only; sandbox verification is a release blocker (M-08). |


#### ADR-R2 (2026-11-18): npm audit policy while picomatch has no patched release

`npm audit` failed the quality gate on GHSA-fc5q-39xc-vjpf (picomatch ReDoS, <=4.0.7, no fixed version published). It is reachable only through dev tooling (vite, vitest, eslint); runtime dependencies report 0 vulnerabilities. Policy: runtime audit (`--omit=dev`) blocks at `high`; dev-tooling audit blocks at `critical`. Revisit when picomatch publishes a fix (then restore `high` for both).

#### ADR-R3 (2026-11-26): "Melorin" is the platform's name, never a store's

Before this decision the product name and the store name were one string: the installer created the main store as `Melorin Main Store`, the storefront hard-coded «ملورین» in its header, footer, title and login button, and the login-code e-mail and the Zarinpal payment description said "Melorin" no matter whose store the customer was in. A reseller's customers therefore saw the platform's brand, and the main store could not be given its own name.

| Topic | Decision |
|---|---|
| Two identities | **Product identity** = Melorin (software, admin panel, operator documentation, admin invitations, the admin's TOTP issuer). **Store identity** = `Store.name`, chosen by the store's owner; it is the brand a customer sees. Nothing assumes a store is called Melorin (a store may choose that name; it is just not the default). |
| One module | `melorin.core.brand` holds `PRODUCT_NAME`, `DEFAULT_MAIN_STORE_NAME`, the single validation `normalize_store_name` (whitespace collapsed, control characters refused, ZWNJ kept, <= 200) and the lookups used by customer-facing text. |
| Naming the main store | `MELORIN_BOOTSTRAP_MAIN_STORE_NAME` (installer question / `MAIN_STORE_NAME`); empty = the neutral default «فروشگاه اصلی». Only the first bootstrap reads it: a re-run never renames an existing store. Renaming later: `PATCH /admin/stores/main` (audited `store.renamed`; resellers keep `PATCH /admin/resellers/{id}`). The slug `main` is an identifier and never changes. |
| Customer-facing text | The login-code, link-e-mail and re-authentication e-mails are sent in the name of the store whose website the request came through (`site_brand`; it never raises, and falls back to the product name only when no store can be determined). The Zarinpal request description is `<store name> <payment id>`; the store name reaches the adapter through `store_payment_settings` (public, never a secret). |
| Customer 2FA and notices | A customer's authenticator app shows the store they signed in to (`POST /me/2fa/setup`: issuer and label are percent-encoded by `brand.otpauth_url`); the admin panel and a session with no store keep the product name. A worker notice that carries no title is headed by its store's name. |
| Installer | `melorin install --store-name NAME` / `MAIN_STORE_NAME` / the sixth interactive question; the name is cleaned of characters Compose's `.env` syntax would reinterpret and cut on a UTF-8 boundary before it is written. |
| Storefront | `store-web` renders the store's own name (from `GET /stores/by-domain/...` or `/stores/main`) in the header, footer, page title and sign-in text; the static HTML shell is neutral. |
| Not changed | The admin panel keeps the product name: it belongs to the operator of the platform, not to a store. Internal identifiers (`MELORIN_*`, `@melorin/*`, the `melorin_brand_name` panel custom variable) are the project's namespace, not a brand shown to customers. |

#### ADR-R4 (2026-12-22): one pip-audit exception while pillow has no patched release

`pip-audit` failed CI on GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940 (pillow <= 13.0.0, published 2026-12-22, moderate): integer division or modulo in `ImageMath` can crash the process. No fixed release was published that day, and Melorin does not use `ImageMath` (it uses `Image`, `ImageCms` and `ImageOps`). Policy: CI ignores exactly this advisory, for both Python lock files. `tests/contracts/test_dependency_audit_exceptions.py` fails if another advisory is ignored, if `ImageMath` appears in the Python code, or if the locked pillow version changes; remove the exception with the upgrade.

#### Melorin Change Log

Every change to the project (by anyone: owner, Claude, contractors) is recorded here,
newest first. Git history keeps the exact diff; this file keeps the *why*.

##### It fills itself - nobody has to remember

| Layer | What records the change | Who it covers |
|---|---|---|
| Code (this file) | `.github/workflows/changelog.yml` runs `scripts/changelog_auto.py` on **every push to `main`** and commits an entry for each commit that has none | anyone who pushes, aware of this log or not |
| Server (`var/ops-log.md`) | `scripts/ops_watch.sh` (cron, every 5 min) records new deployed commit, `.env` key changes (names only), hand-edited files, container restarts/crashes | anyone who touches the server |
| Server, deploys | `deploy.yml` writes success/failure with the commit | automatic deploys |
| Server, manual notes | `scripts/ops_log.sh` | people who want to add the *reason* |

Auto entries are honest: fields the author did not supply say "_not provided by the author_".
To make an entry complete without editing this file, put single-line trailers in the commit message
(`make setup-git` enables a template): `Area:`, `Before:`, `Problem:`, `Action:`, `After:`.
A commit that edits this file itself is considered already documented and is skipped.
Commits containing `[skip changelog]` and the bot's own commits are skipped.
If `main` is protected, allow `github-actions[bot]` to bypass so the bot can push the log.

> Entries before 2026-11-09 were archived (T-R12) and live in git tag `changelog-archive-2026-11-09` (`git show changelog-archive-2026-11-09:docs/06-ARCHITECTURE-DECISIONS.md`), per DOCUMENTATION-POLICY.

##### 2026-11-18 - Verification on a real host (PostgreSQL 16, Redis 7, Docker Compose) and deploy diagnostics
- **Area:** tests / ci / ops evidence
- **Evidence (Ubuntu 24.04, 2 vCPU / 4 GB, branch `fix/report-implementation`):** `tests/postgres` 12 passed (including `test_migration_baseline` with `TEST_PG_ADMIN_URL`, and the new `test_refund_concurrency_postgres`: 5 parallel refunds -> 1 gateway call, 1 ledger reversal, the rest `REFUND_IN_PROGRESS`); `docker compose build` of all images; stack `postgres redis migrate api worker store_web admin_web` healthy from an empty database (`0001_initial_baseline`); `scripts/e2e_smoke.py` ALL PASSED (login with TOTP, catalog, top-up approval, purchase, provisioning with the mock panel, RBAC 401/403, channel mismatch, throttling, outbox drained); `load_probe` 30 workers x 20 s on `/health/ready` + `/api/v1/catalog`: 74 rps, p95 984 ms, error rate 0 (1 shared vCPU, includes the proxy-less API only).
- **Deploy (audit M-09):** exit code 255 is ssh's connection-level failure. `deploy.yml` now checks the four secrets and SSH reachability first (`BatchMode`, `ConnectTimeout`) and names the cause (missing secret, wrong key, host key mismatch, unreachable host). The actual cause of run 128 still has to be read from that run's log.
- **Not done:** real provider sandboxes (Sanaei, PasarGuard, Telegram, Zarinpal, S3) need credentials; the Telegram services were not started (no tokens).

##### 2026-11-18 - CI: npm audit policy split (runtime high, dev critical)
- **Area:** ci / docs
- **Before:** `npm audit --include=dev --audit-level=high` failed on an unpatchable dev-only advisory (picomatch).
- **Action:** runtime deps still block at `high`; dev tooling blocks at `critical` (ADR-R2). Gate script and both CI jobs updated.
- **After:** quality gate no longer red for a vulnerability that cannot be fixed and is not shipped.

##### 2026-11-18 - Report remediation: durable refunds, bounded rate limiter, blocking E2E
- **Area:** api / db / ci / docs
- **Before:** `refund_payment` called the gateway while the payment row lock and DB transaction were open; the dev rate-limit fallback never evicted keys; `/health` said `local_degraded` in production while the limiter fails closed; `web-e2e` had `continue-on-error`.
- **Problem:** deep technical audit M-04, M-05, M-10, M-11 (and M-03: manual-card refunds raised `NotImplementedError`).
- **Action:** new `refund_operations` table (state machine pending/processing/succeeded/failed/manual_review, unique idempotency key, lease, attempts); refund = claim (commit) -> gateway without locks -> persist gateway ref -> ledger reversal once; `refund_recovery_job` finishes crashed refunds without a second gateway call and parks unknown outcomes in manual_review; local limiter counters use a monotonic clock, per-key windows, a sweep and a 10,000-key cap; health reports `fail_closed`; E2E job is blocking (not verified locally: no Chromium download in the audit sandbox).
- **After:** a gateway/DB crash can no longer leave an unrecoverable refund; no blind resend. Schema baseline changed (1 new table, 82 total): rebuild dev databases from the baseline.

##### 2026-11-15 - Audit leftovers: whole-backend mypy, bulk split, infrastructure hub
- **Area:** api / admin-web / typing / docs
- **Before:** mypy gated 10 packages (about 235 errors elsewhere), `panelops/bulk.py` held lifecycle and worker in 690 lines, infrastructure had four menu entries with bulk runs apart from panel operations.
- **Problem:** the architecture audit (5.6, 8.4, 8.5) asked for staged typing, smaller files and one operations screen.
- **Action:** every remaining error fixed (annotations, host stubs for adapter mixins, `optional_ops`, guards that answer 404 instead of crashing); `bulk_runner.py` split off; menu is now «پنل‌ها و سرورها» / «پایش و سلامت» / «عملیات مدیریتی» (tabs ops + bulk). Decision: `docs/06-ARCHITECTURE-DECISIONS.md` (r16).
- **After:** `mypy` clean on the whole package; API behaviour unchanged except clean 404/401 answers on vanished-row paths.

##### 2026-11-15 - Pre-release audit: menu regroup, migrate service, web-kit lockfile
- **Area:** admin-web / compose / ci / docs
- **Before:** bulk panel operations sat under sales operations, manual tasks and Telegram buttons had menus that did not match their owner or permission, compose could start API/worker before the schema existed, web-kit had no lockfile.
- **Problem:** confusing admin menu and a fragile first start on a clean server, found by the architecture audit.
- **Action:** menu regrouped by job; manual tasks became the tab "اقدامات تکمیلی" of reseller applications; Telegram buttons moved to system settings; one-shot `migrate` compose service gating api/worker/backup; web-kit lockfile + CI audit; authFetch ratchet; two vulture false positives made explicit. Details: `docs/06-ARCHITECTURE-DECISIONS.md` (r13).
- **After:** fresh `docker compose up -d` migrates first; the menu mirrors the permission model. API behaviour is unchanged.

##### 2026-11-12 - Admin team: invite admins with roles to the web panel
- **Area:** api / admin-web / identity / docs
- **Before:** every admin-panel user was all-powerful and the only way to add one was the CLI bootstrap; there was no role, no invitation and no way to take access away.
- **Problem:** the owner could not give an accountant, a support agent or a viewer their own login without handing over everything.
- **Action:** roles (owner, manager, finance, support, viewer) over permission areas enforced server-side by a path->area table (`domain/admin_access.py`, unknown paths owner-only, empty role = no access); one-time hashed invite links (72h) where the invitee sets their own password and authenticator (`/auth/admin-invite/*`); owner screen "مدیران سامانه" (invite, change role, suspend, reset access, revoke sessions, remove) and "حساب من" for everyone; self-protection and last-owner protection; migration `0055_admin_team` back-fills existing admins as owner. Design: `docs/09-ADMIN-UI-ARCHITECTURE.md`.
- **After:** the owner can add admins from the panel with least-privilege roles; every denial is audited; existing admins keep full access.

##### 2026-11-12 - Persian Telegram alerts; first backup at install
- **Area:** infra / scripts / ops
- **Before:** Telegram alerts were Alertmanager's default English dump (labels, annotations, an internal Prometheus "Source:" link), and the critical `MelorinBackupStale` alert fired about 10 minutes after every install (no backup exists until the 02:00 UTC schedule), then "resolved" by itself.
- **Problem:** hard to read for an Iranian operator; a false critical alarm on every fresh install.
- **Action:** every rule in `infra/alerts.yml` has `summary_fa` and `hint_fa`; `alertmanager-entrypoint.sh` renders a Persian message template (severity, what happened, panel/server/job, hint, start/end in Iran time, no internal link; English summary is the fallback); `post_install.sh` takes the first backup immediately.
- **After:** one readable Persian message per alert group; no false backup alarm after install.

##### 2026-11-12 - HTTPS did not come up after repeated installs (Let's Encrypt rate limit); Redis overcommit
- **Area:** infra / scripts / ops
- **Before:** after several installs of the same domains the post-install check printed "did not answer 200 (got '000')" with no explanation, and the sites had no certificate.
- **Problem:** `melorin uninstall` ran `compose down -v`, which also deleted the `caddy_data` volume (certificates + ACME account), so every reinstall requested new certificates; Let's Encrypt allows 5 per exact hostname set per 7 days (HTTP 429, retry-after shown in the Caddy log). Caddy had no ACME e-mail, so its ZeroSSL fallback never registered. Redis warned that `vm.overcommit_memory` is 0.
- **Action:** Caddyfile sets `email` (from the admin e-mail, passed as `MELORIN_ACME_EMAIL`); uninstall now keeps the certificate volumes; `post_install.sh` explains why HTTPS fails (rate limit with retry time / port 80 unreachable / other issuance error), waits 60 s instead of 30 s, and sets `vm.overcommit_memory=1` persistently.
- **After:** a reinstall reuses the stored certificate. ZeroSSL refuses `.ir` hostnames, so for `.ir` the only CA is Let's Encrypt and an already exhausted limit can only be waited out.

##### 2026-11-11 - Installer wires the Telegram alert receiver; container logs are rotated
- **Area:** scripts / ops / docs
- **Before:** `install_server.sh` never set `ALERT_TELEGRAM_BOT_TOKEN` / `ALERT_TELEGRAM_CHAT_ID`; no service had a log-rotation policy.
- **Problem:** found on a clean-server install (T05/T06): Alertmanager started with "no alert receiver configured", so every Prometheus alert was dropped even though the bot token and the admin's Telegram ID had been given to the installer. Docker's default `json-file` driver never rotates, so logs could slowly fill the disk.
- **Action:** when both bot token and admin ID are supplied the installer now sets the two `ALERT_TELEGRAM_*` keys; `melorin` menu 1 (bot token) and 5 (admin ID) keep them in sync unless a separate alert bot was configured. `docker-compose.yml` gets an `x-logging` anchor (`json-file`, 10m x 3) on all 12 services. Reports: `docs/T05..T08`.
- **After:** verified live: Alertmanager loaded the receiver without the warning and delivered a test alert to the admin's Telegram (`alertmanager_notifications_total{integration="telegram"}` = 1, all failure counters 0); `docker compose config` valid, `scripts/check_ops_p0.py` green; all 12 containers healthy after recreation with `max-size=10m, max-file=3`.

##### 2026-11-09 - Panel backup verification works against a newer panel PostgreSQL
- **Area:** scripts / docs / ops
- **Before:** `scripts/verify_panel_backup.sh` always called the host's `pg_restore`.
- **Problem:** found live on the test host: the panel database is PostgreSQL 17, Ubuntu 24.04 ships `pg_restore` 16, so the check of a perfectly good archive failed with `unsupported version (1.16) in file header`.
- **Action:** optional `PG_RESTORE` (a command, e.g. `docker exec -i pasarguard-timescaledb-1 pg_restore`); the dump is read from stdin; a failure prints pg_restore's message plus a hint. Default behaviour is unchanged. RUNBOOK step 6 documents it.
- **After:** the latest real archive verified on the test host: checksum OK, age decrypt OK, 330 database objects, 9 data entries (certs included). Prometheus checked live after the `nobody` chown: target `up`, 4 rule groups / 21 rules, `melorin_panel_nodes` returns data.

##### 2026-11-09 - PG-12: the store role name is the admin's choice; PG-05 proven on the live panel
- **Area:** api / tests / docs / ops
- **Before:** the store role was the fixed name `melorin-store`; `applied_role()` only recognised that exact name. PG-05 provision/rotate had never been run against a real panel.
- **Problem:** a store (or another deployment) may need its own role name; and "verified on fakes" is not "verified live".
- **Action:** `store_role.normalize_role_name` (default `melorin-store`; 2-32 chars `a-z 0-9 - _`; `owner`, `administrator`, `operator`, `melorin-service` refused, validated BEFORE any panel call). `apply {role_name}` creates that role and records `panel.config.admin_role` + `admin_role_managed`; `plan?role_name=` previews it; `revert` clears both. Admin-web/API client regenerated (`StoreRoleIn.role_name`). Live on the test panel (5.6.0): `rotate` run with a temporary owner key (created and deleted by the operator, never stored) - new service key verified as `melorin-service` before the switch, old key deleted, a stray service key left by an earlier attempt found and removed, panel health read with the new key.
- **After:** 127 tests of the affected area green (SQLite lane, run from the source tree); `gen_docs --check` clean; api-client typecheck + tests green.

##### 2026-11-09 - Live proof on the test panel: three bugs only a real panel showed, branding verified end to end, panel backup complete
- **Area:** api / tests / docs / ops
- **Before:** PG-05, the `melorin-store` role, branding and the panel backup were verified on fakes only; the docs said "existing admins change on their next sync" and "unverified: how `custom_variables` reach the page".
- **Problem:** (1) `sync_all` only re-pushes unfinished rows and `ensure_admin` never sent `role_id`, so an admin that already existed never got the new role; (2) the service role lacked `admin_roles.read_simple` (403 on the role lookup); (3) rotate sent `token_urlsafe(32)` as the service admin's password, which the panel's password rule refuses when it has no special character (422, random); (4) the backup could not read the panel's `privkey.pem` (root, 0600) as the worker's non-root user.
- **Action:** `ensure_admin` moves an existing admin to the wanted role (never an owner); `store_role.apply/revert` flag the panel's admin rows for the next sync; `admin_roles.read_simple` added to the single capability table; service admin password built with `generate_password()`; ACL for uid 10001 on the panel cert directory (operator step, RUNBOOK). Live results: `ml_main` now holds `melorin-store` on the panel; rotate works repeatedly; branding applied for a test store -> a test user's subscription page shows brand name, support link and logo (so `user.admin.custom_variables` is the right path; the template needed no change); then reverted and the test user deleted. Panel backup now holds database + certs + templates (195 KB) and `verify_panel_backup.sh` passed (330 DB objects, 9 data entries).
- **After:** affected tests green (new: role move, owner untouched, password rule, flagged rows); ruff clean; temporary owner keys created for the proof were deleted; the old owner key `bot` is still active on the panel (revoke it there).

##### 2026-11-09 - Mediator rework: verification pass (layering contract, near-expiry warning, formatting)
- **Area:** api / worker / tests / docs
- **Before:** `import-linter` reported the layers contract BROKEN on this branch (`vpn.manual_assign` imported `catalog.service`); `near_expiry_job` warned from Melorin's sold expiry alone, so an `on_hold` account (clock not started) or an account renewed on the panel could get a wrong "ends soon" notice; four PG-12 files were not `ruff format`-clean.
- **Problem:** the sold expiry is Melorin's entitlement, not the panel's "now"; a warning is a statement about "now".
- **Action:** `product_snapshot` moved to `domain/product_snapshot.py` (pure; `catalog` and `vpn` both use it, 6/6 contracts kept). `near_expiry_job` now nominates candidates from the sold expiry and sends only after a live read says the panel agrees (not `on_hold`, panel expiry inside the window); a panel that does not answer sends nothing and leaves the flag unset so the next run retries; accounts without a panel keep the sold expiry. New test `test_near_expiry_warning_is_sent_only_when_the_panel_agrees`. Formatting fixed.
- **After:** verified on this branch: backend suite 2319 passed / 10 skipped; mediator, live-view, manual-assign, connections and PostgreSQL concurrency tests also green on PostgreSQL 16; `alembic upgrade tip` -> `downgrade 0050` -> `upgrade head` -> `alembic check` clean; `ruff check`/`format` clean; admin-web 212 and store-web 76 vitest tests pass, both lint (0 errors) and admin-web build pass.

##### 2026-11-09 - PG-12: vetted base subscription template that reads the `melorin_*` variables
- **Area:** infra / docs / tests
- **Before:** branding values were written into the store admin's `custom_variables`, but nothing in the repo could display them.
- **Problem:** without an installed page template the "apply to panel" step changes nothing a customer sees. PasarGuard's docs say the subscription page is built from the admin's `sub_template` or the default template (Jinja) but do not say how `custom_variables` reach a template.
- **Action:** `infra/sub-template/index.html`: one fixed, operator-installed page (no script, no external request, CSP `default-src 'none'`, every value escaped with `|e`, only https/tg links and https logo accepted, neutral page when variables are absent). It tries `admin.custom_variables` and `custom_variables`. Melorin still never writes `sub_template` or HTML. `tests/test_sub_template.py` renders it with an escaping-off Jinja environment (worst case).
- **After:** 5 new tests pass. STILL UNVERIFIED on a live panel: under which name the panel exposes `custom_variables` to the template; the first apply on a test store must confirm it, and the template line that reads them must be adjusted if not.

##### 2026-11-09 - PG-12: screens for store usage report and subscription branding (store-web, admin-web)
- **Area:** store-web / admin-web / tests
- **Before:** the usage-report API (`/reseller/usage-report`), the branding fields API (`/reseller/sub-branding`) and the admin apply/revert API existed, but no web screen used them; only the reseller bot showed the usage report.
- **Problem:** a store owner on the site could not see usage or set the subscription-page brand, and the admin had no button for the audited "apply to panel" step.
- **Action:** store-web: new tab "گزارش مصرف" (`ResellerUsage.jsx`: live summary, 5 top consumers, "temporarily unavailable" and no numbers when the panel does not answer, never IP/links) and a branding form under "ادمین پنل" (`ResellerSubBranding.jsx`: name, support link, logo; saves only changed fields, nothing is sent to a panel). admin-web: `SubBrandingCard.jsx` in the panel-admin drawer (shows wanted vs on-panel, apply/remove only after typing the panel name, disabled while the panel is unreachable). No backend change.
- **After:** 4 new store-web tests (76 total) and 3 new admin-web tests (212 total) pass; the 26 backend tests of both features pass. The panel's page template reading `melorin_*` variables is still unverified on a live panel (PasarGuard docs do not describe it).

##### Entry template

```
### YYYY-MM-DD HH:MM UTC - <who> - <area>
- **Before:** state/behaviour before the change
- **Problem:** the bug, error or missing piece (with error text / evidence)
- **Action:** what was changed to fix it (files, commands)
- **After:** verified result (tests run, health check, screenshot)
- **Ref:** commit hash / PR
```

Never write secrets (tokens, passwords, keys, `.env` values) in this file.

---

<!-- AUTO-ENTRIES-BELOW (newest first) -->

### 2026-12-31 11:16 UTC - melorin-dev-bot - other, api, shared  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** chore(release): version 0.7.0 - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claude.ai/code/session_018Uu2G3NCyHje6B4Mhx7e5i
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `CHANGELOG.md`, `README.fa.md`, `README.md`, `apps/api/pyproject.toml`, `packages/api-client/openapi.json`
- **Ref:** `759e1bb`

### 2026-12-31 10:00 UTC - melorin-dev-bot - other  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** docs(changelog): a reseller's website and bot management are off until the main administrator switches them on - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claude.ai/code/session_01Gwg3V1S1jKMzUG6EDjVcMf
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `CHANGELOG.md`
- **Ref:** `fa73a36`

### 2026-12-31 09:55 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(notifications): no management button to a reseller while the store bot does not manage the store - A waiting receipt, return or ticket still reaches the reseller. While the platform switch is off it carries no button the store bot would refuse, and says to use the reseller panel on the website.…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (8):** `apps/api/melorin/core/deps.py`, `apps/api/melorin/core/settings_store.py`, `apps/api/melorin/modules/eventcenter/rules.py`, `apps/api/melorin/modules/orders/service/account_return.py`, `apps/api/melorin/modules/tickets/store_desk.py`, `apps/api/tests/http/test_reseller_tickets_http.py`, `apps/api/tests/service/test_admin_notice_routing.py`, `apps/api/tests/service/test_reseller_refund.py`
- **Ref:** `34c4e75`

### 2026-12-31 09:50 UTC - melorin-dev-bot - admin-web, api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(reseller): a domain no longer switches a reseller's website on; only the main administrator does - The reseller web store is off by default. Registering the first domain used to turn it on by itself, and any admin role that may edit resellers could change the switch. Now the switch changes only…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (6):** `apps/admin-web/src/features/stores/ResellerParts.tsx`, `apps/admin-web/src/help/content/stores.ts`, `apps/api/melorin/modules/admin/resellers.py`, `apps/api/melorin/modules/reseller/onboarding.py`, `apps/api/tests/contracts/test_reseller_website.py`, `docs/engineering/DECISIONS.md`
- **Ref:** `cfc2bca`

### 2026-12-31 09:44 UTC - melorin-dev-bot - admin-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(admin-web): the store-management switch for reseller bots, on the resellers screen - Off until the main administrator turns it on. Hidden for roles that may not read system settings, and a failed load is not shown as "off". Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Sessi…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (4):** `apps/admin-web/src/features/stores/BotManagementSwitch.tsx`, `apps/admin-web/src/features/stores/ResellersView.tsx`, `apps/admin-web/src/help/content/stores.ts`, `apps/admin-web/tests/bot-management-switch.test.jsx`
- **Ref:** `d5c41f7`

### 2026-12-31 09:11 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(reseller-bot): without the platform switch there is no store management, and the bot says why - No «🏪» button and no management commands; an old keyboard, a typed command or a saved button gets Core's explanation. Switching it on is picked up at the next message; off removes the button within …
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/telegram-reseller/tests/test_bot_management_switch.py`, `apps/telegram-reseller/tgreseller/bot.py`
- **Ref:** `2b37247`

### 2026-12-31 09:10 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(reseller): a platform switch, off by default, for managing a store from its own bot - reseller.bot_management_enabled (system setting; only the owner admin role may change it). Core refuses every owner-plane request of a store-bot session while it is off, so hiding a button is not the guard. T…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (4):** `apps/api/melorin/core/deps.py`, `apps/api/melorin/core/settings_store.py`, `apps/api/melorin/modules/admin/settings.py`, `apps/api/tests/unit/test_reseller_bot_management_switch.py`
- **Ref:** `7169b92`

### 2026-12-31 08:19 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** docs(store): the public store settings, where each is stored and where it shows - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claude.ai/code/session_01Seff8LNaG5saov6vgyfyhd
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `docs/13-CATALOG-STORE-RESELLER.md`
- **Ref:** `b374631`

### 2026-12-31 08:18 UTC - melorin-dev-bot - store-web, bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(reseller-bot): without a welcome text the bot introduces the store like its website - /start falls back to the store's headline and introduction; an own welcome text still wins and a store that set nothing reads as before. The reseller form says which settings the bot shows. Co-Authored-By: Cl…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/store-web/src/reseller/ResellerSettings.tsx`, `apps/telegram-reseller/tests/test_store_settings.py`, `apps/telegram-reseller/tgreseller/bot.py`
- **Ref:** `9887c5e`

### 2026-12-31 08:16 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(reseller-bot): support shows the store's contact and support link - The website's footer already showed them; the store bot only showed the support text. A link Telegram does not accept as a button is sent as text, and tg:// links are URL buttons instead of callback data. Co-Authored-By: Claud…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/telegram-main/tgmain/ui.py`, `apps/telegram-reseller/tests/test_store_settings.py`, `apps/telegram-reseller/tgreseller/bot.py`
- **Ref:** `d94825d`

### 2026-12-31 07:50 UTC - melorin-dev-bot - store-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(store-web): the website shows the store's own settings - Headline and introduction on the home page, the main colour on primary buttons (with readable black or white text), support text, contact and support link in the footer, and the store's own terms in the FAQ (the same text its bot shows).…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (9):** `apps/store-web/src/App.tsx`, `apps/store-web/src/HeroSection.tsx`, `apps/store-web/src/InfoSections.tsx`, `apps/store-web/src/Reseller.tsx`, `apps/store-web/src/SiteFooter.tsx`, `apps/store-web/src/reseller/ResellerSettings.tsx`, `apps/store-web/src/storeBrand.tsx`, `apps/store-web/src/useStoreCatalog.ts` (+1 more)
- **Ref:** `cbac452`

### 2026-12-31 07:47 UTC - melorin-dev-bot - api, tests, store-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(branding): typed, validated public store settings; a save changes only what was sent - stores.branding now has five explicit settings (primary_color, support_url, contact, headline, intro). The patch refuses unknown keys, keeps unsent settings and the internal subscription records, and public …
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (14):** `apps/api/melorin/domain/store_branding.py`, `apps/api/melorin/modules/catalog/branding.py`, `apps/api/melorin/modules/catalog/router.py`, `apps/api/melorin/modules/catalog/schemas.py`, `apps/api/melorin/modules/reseller/routes/store_profile.py`, `apps/api/melorin/modules/reseller/schemas.py`, `apps/api/tests/http/test_reseller_routes_http.py`, `apps/api/tests/http/test_store_logo_http.py` (+6 more)
- **Ref:** `667859e`

### 2026-12-31 06:44 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(catalog): public store answers no longer carry the internal branding records - stores.branding also holds "sub" and "sub_applied" (which panel was written, when, with what digest); the public store routes returned the whole column. Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claud…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/api/melorin/domain/store_branding.py`, `apps/api/melorin/modules/catalog/router.py`, `apps/api/tests/http/test_reseller_routes_http.py`
- **Ref:** `bd5eca2`

### 2026-12-31 06:28 UTC - melorin-dev-bot - tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** test(tickets): a removed reseller account and another store's pictures are refused - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claude.ai/code/session_01QDobfCtUcsh1TrEDhA14i2
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `apps/api/tests/http/test_reseller_tickets_http.py`
- **Ref:** `2052294`

### 2026-12-31 06:27 UTC - melorin-dev-bot - store-web, bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(reseller): the reseller sees a ticket's priority in the web panel and the store bot - The customer and the platform could see that a ticket was flagged important; the reseller, who answers it, could not. Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claude.ai…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `apps/store-web/src/dashboard/DashboardTickets.tsx`, `apps/store-web/src/reseller/ResellerTickets.tsx`, `apps/store-web/tests/reseller-tickets.test.jsx`, `apps/telegram-reseller/tests/test_owner_tickets.py`, `apps/telegram-reseller/tgreseller/tickets.py`
- **Ref:** `68a6165`

### 2026-12-31 06:26 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(telegram): a ticket thread full of links still fits in one Telegram message - Each shown message was cut to 600 raw characters and escaped afterwards, so "&", "<" and ">" could push the screen past Telegram's limit; the cut could then drop the newest message or split an entity. The thread now u…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/telegram-main/tests/test_ticket_pictures.py`, `apps/telegram-main/tgmain/handlers/tickets.py`
- **Ref:** `ed939ba`

### 2026-12-31 06:26 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(notifications): the main bot is not given buttons only the store bot answers - When a reseller cannot be reached through the store's own bot, the notice is sent by the main bot. Its inline buttons (open ticket, waiting payments, returns) use callbacks that only the reseller bot handles, so they…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/api/melorin/worker/runner.py`, `apps/api/tests/service/test_worker_runner_db.py`
- **Ref:** `8afa884`

### 2026-12-31 05:57 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** docs(tickets): who owns a reseller store's ticket and what each account may do - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claude.ai/code/session_01TJkVJMKaBT5ZxJ8joRjEGx
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `docs/16-COMMUNICATION-SUPPORT.md`
- **Ref:** `59874a1`

### 2026-12-31 05:56 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(telegram): a support picture Telegram refuses as a photo reaches the customer as a file - A tall or very large picture in a ticket (now also the reseller's) made sendPhoto fail and the handler stop. The customer's bot now does what the reseller's desk does: send it as a file, say so when neithe…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (4):** `apps/telegram-main/tests/test_ticket_pictures.py`, `apps/telegram-main/tgmain/handlers/tickets.py`, `apps/telegram-main/tgmain/ui.py`, `apps/telegram-reseller/tgreseller/tickets.py`
- **Ref:** `0384cbe`

### 2026-12-31 05:55 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(tickets): a platform administrator's ticket is not announced to the reseller's group - The reseller's desk already hides a ticket that a platform administrator's account filed in his store, but the Event Center still posted its number and subject to the reseller's Telegram group. It now goes to…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `apps/api/melorin/core/store_team.py`, `apps/api/melorin/modules/eventcenter/rules.py`, `apps/api/melorin/modules/tickets/queries.py`, `apps/api/tests/http/test_reseller_tickets_http.py`, `apps/api/tests/service/test_event_center.py`
- **Ref:** `7d71f3f`

### 2026-12-31 05:18 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(tickets): an admin session needs the support grant on the shared ticket routes - /tickets/{id} and its messages serve both the customer and the admin panel session, and only checked ownership: an admin whose role has no support grant (finance) could read any ticket, internal notes included, and…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/api/melorin/core/deps.py`, `apps/api/melorin/modules/tickets/router.py`, `apps/api/tests/http/test_reseller_tickets_http.py`
- **Ref:** `3252028`

### 2026-12-31 05:16 UTC - melorin-dev-bot - tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** test(backup): the restore tests' scratch database has ticket_messages - Migration 0012 adds a column to ticket_messages, which the hand-built schema of the restore tests did not have, so the upgrade of every restored copy failed (quality-suite red since 31610410). Co-Authored-By: Claude Sonnet 5.6 …
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/api/tests/postgres/_backup_env.py`, `apps/api/tests/postgres/test_backup_drill_postgres.py`
- **Ref:** `0eccace`

### 2026-12-31 04:51 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(reseller): the ticket message to the reseller opens the ticket in the store bot
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/api/melorin/modules/tickets/store_desk.py`, `apps/api/tests/http/test_reseller_tickets_http.py`
- **Ref:** `a7aa5f8`

### 2026-12-31 04:50 UTC - melorin-dev-bot - store-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(store-web): the reseller's ticket list leaves a page that emptied - Answering the only ticket of page 2 under a status filter showed "no tickets" with no way back to page 1.
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/store-web/src/reseller/ResellerTickets.tsx`, `apps/store-web/tests/reseller-tickets.test.jsx`
- **Ref:** `bed5a91`

### 2026-12-31 04:48 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(reseller): store-panel tickets need the support grant in an admin session - A finance admin was refused on /admin/tickets but could read a reseller store's tickets through the reseller panel routes.
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/api/melorin/core/deps.py`, `apps/api/melorin/modules/reseller/routes/tickets.py`, `apps/api/tests/http/test_reseller_tickets_http.py`
- **Ref:** `90a4362`

### 2026-12-31 04:37 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(reseller-bot): the bot source never names the panel (contract guard)
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `apps/telegram-reseller/tgreseller/tickets.py`
- **Ref:** `38aa994`

### 2026-12-31 04:17 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(reseller-bot): the reseller answers and closes customer tickets - A text or a picture with a caption answers; closing asks first. The half-written answer is dropped by any command, button or main-menu text, so a later message never reaches a customer by accident.
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/telegram-reseller/tests/test_owner_ticket_replies.py`, `apps/telegram-reseller/tgreseller/bot.py`, `apps/telegram-reseller/tgreseller/tickets.py`
- **Ref:** `3540966`

### 2026-12-31 04:15 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(reseller-bot): the reseller lists and reads his customers' tickets - /inbox and a button on the store management screen: status filter and pages from the server, the last messages with who wrote each, and the pictures. Uses the same Core routes as the web panel.
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/telegram-reseller/tests/test_owner_tickets.py`, `apps/telegram-reseller/tgreseller/bot.py`, `apps/telegram-reseller/tgreseller/tickets.py`
- **Ref:** `12cb7b3`

### 2026-12-31 04:03 UTC - melorin-dev-bot - store-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(reseller): the web panel lists, answers and closes customer tickets - A new tab in the reseller panel: status filter and pages from the server, the conversation with who wrote each message, a text or picture reply and a confirmed close. A failed load is shown as an error, not as an empty list.
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `apps/store-web/src/Reseller.tsx`, `apps/store-web/src/dashboard/DashboardTickets.tsx`, `apps/store-web/src/reseller/ResellerApply.tsx`, `apps/store-web/src/reseller/ResellerTickets.tsx`, `apps/store-web/tests/reseller-tickets.test.jsx`
- **Ref:** `5ba459d`

### 2026-12-31 03:59 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(reseller): the reseller is told directly when a customer writes a ticket - Every reseller account of the store gets one DM per customer message (new ticket or reply), through the store bot with the main bot as fallback. The Event Center group notice is unchanged.
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `apps/api/melorin/domain/messaging_policy.py`, `apps/api/melorin/modules/tickets/router.py`, `apps/api/melorin/modules/tickets/service.py`, `apps/api/melorin/modules/tickets/store_desk.py`, `apps/api/tests/http/test_reseller_tickets_http.py`
- **Ref:** `85c33c0`


### 2026-12-28 05:51 UTC - melorin-dev-bot - store-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** test(store-web): wait for the document title effect in the brand test - The store name is on screen before the effect that writes the title runs, so the test could still see the previous test's title. It failed twice on the release branch CI. Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `apps/store-web/tests/store-brand.test.jsx`
- **Ref:** `0a71626`

### 2026-12-28 05:03 UTC - archerhabibi - release  _(auto)_
- **Before:** version 0.5.0
- **Problem:** the sales destination redesign was merged but not part of a release
- **Action:** bump the canonical version to 0.6.0 and write the changelog section
- **After:** check_release_version.py v0.6.0 passes
- **Files (6):** `CHANGELOG.md`, `README.fa.md`, `README.md`, `apps/api/pyproject.toml`, `docs/STATUS.md`, `packages/api-client/openapi.json`
- **Ref:** `f6815d3`


### 2026-12-27 14:46 UTC - melorin-dev-bot - api, tests, docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(orders): record when and how a manual account attach completed an order - The order became completed with no completed_at and no status history, so reports that count sales by completion time did not see it. Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claud…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/api/melorin/modules/admin/orders.py`, `apps/api/tests/http/test_admin_ops_http.py`, `docs/implementation/sales-destination-redesign-progress.md`
- **Ref:** `49bbc5e`

### 2026-12-27 14:45 UTC - melorin-dev-bot - api, tests, docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(sales): refuse at checkout a package that is hidden in the bundle - Hiding a package in a bundle only removed it from the lists: an old bot button, an open web page or a request naming it could still buy it. Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claud…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/api/melorin/modules/catalog/allocation/routing.py`, `apps/api/tests/unit/test_core_allocation_db.py`, `docs/implementation/sales-destination-redesign-progress.md`
- **Ref:** `324c5ba`

### 2026-12-27 11:33 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** docs(sales): record the read-only check of the configured live catalogue
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `docs/implementation/sales-destination-redesign-progress.md`
- **Ref:** `bf2b7f7`

### 2026-12-27 10:57 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** the progress log and report stopped before least_active and the later review fixes.
- **Action:** added that work, the distribution methods and the current upgrade/rollback target (0010).
- **After:** 53 real-panel checks passed after deployment; 0005<->0010 round trip passed on a copy of the pre-redesign backup.
- **Files (2):** `docs/implementation/sales-destination-redesign-progress.md`, `docs/implementation/sales-destination-redesign-report.md`
- **Ref:** `6279ed6`

### 2026-12-27 07:27 UTC - melorin-dev-bot - admin-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(admin-web): warn when least_active would compare panel counts with Melorin-only counts
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/admin-web/src/features/catalog/bundles/BundleDrawer.tsx`, `apps/admin-web/src/help/content/catalog.ts`, `apps/admin-web/tests/bundle-destinations.test.jsx`
- **Ref:** `17430ef`

### 2026-12-27 07:25 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(bot): page the destination list so a large bundle stays usable
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/telegram-main/tests/test_destination_choice_screens.py`, `apps/telegram-main/tgmain/core.py`, `apps/telegram-main/tgmain/handlers/plans.py`
- **Ref:** `6da9d47`

### 2026-12-27 07:24 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(bot): offer the destinations again when Core refuses the chosen one
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/telegram-main/tests/test_destination_choice_screens.py`, `apps/telegram-main/tgmain/handlers/plans.py`
- **Ref:** `9e02b71`

### 2026-12-27 07:24 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(worker): commit panel health per panel so buyers do not wait on the next panel
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/api/melorin/worker/jobs_panels.py`, `apps/api/tests/service/test_worker_jobs_db.py`
- **Ref:** `2b0d0db`

### 2026-12-27 07:24 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(pasarguard): bound the live user count so a slow panel costs only the late groups
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/api/melorin/modules/panel_integrations/adapters/pasarguard/nodes.py`, `apps/api/tests/adapters/test_pasarguard_group_listing.py`
- **Ref:** `45d8740`

### 2026-12-27 07:24 UTC - melorin-dev-bot - admin-web, api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(sales): never show a customer two identical destination choices
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/admin-web/src/features/catalog/bundles/SalesPath.tsx`, `apps/api/melorin/modules/catalog/allocation/eligibility.py`, `apps/api/tests/unit/test_core_allocation.py`
- **Ref:** `f924a29`

### 2026-12-27 06:22 UTC - melorin-dev-bot - store-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(store): ask for the destination again when Core refuses the chosen one - A destination can fill up between opening the page and paying. The page kept the refused choice and the old list, so every retry failed the same way. On BUNDLE_UNAVAILABLE, DESTINATION_UNAVAILABLE or DESTINATION_NOT_IN_BUN…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `apps/store-web/src/App.tsx`, `apps/store-web/src/landing.tsx`, `apps/store-web/tests/destination-choice.test.jsx`
- **Ref:** `0156251`

### 2026-12-27 06:12 UTC - melorin-dev-bot - bot  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(bot): back button on the package list no longer loops - With one destination the customer is not asked, yet the back button reopened the «destination list», which picked that destination again and showed the same screen. It now goes back to the list only after a real choice. Opening the only bu…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/telegram-main/tests/test_destination_choice_screens.py`, `apps/telegram-main/tgmain/handlers/plans.py`
- **Ref:** `cd4894d`

### 2026-12-27 06:12 UTC - melorin-dev-bot - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(sales): refuse a reseller store a bundle that is closed to resellers - «active for resellers» only hid the bundle from the reseller's list and price screens. Checkout did not read it, so a request that named the bundle (an old Telegram button, a saved link, a direct API call) was still sold. Th…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/api/melorin/modules/catalog/allocation/routing.py`, `apps/api/tests/service/test_destination_reservation_db.py`
- **Ref:** `c78b08c`

### 2026-12-27 06:04 UTC - Claude - api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(pasarguard): one slow answer no longer blinds least_active for every group - The live user count asks the panel twice per group (96 requests on a 48 group panel). A single timeout cancelled the whole reading, so every destination became "unknown" and least_active silently behaved like round_rob…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `apps/api/melorin/modules/panel_integrations/adapters/pasarguard/nodes.py`, `apps/api/tests/adapters/test_pasarguard_group_listing.py`
- **Ref:** `dddfe97`

### 2026-12-27 05:59 UTC - melorin-dev-bot - tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** style(tests): format the least_active selection test (fixes the CI quality lane) - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com> Claude-Session: https://claude.ai/code/session_01Seff8MA2V53NAPVKxLBy64
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `apps/api/tests/unit/test_core_allocation.py`
- **Ref:** `803bcea`

### 2026-12-27 04:59 UTC - melorin-dev-bot - admin-web  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(admin-web): choose destinations and the distribution method in one place - The bundle form asks who picks the destination and how new sales are spread next to the destination list instead of under more settings. Every ready destination the search shows can be added in one step, and the list ca…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (4):** `apps/admin-web/src/features/catalog/bundles/BundleDrawer.tsx`, `apps/admin-web/src/features/catalog/bundles/SalesPath.tsx`, `apps/admin-web/src/help/content/catalog.ts`, `apps/admin-web/tests/bundle-destinations.test.jsx`
- **Ref:** `b219f39`

### 2026-12-27 04:54 UTC - melorin-dev-bot - admin-web, db, api  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(bundles): distribute new sales to the destination with the fewest accounts in service - New method least_active for automatic bundles. It counts the accounts that are serving or waiting for first use (expired and used-up ones do not count) plus the paid places on their way. For a panel-sourced…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (30):** `apps/admin-web/src/features/catalog/bundles/BundleDrawer.tsx`, `apps/admin-web/src/features/catalog/bundles/SalesPath.tsx`, `apps/admin-web/src/features/panels/DestinationsView.tsx`, `apps/admin-web/src/features/panels/PanelCapacityTab.tsx`, `apps/admin-web/src/features/panels/targets.ts`, `apps/admin-web/src/help/content/catalog.ts`, `apps/admin-web/src/styles.css`, `apps/admin-web/tests/sales-path.test.jsx` (+22 more)
- **Ref:** `d559338`

### 2026-12-27 03:43 UTC - melorin-dev-bot - api, tests, docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(admin): do not report Melorin's own ended accounts as users made outside Melorin
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `apps/api/melorin/modules/admin/capacity.py`, `apps/api/melorin/modules/admin/panels.py`, `apps/api/melorin/modules/panel_integrations/capacity.py`, `apps/api/tests/service/test_destination_reservation_db.py`, `docs/implementation/sales-destination-redesign-progress.md`
- **Ref:** `1bc192b`

### 2026-12-27 03:04 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** docs(sales): record the real-panel check of queued renewal and plan change
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `docs/implementation/sales-destination-redesign-progress.md`, `docs/implementation/sales-destination-redesign-report.md`
- **Ref:** `df71f9e`

### 2026-12-27 03:01 UTC - melorin-dev-bot - admin-web, api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(pasarguard): a queued renewal and a plan change keep the account on its destination - Both acts applied a PasarGuard user template to an existing account, and the panel replaces the account's groups with the template's. Send volume, time and device limit only; store the queued package on the or…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (14):** `apps/admin-web/src/features/panels/PanelTemplatesTab.tsx`, `apps/admin-web/src/help/content/glossary.ts`, `apps/admin-web/src/help/content/panels.ts`, `apps/admin-web/src/help/content/sales.ts`, `apps/api/melorin/modules/orders/provisioning.py`, `apps/api/melorin/modules/orders/service/create.py`, `apps/api/melorin/modules/panel_integrations/adapters/base.py`, `apps/api/melorin/modules/panel_integrations/adapters/pasarguard/capabilities.py` (+6 more)
- **Ref:** `b2a3b3d`

### 2026-12-27 01:57 UTC - melorin-dev-bot - admin-web, api, tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(orders): refuse a manual account attach for a renewal order - A renewal already has an account on its own destination. Attaching one recorded a second account and could move the order to another destination. The order list now carries the kind, and the panel hides the form for renewals. Co-Auth…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `apps/admin-web/src/features/orders/OrdersView.tsx`, `apps/admin-web/src/shared/types.ts`, `apps/api/melorin/modules/admin/orders.py`, `apps/api/tests/http/test_admin_ops_http.py`, `docs/implementation/sales-destination-redesign-progress.md`
- **Ref:** `b4d7a06`

### 2026-12-27 01:12 UTC - melorin-dev-bot - admin-web, tests, docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** refactor(admin-web): rename the remaining server names to destinations
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (23):** `apps/admin-web/src/features/catalog/BundlesView.tsx`, `apps/admin-web/src/features/catalog/bundles/BundleDrawer.tsx`, `apps/admin-web/src/features/catalog/bundles/BundleParts.tsx`, `apps/admin-web/src/features/panel-operations/InfraChain.tsx`, `apps/admin-web/src/features/panel-operations/InfraHealthView.tsx`, `apps/admin-web/src/features/panel-operations/infra.tsx`, `apps/admin-web/src/features/panels/DestinationForm.tsx`, `apps/admin-web/src/features/panels/DestinationsView.tsx` (+15 more)
- **Ref:** `4915bcc`

### 2026-12-27 01:12 UTC - melorin-dev-bot - api, tests, docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** refactor(api): name the destination wizard and its error after destinations
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (7):** `apps/api/melorin/modules/admin/targets.py`, `apps/api/melorin/modules/vpn_accounts/manual_assign.py`, `apps/api/tests/unit/test_target_rules_and_admin.py`, `docs/API.md`, `docs/STATUS.md`, `packages/api-client/openapi.json`, `packages/api-client/src/schema.d.ts`
- **Ref:** `bef05f3`

### 2026-12-26 23:53 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** docs(sales): final report of the destination redesign with the acceptance matrix and rollback
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `docs/implementation/sales-destination-redesign-progress.md`, `docs/implementation/sales-destination-redesign-report.md`
- **Ref:** `f6513ea`

### 2026-12-26 23:41 UTC - melorin-dev-bot - tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** test(destinations): insert rows in the order PostgreSQL checks their keys - SQLite does not enforce foreign keys in these helpers, so a membership row written before its destination, or a place reserved for an order that does not exist, passed locally and failed the postgres-lane job.
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (7):** `apps/api/tests/http/test_admin_as_customer_http.py`, `apps/api/tests/http/test_golden_purchase_flow.py`, `apps/api/tests/http/test_reseller_routes_http.py`, `apps/api/tests/service/test_provisioning_db.py`, `apps/api/tests/service/test_reseller_purchase_flow.py`, `apps/api/tests/service/test_target_selection_db.py`, `apps/api/tests/unit/test_core_allocation_db.py`
- **Ref:** `d8a747c`

### 2026-12-26 22:20 UTC - melorin-dev-bot - tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** ci(tests): name failed tests in run annotations - The postgres lane has been red on GitHub since 077720c2 while the same suite passes on the server, and the job log needs repository access. Annotations can be read through the public API. Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `apps/api/tests/conftest.py`
- **Ref:** `e6ee1cd`

### 2026-12-26 22:05 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** docs(integrations): manual assignment names a destination, not a server - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `docs/17-INTEGRATIONS-PROVIDERS.md`
- **Ref:** `b2ab8ce`

### 2026-12-26 21:26 UTC - melorin-dev-bot - tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** test(reservation): the worker keeps the reserved destination - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `apps/api/tests/service/test_destination_reservation_db.py`
- **Ref:** `cfe511d`

### 2026-12-26 21:25 UTC - melorin-dev-bot - tests  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** test(migrations): an account sold by v0.5.0 renews after the upgrade - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `apps/api/tests/postgres/test_upgraded_account_renewal.py`
- **Ref:** `81c27c2`

### 2026-12-26 21:23 UTC - melorin-dev-bot - admin-web, docs  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(admin-web): the bundle form shows what a customer goes through - Switched off and sold out memberships and a sold out bundle count as they do at checkout. The custom account name is optional, and the texts now say so. Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `apps/admin-web/src/features/catalog/bundles/BundleDrawer.tsx`, `apps/admin-web/src/features/catalog/bundles/SalesPath.tsx`, `apps/admin-web/src/help/content/catalog.ts`, `apps/admin-web/tests/sales-path.test.jsx`, `docs/implementation/sales-destination-redesign-progress.md`
- **Ref:** `eeef012`


### 2026-12-26 04:26 UTC - melorin-dev-bot - infra  _(auto)_
- **Before:** version 0.4.0
- **Problem:** the new terminal menu was not part of a release
- **Action:** bump the canonical version to 0.5.0 and close the changelog section
- **After:** check_release_version.py v0.5.0 passes
- **Files (5):** `CHANGELOG.md`, `README.fa.md`, `README.md`, `apps/api/pyproject.toml`, `packages/api-client/openapi.json`
- **Ref:** `303c9dd`

### 2026-12-26 04:03 UTC - melorin-dev-bot - other  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** docs(menu): record what the real server drill proved and the live checkout - Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `.claude/skills/melorin-terminal-menu/PROGRESS.md`
- **Ref:** `d408078`

### 2026-12-26 03:31 UTC - melorin-dev-bot - scripts  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** test(e2e): do not carry the runner's file ownership into the test copy - The first run of the drill in CI failed in secrets_init: rsync -a kept the runner user as owner of secrets/, and that container runs without DAC_OVERRIDE. A real install creates the three files before compose does, so it is no…
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `scripts/e2e_backup_restore.sh`
- **Ref:** `1d77492`

### 2026-12-26 03:19 UTC - melorin-dev-bot - ci-deploy, scripts  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** test(menu): drill the menu against a real docker on a throw-away runner - The screen tests use a fake docker, so install, update, restore, move and uninstall had never been run through the menu for real. The new workflow runs them on disposable GitHub runners, plus the existing backup, restore and …
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `.github/workflows/e2e-server.yml`, `scripts/e2e_menu.py`
- **Ref:** `538ec26`

### 2026-12-26 02:50 UTC - melorin-dev-bot - other, scripts  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(menu): keep reports readable on a narrow terminal - Seen on a real stack at 80 and 50 columns: the backup list, the containers table and the backup key warnings wrapped in the middle of words. - backup list: below 100 columns the details go under the name; a pipe still gets one line per backup …
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (3):** `melorin.sh`, `scripts/lib/backup_cli.sh`, `scripts/menu_driver.py`
- **Ref:** `b3a171e`

### 2026-12-26 01:31 UTC - melorin-dev-bot - terminal menu  _(auto)_
- **Before:** after an update that failed past its checkout, the header and `version` reported the new release as up to date
- **Problem:** the version is read from git, but the containers may still run the previous code
- **Action:** note the unfinished update until an update, repair or deploy succeeds; show it and offer Update again
- **After:** scripts/menu_driver.py and scripts/test_version.sh cover failure, retry, rollback and success
- **Files (9):** `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `CHANGELOG.md`, `melorin.sh`, `scripts/deploy.sh`, `scripts/install_server.sh`, `scripts/lib/menu.sh`, `scripts/lib/version.sh`, `scripts/menu_driver.py` (+1 more)
- **Ref:** `0aeb818`

### 2026-12-26 00:13 UTC - melorin-dev-bot - terminal menu  _(auto)_
- **Before:** every failed update said the pre-update backup was in Backups
- **Problem:** do_update takes that backup after the build, so an early failure left no fresh restore point
- **Action:** do_update records that the backup completed; the menu words the next step from it
- **After:** scripts/menu_driver.py covers failures before and after the backup
- **Files (5):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `melorin.sh`, `scripts/lib/menu.sh`, `scripts/menu_driver.py`
- **Ref:** `cf7b4ae`

### 2026-12-25 23:06 UTC - melorin-dev-bot - scripts  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(menu): say that updating past a release follows the branch
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `scripts/lib/menu.sh`, `scripts/menu_driver.py`
- **Ref:** `977b873`

### 2026-12-25 22:29 UTC - melorin-dev-bot - scripts  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(menu): after a failed install, point at the entry that tries again
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (2):** `scripts/lib/menu.sh`, `scripts/menu_driver.py`
- **Ref:** `984835a`

### 2026-12-25 21:46 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** the ledger showed step 7 open
- **Problem:** what was tested, how, and what is still only stubbed was not written down
- **Action:** record the last two fixes, the read-only live run, the known limitation and the untested real actions
- **After:** the ledger and the coverage matrix match the branch
- **Files (2):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `.claude/skills/melorin-terminal-menu/PROGRESS.md`
- **Ref:** `7b4bc52`

### 2026-12-25 21:46 UTC - melorin-dev-bot - deploy  _(auto)_
- **Before:** Services -> Containers ran plain `docker compose ps`
- **Problem:** on a real server it prints image digests and commands, which wrap into an unreadable block at 80 columns (seen in a
- **Action:** use the same three-column table as `melorin status`
- **After:** one line per service on the same stack; test_menu.sh passes; shellcheck clean
- **Files (4):** `CHANGELOG.md`, `melorin.sh`, `scripts/lib/menu.sh`, `scripts/menu_driver.py`
- **Ref:** `d774dfc`

### 2026-12-25 21:43 UTC - melorin-dev-bot - deploy  _(auto)_
- **Before:** `q` under "Move here" printed "OK Finished." although nothing was moved; Enter at "I saved a copy" and `q` at the old-key
- **Problem:** the menu reported a result for an action the operator gave up
- **Action:** mark those answers as cancelled; drive from the menu what was only declined or not exercised so far (update and the restart
- **After:** test_menu.sh, test_backup_cli.sh, test_move.sh, test_version.sh and test_deploy.sh pass in a sandbox with a fake docker;
- **Files (5):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `CHANGELOG.md`, `scripts/lib/backup_cli.sh`, `scripts/lib/backup_move.sh`, `scripts/menu_driver.py`
- **Ref:** `7b3862d`

### 2026-12-25 21:35 UTC - melorin-dev-bot - docs  _(auto)_
- **Before:** the ledger still listed step 6 as open after it had been committed and pushed
- **Problem:** the next session would redo finished work
- **Action:** mark step 6 done, set step 7 as next; fix a test comment that named the old menu number
- **After:** ledger matches git history
- **Files (2):** `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `apps/api/tests/service/test_admin_telegram_id.py`
- **Ref:** `7eb1348`

### 2026-12-25 21:10 UTC - melorin-dev-bot - deploy  _(auto)_
- **Before:** `melorin restart api` restarted the whole stack; `restart` and `logs` on an empty server exited 1 without a word; messages told the operator to run `melorin restart` to apply .env changes
- **Problem:** a restart keeps the old .env (checked with Docker Compose on a throw-away project), so the advice left the change unapplied
- **Action:** add `melorin apply` (up -d, paused jobs stay down), pass the service to restart, say "Not installed yet.", group the help by task in 80 columns, point every message at `apply` or at the new menu screens, test the commands
- **After:** test_menu.sh and test_backup_cli.sh pass with a fake docker; the three pytest files that read melorin.sh pass
- **Files (7):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `melorin.sh`, `scripts/lib/backup_move.sh`, `scripts/lib/backup_pause.sh`, `scripts/lib/domain_cmd.sh`, `scripts/menu_driver.py`, `scripts/test_backup_cli.sh`
- **Ref:** `bd41c55`

### 2026-12-25 20:36 UTC - melorin-dev-bot - other, scripts  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(menu): rebuild the backup screens and let every backup prompt be cancelled
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (8):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `scripts/lib/backup_cli.sh`, `scripts/lib/backup_domains.sh`, `scripts/lib/backup_move.sh`, `scripts/lib/menu.sh`, `scripts/menu_driver.py`, `scripts/test_backup_cli.sh`
- **Ref:** `5fc8c11`

### 2026-12-25 20:29 UTC - melorin-dev-bot - other  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** fix(menu): keep melorin.sh shellcheck-clean after the screens moved to lib
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (1):** `melorin.sh`
- **Ref:** `3884137`

### 2026-12-25 20:10 UTC - melorin-dev-bot - other, scripts  _(auto)_
- **Before:** _not provided by the author_
- **Problem:** _not provided by the author_
- **Action:** feat(menu): rebuild the settings and web panel screens
- **After:** _not provided by the author_ (see CI/Actions result for this commit)
- **Files (5):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `melorin.sh`, `scripts/lib/menu.sh`, `scripts/menu_driver.py`
- **Ref:** `2ab7fa6`

### 2026-12-25 19:29 UTC - melorin-dev-bot - deploy  _(auto)_
- **Before:** a typed list; stop was one y/N away, and a failed start printed nothing about how it ended
- **Problem:** an easy way to take the store offline by mistake, and two restart entries for one job
- **Action:** services screen with a typed STOP, one restart picker, repair for an existing install and a result line
- **After:** covered by pty tests with a fake docker; "Start / apply" is named as the way to apply .env changes
- **Files (5):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `melorin.sh`, `scripts/lib/menu.sh`, `scripts/menu_driver.py`
- **Ref:** `86882f2`

### 2026-12-25 19:28 UTC - melorin-dev-bot - deploy  _(auto)_
- **Before:** a numbered list under an ASCII banner; uninstall sat in the main list and an empty line left the program
- **Problem:** no state at a glance, and Ctrl-C did not cancel a [Y/n] question, so the next Enter started an update
- **Action:** add scripts/lib/menu.sh (header, main menu, logs, update, move, danger zone) and interrupt questions on Ctrl-C
- **After:** the menu runs on ui.sh; services, settings, web panel and backups screens are still the old ones
- **Files (8):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `melorin.sh`, `scripts/lib/backup_move.sh`, `scripts/lib/menu.sh`, `scripts/lib/move_kit.sh`, `scripts/lib/ui.sh`, `scripts/menu_driver.py`
- **Ref:** `3a25940`

### 2026-12-25 18:55 UTC - melorin-dev-bot - deploy  _(auto)_
- **Before:** every menu read a typed number with its own loop and its own look
- **Problem:** no arrow keys, Persian digits refused, errors wiped by the next clear
- **Action:** add scripts/lib/ui.sh (list menu, plain/ASCII modes, typed confirm, result line) with pty tests
- **After:** the helpers pass 14 pty tests; the menu itself is not switched over yet
- **Files (3):** `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `scripts/lib/ui.sh`, `scripts/menu_driver.py`
- **Ref:** `687d18f`

### 2026-12-25 17:17 UTC - melorin-dev-bot - tooling  _(auto)_
- **Before:** the ledger said no code had changed and the menu test did not exist
- **Problem:** two finished steps would have been redone by the next contributor
- **Action:** mark the test harness and the version fix as done and name the next step
- **After:** the ledger matches git
- **Files (1):** `.claude/skills/melorin-terminal-menu/PROGRESS.md`
- **Ref:** `5bf255f`

### 2026-12-25 16:59 UTC - melorin-dev-bot - deploy  _(auto)_
- **Before:** a clone on the release commit without its tag showed UPDATE AVAILABLE
- **Problem:** the latest tag came from the remote but the installed one only from local tags
- **Action:** cache the release commit and count it when HEAD contains it
- **After:** such a clone shows the release as current
- **Files (2):** `scripts/lib/version.sh`, `scripts/test_version.sh`
- **Ref:** `850647e`

### 2026-12-25 16:59 UTC - melorin-dev-bot - tooling  _(auto)_
- **Before:** the interactive menu had no automated test
- **Problem:** a redesign could not be verified without touching a live stack
- **Action:** add scripts/test_menu.sh (no network, no docker socket, fake docker) and run it in CI
- **After:** menu behaviour is checked on every push
- **Files (3):** `.github/workflows/ci.yml`, `scripts/menu_driver.py`, `scripts/test_menu.sh`
- **Ref:** `a5a13c8`

### 2026-12-25 16:58 UTC - melorin-dev-bot - tooling  _(auto)_
- **Before:** the work brief existed only outside the repository
- **Problem:** the next contributor could not resume the redesign
- **Action:** add the public brief, progress ledger and coverage matrix
- **After:** work can resume from the branch
- **Files (3):** `.claude/skills/melorin-terminal-menu/COVERAGE.md`, `.claude/skills/melorin-terminal-menu/PROGRESS.md`, `.claude/skills/melorin-terminal-menu/SKILL.md`
- **Ref:** `d7678d1`


###### 2026-12-25 - Claude (with owner) - Terminal management menu v2
- **Before:** a numbered list under an ASCII banner, different looks and back keys per submenu, uninstall in the main list.
- **Problem:** no state at a glance, unreadable "Invalid choice", Ctrl-C did not cancel questions, a false update notice, and advice to `restart` after `.env` changes although a restart does not re-read `.env`.
- **Action:** `scripts/lib/ui.sh` (keys, list, confirmations) and `scripts/lib/menu.sh` (screens); new `melorin apply`, `restart SERVICE`, grouped `help`; `scripts/test_menu.sh` drives the menu on a pseudo-terminal in a sandbox with a fake docker (CI); docs and the admin help point at the new screens.
- **After:** shell tests and the pytest files that read `melorin.sh` pass. Destructive actions were exercised with a fake docker only, not on a real server.
- **Ref:** branch `feat/terminal-menu-v2`

###### 2026-11-26 - Claude (with owner) - Mandatory channel membership (force join) for the main bot
- **Before:** every Telegram user got a Core session from `POST /auth/telegram/bot`; there was no way to require joining the store's channel.
- **Problem:** the owner wants main-bot users to join one or more channels first, switchable from the admin panel.
- **Action:** pure rules in `domain/channel_join.py`; new module `modules/channel_gate` (getChatMember with the main bot token, positive answers cached per user + channel set, negatives never cached, fail-open on unreadable channels / Telegram outage with metrics); the bot sign-in keeps the sign-up and referral but answers `403 CHANNEL_JOIN_REQUIRED` with `{title, url}` of the missing channels; reseller bots never gated. Admin `GET/PUT /admin/telegram/channel-join` (audited) + `POST .../check` with typed response models; bot join screen + "✅ عضو شدم" with deep-link replay; admin-web page «عضویت اجباری کانال» (switch, up to 5 channels, ordering, message, cache, live preview, Telegram check before enabling). Decision: enforcement in Core (not the runner) so it cannot be bypassed and the runner stays transport-only.
- **After:** API: `test_channel_join_domain.py`, `test_channel_join_http.py`, contracts, admin access, lint-imports pass; telegram-main/reseller suites pass; admin-web 48 files / 370+ tests, lint, typecheck, build pass. NOT tested against live Telegram.
- **Ref:** branch `feat/channel-join-gate`

###### 2026-11-09 - Claude (with owner) - PG-12 per-store subscription branding
- **Before:** every store's subscription page carried the shared panel branding; `stores.branding` was free-form JSON replaced wholesale by the owner patch.
- **Problem:** a reseller could not show its own name, support link or logo; a free-form value that a panel page may print is an injection risk.
- **Action:** `modules/vpn_accounts/sub_branding.py` (validated fields in `stores.branding["sub"]`; admin `preview` / `apply` / `revert` writing three `custom_variables` keys of the store's panel admin, other keys kept, read-back verified with restore, typed panel name, audited without values); owner `GET/PUT /stores/{id}/reseller/sub-branding`; the generic branding patch can no longer set or wipe `sub`/`sub_applied`; adapter `read_custom_variables` / `write_custom_variables`; no `sub_template`, no HTML from stores.
- **After:** `tests/test_sub_branding.py` (9 tests) and the 5.6.0 contract replay pass. No migration. NOT run against a live panel; how the panel page reads `custom_variables` is unconfirmed.
- **Ref:** this commit

### منبع / Source: `06-ARCHITECTURE-DECISIONS.md`

#### History

All former phase reports, completion notes and audits are preserved in git under the annotated tag
**`docs-history-2026-10-22`** (the commit just before they were removed from the working tree). They are
evidence of what changed and why - **never current status or release approval** (see `docs/STATUS.md` and
`docs/20-TESTING-QUALITY-RELEASE.md`).

Read one:

```bash
git show docs-history-2026-10-22:docs/history/<file>
git ls-tree --name-only docs-history-2026-10-22 docs/history/    # list them all
git checkout docs-history-2026-10-22 -- docs/history/<file>        # restore one temporarily
```

The same tag also holds the pre-merge document set (separate EN/FA setup guides, `API-ROUTES-ACTIVE.md`, `API-IMPLEMENTATION.md`,
`12-Change-Log-v1.1.md`, `15-Store-Isolation-Rollout.md`, `RUNTIME-EVIDENCE.md`, `TELEGRAM-SCOPE.md`, `BACKUP-IMPLEMENTATION.md`,
`INFRA_REDESIGN_FA.md`, `RESELLER_BOT_DESIGN_FA.md`, `FULL_PROJECT_AUDIT.md`, `DOCUMENTATION-STATUS.md`).

##### Kept in `docs/history/` because tests and guards read them

| File | Title |
|---|---|
| `06-ARCHITECTURE-DECISIONS.md` (archived in Git history) | I33: documentation status policy |
| `06-ARCHITECTURE-DECISIONS.md` (archived in Git history) | I39: IRT/IRR compatibility audit |
| `15-PAYMENTS-WALLET-FINANCE.md` (archived in Git history) | I40: currency/payment contract |
| `18-OPERATIONS-DEPLOYMENT-DR.md` (archived in Git history) | I41: backup and restore drill |

##### Index of the 84 reports now only in the tag

###### I - infrastructure / hardening passes (I17-I66) (45)

| File | Title |
|---|---|
| `I17_BOOTSTRAP.md` | I17: first-install bootstrap |
| `I18_WORKER_MODEL_REGISTRATION.md` | I18: worker model registration |
| `I19_OUTBOX_SESSION_SAFETY.md` | I19: outbox session safety and replay protection |
| `I20_ARQ_SCHEDULER.md` | I20: reliable ARQ polling |
| `I21_WEB_LOCKFILES.md` | I21: Web dependency lockfiles |
| `I22_CI_QUALITY_GATE.md` | I22: CI quality gate |
| `I23_WORKER_ADAPTER_IMPORT.md` | I23: worker adapter registry import |
| `I24_SSRF_GUARD.md` | I24: webhook SSRF guard |
| `I25_RATE_LIMIT_HARDENING.md` | I25: rate-limit and login throttling |
| `I26_OPERATIONAL_ENDPOINTS.md` | I26: operational endpoint exposure |
| `I27_ASYNC_INTEGRATION_TESTS.md` | I27: async and integration test depth |
| `I28_LINT_GATE.md` | I28: lint gate cleanup |
| `I29_FRONTEND_RUNTIME_DATA.md` | I29: frontend runtime data |
| `I30_TOKEN_STORAGE.md` | I30: browser token storage |
| `I31_READINESS_OBSERVABILITY.md` | I31: readiness and worker observability |
| `I32_SINGLE_WORKER_ENTRYPOINT.md` | I32: single worker entrypoint |
| `I34_EXTERNAL_INTEGRATIONS.md` | I34: external integration smoke gate |
| `I35_TEST_MATRIX.md` | I35: test matrix and runtime evidence |
| `I36_OPERATIONS_CLI.md` | I36: operations CLI |
| `I37_PRIVACY_RETENTION.md` | I37: privacy retention job |
| `I38_PGCLOCK_GATEWAYS_IRT.md` | PGClockBot payment destination integration |
| `I42_ADMIN_FRONTEND_AUTH.md` | I42 — Admin frontend auth/runtime fix |
| `I43_SANAEI_3XUI_ADAPTER.md` | I43 — تکمیل Adapter پنل سنایی (3x-ui) |
| `I45_J01_DEPENDENCY_HARDENING.md` | I45: J01 Dependency Hardening |
| `I46_J02_TRUSTED_PROXY_CIDR.md` | I46: J02 Trusted Proxy CIDR Handling |
| `I47_J03_IDEMPOTENCY_RACE.md` | I47: J03 Concurrent Idempotency-Key Requests |
| `I48_STORE_SCOPED_RESELLERS.md` | I48: Store-Scoped Reseller Model |
| `I49_J04_ENVIRONMENT_SAFETY.md` | I49: J04 Environment Safety |
| `I50_J05_TEST_STRATEGY.md` | I50: J05 Test Strategy and Coverage Gate |
| `I51_J06_STAGING_EVIDENCE.md` | I51: J06 Staging Evidence Gate |
| `I52_J07_REDIS_RATE_LIMIT_POLICY.md` | I52: J07 Redis Outage Rate-Limit Policy |
| `I53_J08_READINESS_HEALTHCHECKS.md` | I53: J08 Readiness Semantics and Healthchecks |
| `I54_J09_OPERATIONAL_ENDPOINT_AUTH.md` | I54: J09 Operational Endpoint Authentication |
| `I55_J10_ASYNC_PASSWORD_KDF.md` | I55: J10 Async Password KDF |
| `I56_J11_ADMIN_SECURITY.md` | I56: J11 Admin Security |
| `I57_J12_FIXED_PAYMENT_CALLBACK_ORIGIN.md` | I57: J12 Fixed Payment Callback Origin |
| `I58_J13_FRONTEND_DEPENDENCY_HARDENING.md` | I58: J13 Frontend Dependency Hardening |
| `I59_J14_REPORTS_REFERRALS.md` | I59: Reports and Referral Modules |
| `I60_J15_MULTI_STORE_RESELLER_BOTS.md` | I60: J15 Multi-Store Reseller Bots |
| `I61_BOT_STORE_OWNER_MAPPING.md` | I61: Bot, Store, Owner Mapping |
| `I62_J16_OBSERVABILITY_ALERTING.md` | I62: Observability and Alerting |
| `I63_J17_EXPLICIT_CORS_POLICY.md` | I63: J17 Explicit CORS Policy |
| `I64_J18_HTTPONLY_ADMIN_SESSION.md` | I64: J18 HttpOnly Admin Session |
| `I65_J19_QUALITY_GATE_HARDENING.md` | I65: J19 Quality Gate Hardening |
| `I66_J20_DOCUMENTATION_CONSOLIDATION.md` | I66: J20 Documentation Consolidation |

###### F / H / CI - finding and completion reports (37)

| File | Title |
|---|---|
| `Melorin_Admin_Web_Completion_FA.md` | تکمیل اجزای پنل Admin Web |
| `Melorin_CI_Execution_EN.md` | Melorin CI Execution |
| `Melorin_CI_Execution_FA.md` | اجرای CI ملورین |
| `Melorin_F001-F005_Refresh_FA.md` | بازبینی نهایی F001 تا F005 |
| `Melorin_F001-F010_Completion_EN.md` | Melorin F001-F010 Completion |
| `Melorin_F001-F010_Completion_FA.md` | تکمیل F001 تا F010 ملورین |
| `Melorin_F001-F010_Final_EN.md` | Melorin F001-F010 Final Completion |
| `Melorin_F001-F010_Final_FA.md` | تکمیل نهایی F001 تا F010 ملورین |
| `Melorin_F002-F005_Completion_EN.md` | Melorin F002-F005 Completion |
| `Melorin_F002-F005_Completion_FA.md` | تکمیل F002 تا F005 ملورین |
| `Melorin_F005-F008_Completion_FA.md` | تکمیل F005 تا F008 ملورین |
| `Melorin_F007-F010_Completion_FA.md` | تکمیل F007 تا F010 ملورین |
| `Melorin_F010-F013_Completion_FA.md` | تکمیل F010 تا F013 ملورین |
| `Melorin_F010-F015_Completion_EN.md` | Melorin F010-F015 Completion |
| `Melorin_F010-F015_Completion_FA.md` | تکمیل F010 تا F015 ملورین |
| `Melorin_F015-F018_Completion_FA.md` | تکمیل F015 تا F018 ملورین |
| `Melorin_F015-F038_Final_Completion_FA.md` | Melorin F015-F038 Final Completion |
| `Melorin_F019-F021_Completion_FA.md` | تکمیل F019 تا F021 ملورین |
| `Melorin_F021-F023_Completion_FA.md` | تکمیل F021 تا F023 ملورین |
| `Melorin_F024-F026_Completion_FA.md` | تکمیل F024 تا F026 ملورین |
| `Melorin_F026-F032_Completion_FA.md` | تکمیل F026 تا F032 ملورین |
| `Melorin_F027-F030_Completion_FA.md` | تکمیل F027 تا F030 ملورین |
| `Melorin_F031-F033_Completion_FA.md` | تکمیل F031 تا F033 ملورین |
| `Melorin_F033-F038_Completion_FA.md` | تکمیل F033 تا F038 ملورین |
| `Melorin_H001_Completion_FA.md` | تکمیل H001: نصب و پیش‌نیازهای اجرای واقعی |
| `Melorin_H002_Completion_FA.md` | تکمیل H002: explicit Alembic baseline |
| `Melorin_H003_Completion_FA.md` | تکمیل H003: اتصال واقعی وضعیت Backup به Admin Web |
| `Melorin_H004_Completion_FA.md` | تکمیل H004: reproducible Web dependencies |
| `Melorin_H005_Completion_FA.md` | تکمیل نهایی H005: Telegram runner واقعی |
| `Melorin_H006_Completion_FA.md` | تکمیل H006: refund واقعی پرداخت |
| `Melorin_H007_Completion_FA.md` | تکمیل H007: backup orchestration و restore evidence boundary |
| `Melorin_H008_Completion_FA.md` | تکمیل H008: provider/panel و DNS runtime boundaries |
| `Melorin_H009_Completion_FA.md` | تکمیل H009: صحت مالی و concurrency evidence |
| `Melorin_H010_Completion_FA.md` | تکمیل H010: Observability عملیاتی |
| `Melorin_H011_Completion_FA.md` | تکمیل H011: release evidence matrix و یکپارچه‌سازی مستندات |
| `Melorin_H012_Completion_FA.md` | تکمیل H012: quality gate و test/contract suite |
| `Melorin_Website_Completion_FA.md` | تکمیل بخش وبسایت Melorin |

###### Audits and reviews (2)

| File | Title |
|---|---|
| `FINAL_IMPLEMENTATION_REPORT.md` | Melorin Comprehensive Implementation Report |
| `REVIEW_CHANGES_2026-10-12.md` | Comprehensive review changes - 2026-10-12 |

### منبع / Source: `history/I33_DOCUMENTATION_STATUS.md`

#### I33: documentation status policy

The release evidence matrix is the single source of current release status.
Phase and finding completion reports remain useful historical records, but
cannot imply runtime or production approval.

The policy is enforced by the release-matrix checker and documented in both
the matrix and the project README. New implementation work must land in source
and tests first, then update the canonical evidence record.

### منبع / Source: `history/I39_IRT_IRR_AUDIT.md`

#### I39: IRT/IRR compatibility audit

The currency boundary is now explicit:

- **IRT** is the user-facing default for new stores, wallets, products, and
  concurrency smoke data.
- **IRR** remains supported only when a Store or legacy record explicitly uses
  it.
- Wallet, ledger, order, payment, coupon, commission, and reseller operations
  continue to require exact currency matching. No implicit application-level
  conversion is allowed.
- Zarinpal converts IRT to rial at the adapter edge only, using `amount * 10`
  for request/verify, while Melorin records the original IRT amount and
  currency.

Existing IRR records are not rewritten. A migration or financial reconciliation
is required before changing any existing Store currency. Provider sandbox
verification is still required before release.

### I67: مالیات عملیاتی، صف تطبیق و انتشار امن / Financial reconciliation and release gates

- **Before:** payment inquiry selected a fixed prefix of the oldest pending rows and filtered exponential backoff in Python; a large backlog could starve newer due payments. The daily ledger audit inspected only the first 100 rows per category, without a pagination path. Worker logs could contain financial findings without a Prometheus alert.
- **Problem:** a successful scheduled job did not prove that the entire outstanding financial queue had been inspected or that findings reached the operator.
- **Action:** persist `next_at` in payment reconciliation metadata and filter due rows in SQL, including translating the existing `last_at`/`count` backoff of legacy rows into due-time predicates; expose durable backlog gauges and alerts from the worker metrics endpoint; add stable ordered pagination to ledger audit and consume every page in the daily job. Align the upstream-bot local fallback scan with `get()`. Require release tags to point to a main-ancestry commit with a successful CI push run for that exact SHA. Exclude the local `.venv` from source secret scanning so the documented install-then-quality-gate workflow does not inspect vendored test/development dependencies.
- **After:** regression tests cover backoff starvation (including legacy rows), Redis-flush local mapping consistency, and ledger audit pagination beyond 100 rows. The secret scanner checks source/config rather than the local Python environment. CI remains the authority for test status; provider and production evidence remain separate.

### I68: ژورنال پایدار عملیات پنل بالادستی / Durable upstream-panel operation journal

- **Before:** upstream-bot purchase and paid-renewal state (pending delivery/renewal, upstream reference and subscription URL) existed in Redis plus a process-local fallback. The Melorin `Order` already had a stable UUID, but the operation state was not durable after Redis loss or a worker restart.
- **Problem:** a parent-bot confirmation could have charged the provider while the delivery response was delayed or the worker died. Losing the Redis record could make a retry unable to distinguish an uncertain charge from a purchase that had never started.
- **Action:** add nullable `orders.panel_operation_state` in Alembic revision `0005_upstream_bot_ops`. Order-scoped purchases and paid renewals use the order UUID; PostgreSQL is authoritative and commits the pending intent before the external confirm click, then stores the delivered account state or renewal evidence. The independent DB write uses the shared `core.uow.unit_of_work`; a missing/corrupt journal fails closed and never falls back to stale Redis for an order-scoped call. Provisioning retries reuse the username recorded in the journal even when an earlier stub `VpnAccount` was archived. An unresolved journal also pins the order to the upstream-bot provider; an allocator change to another adapter is sent to review instead of provisioning a second external account. Unknown first-purchase outcomes with a durable pending/active journal are held for manual review after bounded retries rather than auto-refunded. On provisioning completion, refresh the journal attribute and clear it in the same transaction that persists `VpnAccount.panel_ref` and completion events. Redis remains a cache and chat lock, not the source of truth.
- **After:** PostgreSQL tests cover worker restart + Redis flush, delayed purchase delivery and renewal reconciliation without duplicate payment, corrupt journal fail-closed behavior, stale cache isolation, username/order binding, stable username across provisioning retries, provider-allocation pinning, review-not-refund for unresolved paid purchases, and clearing a journal when the main provisioning session had loaded a stale Order instance. The migration is verified against an empty PostgreSQL database and the schema/model diff remains clean.

### I69: محرک امن انتشار و نسخه / Release trigger and exact-SHA verification

- **Before:** the release workflow used a regex-like tag filter in a GitHub Actions glob field, queried workflow runs with `status=success`, and only validated the tag/version after the workflow started.
- **Problem:** ordinary `vX.Y.Z` tags may not match the glob as intended, and `success` is a conclusion rather than a run status in the Actions workflow-runs API. The release gate could fail to start or fail to find the successful CI run.
- **Action:** trigger on `v*`, let `check_release_version.py` enforce the strict canonical `vX.Y.Z` tag, query completed runs, and require a successful `push` run for the exact tag SHA plus ancestry from `origin/main`.
- **After:** a regression contract checks the broad tag trigger, main ancestry and exact-SHA successful CI predicate.

## منابع و ارجاع‌ها / References

- کد و تست‌های مرتبط در `apps/` و `scripts/`؛ سند فهرست: [00](00-DOCUMENTATION-INDEX.md).
