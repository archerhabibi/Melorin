# Module Inventory and Source Trace Map

This is the first-pass inventory from the recursive Git tree on 2026-12-02. It maps code areas to specification documents. It is not a substitute for a symbol-by-symbol call graph or complete endpoint/data dictionary.

| Code area | Responsibility | Specification |
|---|---|---|
| `melorin.domain` | Pure business policies and invariants | `01-system-architecture.md`, `02-cross-cutting-requirements.md` |
| `melorin.kernel.models` | ORM schema grouped by domain | `03-data-and-migration-requirements.md` |
| `melorin.core` | Shared infrastructure, security, tenancy, UoW, outbox, integrations | `01-system-architecture.md`, `02-cross-cutting-requirements.md` |
| `modules.identity` + account_linking | Authentication, identities, sessions, person merge | `modules/identity-and-access.md` |
| `modules.catalog` + allocation | Products, bundles, offers, prices, targets and coupons | `modules/catalog-and-checkout.md` |
| `modules.orders` | Checkout, transitions, provisioning, delivery, refunds, returns | `modules/catalog-and-checkout.md`, `modules/vpn-and-panel-integrations.md` |
| `modules.payments` + adapters + bank_sms | Payment intent, callback, receipt, OCR, bank-SMS | `modules/payments-and-finance.md` |
| `modules.wallet` | Double-entry ledger and wallet projection | `modules/payments-and-finance.md` |
| `modules.vpn_accounts` | Account lifecycle, inquiry, renewals, returns and sync | `modules/vpn-and-panel-integrations.md` |
| `modules.panel_integrations` | Provider adapters, capabilities and normalized panel contract | `modules/vpn-and-panel-integrations.md` |
| `modules.panelops` | Panel governance, operations, reconciliation, bulk work and store operations | `modules/vpn-and-panel-integrations.md`, `modules/admin-and-governance.md` |
| `modules.reseller` | Applications, store profile, pricing, owner APIs, bot bindings | `modules/stores-and-resellers.md` |
| `modules.admin` | Admin route families and control-plane workflows | `modules/admin-and-governance.md` |
| `modules.loyalty` | Program, earning, ledger, tiers, rewards and redemption | `modules/loyalty-and-referrals.md` |
| `modules.referral` | Attribution, commission and settlement | `modules/loyalty-and-referrals.md` |
| `modules.notifications`, `broadcast`, `eventcenter` | User communication and event routing | `modules/communications-and-support.md` |
| `modules.tickets` | Support ticket lifecycle | `modules/communications-and-support.md` |
| `modules.reports` | Business and operational reporting | `modules/reports-and-analytics.md` |
| `modules.webhooks` | Store-owned outbound webhook endpoints and deliveries | `modules/webhooks-and-integrations.md` |
| `modules.channel_gate` | Store/channel access gate | `modules/communications-and-support.md`, `modules/stores-and-resellers.md` |
| `melorin.worker` | Outbox handlers, scheduled jobs, backup and maintenance | `modules/workers-and-scheduling.md`, `operations/runtime-and-delivery.md` |
| `apps/admin-web` | Admin browser application | `applications/web-clients.md` |
| `apps/store-web` | Store/customer browser application | `applications/web-clients.md` |
| `apps/telegram-main` | Main Telegram bot runner and handlers | `applications/telegram-clients.md` |
| `apps/telegram-reseller` | Multi-store reseller bot runner and supervisor | `applications/telegram-clients.md`, `modules/stores-and-resellers.md` |
| `packages/api-client` | Typed/generated API client and OpenAPI schema | `applications/web-clients.md` |
| `packages/web-kit` | Shared web auth/widgets and client helpers | `applications/web-clients.md` |
| `scripts`, `infra`, `.github/workflows`, Docker Compose | Install, deploy, security, backups, monitoring and CI | `operations/runtime-and-delivery.md` |
| `apps/api/tests`, `apps/store-web/tests`, `e2e` | Unit, service, contract, integration and browser verification | `quality/verification-and-traceability.md` |

## Module-level decomposition still required

The current module specifications describe module boundaries and principal use cases. A second pass should split large modules into independent specifications where they contain distinct business aggregates or operational lifecycles:
- Payments: gateway intents/callbacks, manual receipts/OCR, bank-SMS, refunds.
- Panel operations: governance, infrastructure operations, reconciliation/orphans, bulk execution, backup.
- Identity: authentication, identity provider adapters, account linking, person consolidation, admin team.
- Admin: one specification per route family and permission area.
- Reseller: onboarding, store profile/branding, pricing, customers/accounts, payments, API keys and webhook management.
- VPN: account inquiry, lifecycle, renewal, return, sync/reconciliation and device/account tools.
- Communications: notifications, Event Center, broadcasts, support tickets and Telegram UX.
- Loyalty/referral: program configuration, point ledger, tiers/rewards, referral attribution and commission settlement.

Each split should be based on actual service/data ownership, not merely file count.
