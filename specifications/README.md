# Melorin — Code-Derived Engineering Specification

**Baseline:** `main` at `d35107cf929ed7f8a7acc829ce27fa34998a52b7` (2026-12-02 inspection)  
**Status:** Initial specification; requirements are reconstructed from implementation, not product interviews.  
**Normative language:** MUST / MUST NOT / SHOULD / MAY indicate requirement strength.

## Purpose and evidence policy

This specification records what the code actually implements, the contracts implied by its relationships, and the target requirements needed to make those contracts explicit and testable. Existing narrative documentation is deliberately not used as evidence for product behavior. Source code, ORM models, router composition, adapters, worker jobs, deployment configuration and executable tests are the evidence base.

A behavior is marked:
- **Implemented** — supported by direct implementation evidence.
- **Partially implemented** — a code path exists but important guarantees, edge cases or lifecycle handling are incomplete or not consistently enforced.
- **Target requirement** — recommended behavior that should become an explicit acceptance criterion.
- **Open decision** — cannot be safely decided from code alone.

The presence of a test is evidence of an asserted contract, not proof that the contract is complete or correct. Likewise, a route or model is not proof of a complete user-facing feature.

## Repository baseline and observed shape

The inspected Git tree contains 1,343 files across 119 directories. The API package contains approximately 399 Python source files and 321 test files. The repository includes:
- FastAPI/SQLAlchemy asynchronous Core API;
- domain rules and ORM kernel models;
- feature modules for identity, catalog, orders, payments, wallet, VPN accounts, panels, reseller operations, loyalty, referral, tickets, notifications, reports, webhooks and administration;
- ARQ/Redis worker and a database-backed transactional outbox;
- main Telegram bot and multi-store reseller Telegram bot supervisor;
- admin web and customer/store web applications;
- generated/typed API client and shared web kit;
- Docker-based runtime, backup/restore and CI/deployment automation.

The API's dependency contracts are declared in `apps/api/pyproject.toml` using Import Linter. The schema currently has one baseline Alembic migration file (`0001_initial_baseline.py`); this is an important migration-governance concern, not proof that the database has only one schema change in its history.

## Specification map

| Document | Scope |
|---|---|
| `00-product-requirements.md` | Product scope, actors, capabilities and cross-domain business requirements |
| `01-system-architecture.md` | Runtime topology, layers, boundaries and dependency direction |
| `02-cross-cutting-requirements.md` | Security, tenancy, consistency, errors, observability and quality |
| `03-data-and-migration-requirements.md` | Data ownership, persistence, ledger, outbox and schema evolution |
| `04-module-inventory-and-trace-map.md` | Source module inventory and mapping to specifications |
| `05-api-route-inventory.md` | API route map, operation contract requirements and extraction backlog |
| `06-domain-data-dictionary.md` | ORM model inventory, field summaries and persistence ownership |
| `07-critical-workflows.md` | Checkout, payment, provisioning, refund and consolidation workflows |
| `08-identity-tenancy-and-access.md` | Identity graph, session, authorization and tenant isolation requirements |
| `09-target-architecture-and-module-contracts.md` | Target bounded contexts, dependency rules, UoW and event registry |
| `10-redesign-migration-roadmap.md` | Clean-slate redesign plan, increments, release gates and decision log |
| `11-verification-inventory-and-traceability.md` | Existing test inventory and critical requirement-to-test map |
| `12-api-contracts-commerce-finance.md` | Source-verified commerce, top-up, receipt, SMS and wallet API contract subset |
| `13-finance-ledger-and-payment-invariants.md` | Ledger invariants, payment/refund lifecycle and failure recovery requirements |
| `14-persistence-constraints-and-relational-map.md` | Source-verified order/payment/wallet relational constraints and ER map |
| `15-admin-reseller-capabilities-and-traceability.md` | Admin/reseller capability requirements and UI/API/security traceability |
| `16-api-route-manifest-and-auth-boundaries.md` | Application router composition, route-family manifest and security boundaries |
| `17-baseline-schema-inventory-and-extraction-contract.md` | Exact 82-table baseline inventory, migration-level counts and metadata export requirements |
| `modules/identity-and-access.md` | User, person, identity, sessions, admin authentication and account linking |
| `modules/catalog-and-checkout.md` | Products, bundles, allocation, quotes, coupons and order lifecycle |
| `modules/payments-and-finance.md` | Payment providers, top-ups, receipts, bank SMS, wallet and ledger |
| `modules/vpn-and-panel-integrations.md` | VPN lifecycle, provisioning, panel adapters, reconciliation and operations |
| `modules/stores-and-resellers.md` | Stores, reseller onboarding, store configuration, owner API and bot ownership |
| `modules/admin-and-governance.md` | Admin control plane, RBAC, panel operations, audit and feature flags |
| `modules/communications-and-support.md` | Telegram channels, notifications, Event Center, broadcasts and tickets |
| `modules/loyalty-and-referrals.md` | Loyalty programs, tiers, rewards, referrals and commission settlement |
| `modules/reports-and-analytics.md` | Operational and business reporting |
| `modules/webhooks-and-integrations.md` | Outbound webhooks, integration configuration and external service contracts |
| `modules/workers-and-scheduling.md` | Outbox processing, ARQ jobs, retries, locks and scheduled work |
| `applications/web-clients.md` | Admin UI, customer/store UI, API client and web kit |
| `applications/telegram-clients.md` | Main bot, reseller bot and supervisor |
| `operations/runtime-and-delivery.md` | Containers, deployment, backup/restore, monitoring and release gates |
| `quality/verification-and-traceability.md` | Test strategy, acceptance criteria and requirement-to-code traceability |

## Traceability conventions

Every requirement receives a stable identifier:
- `MEL-FR-<AREA>-NNN`: functional requirement;
- `MEL-BR-<AREA>-NNN`: business rule;
- `MEL-NFR-<AREA>-NNN`: non-functional requirement;
- `MEL-INT-<AREA>-NNN`: integration contract;
- `MEL-DATA-<AREA>-NNN`: data/invariant requirement;
- `MEL-OPS-<AREA>-NNN`: operational requirement;
- `MEL-SEC-<AREA>-NNN`: security requirement.

Each requirement should ultimately link to implementation symbols, API operation, persistence model, test case and acceptance evidence. Where exact evidence has not yet been exhaustively mapped, the document names the primary source area and marks the trace as pending rather than inventing a line-level reference.

## Scope limitations and open decisions

Code cannot establish target market, supported jurisdictions, commercial pricing policy, service-level objectives, privacy retention periods beyond explicit implementation, payment-provider business agreements, expected scale, support staffing or legal obligations. These remain product-owner decisions. The specification distinguishes those decisions from current implementation facts.

All changes in this branch are documentation-only. No application source files, migrations, tests or runtime configuration are modified. The specification is kept separate from the existing product baseline until reviewed and accepted.
- [18. Baseline column-level inventory](18-baseline-column-level-inventory.md)
- [19. Identity API operation catalog](19-identity-api-operation-catalog.md)
- [20. Admin API operation catalog](20-admin-api-operation-catalog.md)
- [21. Reseller API operation catalog](21-reseller-api-operation-catalog.md)

- [22. Commerce and finance API contracts](22-commerce-finance-api-contracts.md)
- [23. ORM, relational model and baseline migration audit](23-orm-relational-model-and-migration-audit.md)
- [24. Database constraints, indexes and tenant-isolation audit](24-database-constraints-indexes-and-tenant-isolation-audit.md)
