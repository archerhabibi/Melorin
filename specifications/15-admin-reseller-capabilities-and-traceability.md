# Admin and Reseller Capabilities — Requirements and Traceability

## 1. Composition model observed in source

The admin API is a composition root under `/admin`; the previous monolithic router has been split into route families. The inspected composition imports:
- Admin accounts and overview/reporting
- Integrations and reseller administration
- Products, panels, panel admins, panel reconciliation/orphans
- Store VPN notices, live events, panel operations and monitoring
- Targets, capacity, templates and bundles
- Payments, orders, directory, tickets, manual tasks and broadcasts
- Reseller applications, settings, coupons and identity review/automation/persons
- Button styles and channel-join configuration

The reseller API is also a composition root. Route families include applications, store profile, panel profile, pricing, customers, broadcasts, accounts, store payments, credentials, usage, webhook endpoints and a versioned public API. The root module attaches family routes directly, preserving final paths and route ordering.

These are capability families, not a claim that every family has identical permissions or a complete CRUD surface.

## 2. Admin capability requirements

| ID | Capability | Functional requirements | Key controls / acceptance |
|---|---|---|---|
| ADM-001 | Operator identity and roles | Manage admin principals and their grants. | Every privileged action checks server-side permission; role changes are audited; last-admin lockout is prevented. |
| ADM-002 | Operational overview | Provide system/store/order/payment health views. | Metrics are read models; sensitive customer data is minimized. |
| ADM-003 | Catalog management | Manage products, bundles, prices, visibility and coupon policy. | Validate references and price invariants; record actor and before/after state. |
| ADM-004 | Panel registry | Register panel providers and panel admins. | Credentials encrypted; capability/health state explicit; never expose secrets in list/detail responses. |
| ADM-005 | Reconciliation and orphan handling | Compare local accounts with panel state and surface drift. | Reconciliation is idempotent; destructive actions require explicit confirmation and audit reason. |
| ADM-006 | Capacity and targets | Configure destinations, capacity sources, templates and allocation rules. | Prevent oversell; show source and freshness of capacity; fail closed on stale critical data. |
| ADM-007 | Payment review | Review manual payments, receipts and SMS matches. | Maker/checker policy for high-risk actions; immutable decision record; no double credit. |
| ADM-008 | Order operations | Inspect, retry, cancel, refund or resolve stuck orders. | State-machine transition validation; reason required for manual overrides; retry-safe operations. |
| ADM-009 | Directory and identity review | Resolve person/account identity and linking cases. | Never silently merge distinct people; preserve provenance and reversible audit trail. |
| ADM-010 | Support operations | Handle tickets and manual tasks. | Tenant/store visibility enforced; assignment and status transitions audited. |
| ADM-011 | Messaging | Create and operate broadcasts/notices. | Preview, audience estimate, consent/suppression rules, rate controls and delivery report. |
| ADM-012 | Platform governance | Manage feature flags, settings, integrations and channel-join policy. | Typed settings, secret redaction, scope-aware changes and audit trail. |
| ADM-013 | Reporting | Provide finance, reseller and operational reports. | Report definitions identify currency/time zone; totals reconcile to ledger; export permissions explicit. |

## 3. Reseller capability requirements

| ID | Capability | Functional requirements | Key controls / acceptance |
|---|---|---|---|
| RSL-001 | Application lifecycle | Apply, review, approve or reject reseller status. | Approval creates/updates a profile; debt limit is explicit; decision reason and actor recorded. |
| RSL-002 | Store profile | Manage reseller store branding and configuration. | Store ownership and scope checked on every mutation. |
| RSL-003 | Panel profile | Configure the reseller's panel-related settings. | Only permitted panel capabilities can be exposed; no direct secret leakage. |
| RSL-004 | Pricing | Configure reseller prices and package availability. | Price cannot bypass upstream floor/cost policy; changes versioned and auditable. |
| RSL-005 | Customer management | View/manage customers belonging to the reseller store. | StoreScope isolation; cross-store customer identifiers resolve as not found. |
| RSL-006 | Account operations | Inspect and operate accounts within reseller authority. | All panel-side operations use capability-aware adapters and idempotent jobs. |
| RSL-007 | Store payments | View payment/top-up and bank-SMS reconciliation state. | No wallet credit without verified authority; finance ledger remains single source of truth. |
| RSL-008 | Credentials | Issue/rotate/revoke reseller API credentials. | Show plaintext once; store only verifier/hash; support revocation and scopes. |
| RSL-009 | Usage | View store consumption and quota usage. | Define units and freshness; prevent cross-store aggregation leakage. |
| RSL-010 | Webhook endpoints | Configure reseller webhook destinations and subscriptions. | SSRF protections, signed delivery, retry/backoff, secret rotation, delivery history. |
| RSL-011 | Broadcasts | Communicate with the reseller's own audience. | Audience scoped to the store; preview and suppression controls. |
| RSL-012 | Public API | Provide versioned reseller API surface. | Explicit scopes, stable schemas/errors, idempotency, quotas, version/deprecation policy. |

## 4. Cross-cutting security requirements

- Every route family must declare an authorization policy at operation level; router-level tags are not security controls.
- Store ownership must be derived from authenticated context, not trusted from a body field.
- Admin grants and reseller permissions are separate concepts; reseller status must not imply platform-admin access.
- All credential/token fields must be excluded from logs, audit payloads, response schemas and error messages.
- External panel/gateway actions must be represented as durable operations with retry and reconciliation semantics.
- Every manual override must capture actor, reason, target entity, old/new state and correlation id.
- List/search/export operations need explicit row-level scope and maximum page/export limits.

## 5. Frontend/API parity

The admin web client has a feature-oriented React structure and typed API layer. The admin backend router has independently composed route families. A release gate must verify:
1. Every visible UI action maps to a documented API operation.
2. Every API operation exposed to an operator has a UI entry point or an intentional API-only designation.
3. Generated TypeScript types match the committed OpenAPI schema.
4. UI permission hiding is convenience only; backend authorization remains authoritative.
5. Error states, empty states, loading states, optimistic updates and destructive confirmation are specified.
6. A feature flag hiding a UI control does not replace server-side feature enforcement.

## 6. Requirements-to-code-to-tests traceability

Use this format for every requirement:

| Requirement | API operation | Application/use case | Domain rule | Persistence | Test |
|---|---|---|---|---|---|
| RSL-005 | **UNVERIFIED** exact route | customer query/use case **UNVERIFIED** | StoreScope | customers/person/store models | `tests/service/test_store_isolation.py` (related coverage; exact assertion mapping pending) |
| ADM-007 | payment review route family; exact operation **UNVERIFIED** | admin payments application **UNVERIFIED** | payment state transition / bank-SMS match | payments, attempts, SMS tables | payment review tests need exact mapping |
| ADM-006 | targets/capacity route families | allocation/capacity services | no oversell; freshness | servers, panels, bundles and capacity state | `tests/service/test_target_selection_db.py` and related capacity tests |

Do not treat a related test filename as proof that a requirement is covered. For every row, record the test function name and assertion that proves the requirement.

## 7. Next extraction tasks

- Enumerate every FastAPI route from the assembled app and capture method, path, operation_id, dependency graph, request/response schema and tags.
- For each admin and reseller route family, extract route function signatures and referenced service functions.
- Map each frontend API call to its backend operation and each screen action to a use case.
- Extract all permission predicates and store-scope predicates into an operation-level authorization matrix.
- Link every requirement to one or more exact test functions, not just filenames.
- Add CI checks for OpenAPI drift, orphan UI API calls, undocumented routes and untested critical finance/admin actions.
