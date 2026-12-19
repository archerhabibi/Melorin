# 23. ORM, relational model and baseline migration audit

## 1. Scope and evidence

This static audit compares the SQLAlchemy model registry under `apps/api/melorin/kernel/models/` with the single Alembic baseline `apps/api/alembic/versions/0001_initial_baseline.py`.

Files inspected:
- All 15 model modules imported by `apps/api/melorin/models.py`.
- `apps/api/alembic/env.py` and the baseline migration.
- `apps/api/tests/postgres/test_migration_baseline.py`.

This is a source-level structural audit. No PostgreSQL database was provisioned and no test suite was executed in this documentation pass.

## 2. Structural inventory

| Measure | Model source | Baseline migration | Static result |
|---|---:|---:|---|
| Tables | 82 | 82 | Counts match |
| Foreign-key declarations | 164 | 164 | Counts match |
| Model modules | 15 | One baseline | Registry imports all modules |

The model registry explicitly imports bundles, catalog, identity, loyalty, notifications, orders, payments, person, referral, stores, system, tickets, VPN, wallet and webhooks. The baseline creates all 82 tables. Its downgrade drops the same 82 tables in reverse dependency order.

Count parity is a useful sanity check, not a proof of column/index/constraint parity. The PostgreSQL integration test is the stronger intended verification mechanism.

## 3. Foreign-key delete policy inventory

The 164 ORM foreign keys break down as follows:

| ORM ondelete policy | Count | Interpretation |
|---|---:|---|
| Omitted (database default NO ACTION) | 143 | Parent deletion is rejected while referenced |
| CASCADE | 17 | Dependent rows are removed by the database |
| SET NULL | 4 | Historical/optional reference is detached |
| RESTRICT explicitly | 0 | No explicit RESTRICT declaration |

The predominance of NO ACTION is not automatically a defect. It can be a deliberate historical-data protection policy. However, the policy is implicit for 143 edges and must be documented by aggregate and lifecycle, rather than left to accidental database behavior.

### Recommended deletion policy by data class

- **Financial facts:** ledger transactions, ledger entries, payments, refund operations and posted commissions must be retained. Prefer NO ACTION plus compensating transactions and soft/archive state; never cascade-delete financial history.
- **Commercial history:** orders and order-state transitions should survive product, bundle, user and store lifecycle changes. Use snapshots and deactivation/archival rather than destructive cascades.
- **Operational ephemeral data:** retry attempts, temporary delivery attempts and derived panel state may be cascade candidates, but only after explicit retention and incident-forensics requirements are defined.
- **Join/configuration data:** bundle membership and store-specific catalog mappings are plausible cascade candidates when the parent is intentionally deleted and no historical order depends on them.
- **Optional provenance:** SET NULL is appropriate only where the referencing row remains meaningful without the source identity; record a durable snapshot if the source is important for audit.

Every FK should have an explicit decision recorded in a relationship catalog: owner aggregate, optionality, delete behavior, retention rule, and whether deletion is allowed in production.

## 4. ORM relationship strategy

Only two SQLAlchemy `relationship()` declarations were found across the 15 model modules:

- `User.identities` → `Identity.user`, using `back_populates`.
- `Identity.user` → `User.identities`, using `back_populates` and select-in loading on the collection.

The rest of the model graph is expressed through FK columns rather than ORM navigation properties. This can be a valid deliberate architecture: repositories and explicit queries control joins and loading, avoiding implicit lazy-load behavior. It also means the project should not rely on ORM cascade or object-graph persistence for most aggregates.

Requirements if this strategy is retained:
1. Treat repositories/query services as the only supported way to traverse cross-aggregate references.
2. Keep SQLAlchemy entities out of API response serialization; map to explicit DTOs.
3. Prohibit accidental implicit I/O and N+1 queries; use explicit joins/select-in query plans.
4. Define aggregate ownership in application/domain documentation; FK direction alone does not establish lifecycle ownership.
5. Add repository tests for eager loading, row locking, tenant scoping and transaction boundaries.

If navigation relationships are added later, define loading strategy and cascade semantics explicitly. Do not add `cascade="all, delete-orphan"` merely to make object deletion convenient, especially around financial, identity and order history.

## 5. Cycles and deferred constraints

The Orders model contains an FK from `orders.vpn_account_id` to `vpn_accounts.id` with `use_alter=True`. This is a deliberate cycle-breaking hint because VPN accounts also reference orders. The baseline must create/drop this edge in an order that is valid for PostgreSQL, including any separately emitted ALTER TABLE operation.

Requirements:
- Keep cycle handling explicit and covered by empty-database upgrade and downgrade tests.
- Avoid adding new cyclic FKs without a written lifecycle reason.
- Consider whether the order-to-account link is truly needed as a hard FK, or whether the account's source-order reference plus an application invariant is sufficient.
- Test both initial creation and teardown on the production PostgreSQL major version.

## 6. Baseline migration and verification design

The baseline migration docstring says it creates the complete current schema on an empty database, including:
- all tables, indexes and constraints declared by model metadata;
- `order_number_seq` and `ticket_number_seq`;
- append-only guards for `account_link_audits`, `ledger_entries` and `ledger_transactions`;
- default provisioning retry settings.

The PostgreSQL integration test is designed to:
1. Create a scratch database.
2. Run `alembic upgrade head`.
3. Import `melorin.models` and compare the live database with `Base.metadata` using Alembic `compare_metadata` with type comparison enabled.
4. Assert required sequences, triggers and system-setting seed rows.
5. Re-run upgrade, downgrade to base, and upgrade again.
6. Attempt ledger-history mutation and duplicate-reversal attacks, expecting append-only trigger and unique-constraint failures.

**Important execution condition:** the whole integration module is skipped unless `TEST_PG_ADMIN_URL` is set. Therefore, a green default CI run does not by itself prove the PostgreSQL baseline test executed. The CI workflow must provision PostgreSQL and set this variable in a required job, or run the test in a dedicated protected environment.

## 7. Findings and recommendations

### F-23-01 — PostgreSQL migration verification is wired into the CI workflow, but this PR run is not yet evidenced
**Severity: Low (execution evidence gap, not a source configuration defect).**

The CI workflow defines PostgreSQL 16 as a service and the integration-test step explicitly sets `TEST_PG_ADMIN_URL`. This means the baseline test is included in the configured CI path, rather than relying only on a developer's local environment. The test itself still has a skip guard, so a separate run result is the evidence that it actually executed.

**Required verification:** confirm the `quality-suite` job is a required branch-protection check and inspect its run for this PR. Do not treat an empty workflow-run listing as a pass. Keep the explicit PostgreSQL test invocation and fail CI if it is skipped.

### F-23-02 — Delete semantics are mostly implicit
**Severity: Medium (data lifecycle ambiguity).**

143 of 164 FKs omit `ondelete`. NO ACTION is safer than accidental cascade for history, but the intended policy is not explicit at the domain level.

**Required change:** create a machine-readable FK lifecycle inventory and explicitly set `ondelete` for every FK after reviewing retention and aggregate ownership. Do not mass-rewrite defaults without a data-retention decision.

### F-23-03 — ORM navigation is intentionally sparse but undocumented as a contract
**Severity: Low/Medium (maintainability).**

Only the User/Identity bidirectional relationship is declared. This may be an intentional explicit-query architecture, but future contributors could assume relationship navigation or add unsafe cascades.

**Required change:** document the repository/query boundary and prohibit generic ORM graph serialization/deletion.

### F-23-04 — One explicit cyclic FK requires dedicated lifecycle coverage
**Severity: Medium (migration and deletion complexity).**

The order/account relationship uses `use_alter=True`, while the reverse reference is also present. The baseline and teardown must preserve valid dependency order.

**Required change:** retain a PostgreSQL test for upgrade, downgrade and re-upgrade; review whether both FK directions are necessary.

### F-23-05 — Count parity does not prove schema parity
**Severity: Medium (audit limitation).**

The static count of 82 tables and 164 FKs matches, but counts do not validate column types, nullability, defaults, indexes, partial predicates, constraint expressions, names, deferrability or trigger definitions.

**Required change:** treat the live PostgreSQL `compare_metadata` result and explicit sequence/trigger/seed assertions as the acceptance gate. Store a CI artifact containing migration revision, PostgreSQL version and schema diff result.

## 8. Acceptance criteria

- [x] CI workflow provisions PostgreSQL 16 and sets `TEST_PG_ADMIN_URL` for the integration test step.
- [ ] The migration-baseline test is evidenced as executed (not skipped) in this PR's required CI run.
- [ ] `quality-suite` is confirmed as a required branch-protection check.
- [ ] Empty-database upgrade creates the full schema without manual intervention.
- [ ] Alembic metadata diff is empty, including types and indexes supported by the comparator.
- [ ] Required sequences, append-only triggers and default settings exist.
- [ ] Upgrade → downgrade → upgrade succeeds.
- [ ] Ledger update/delete and duplicate reversal attacks fail for the expected database constraints.
- [ ] Every FK has a reviewed owner, optionality, delete policy and retention rule.
- [ ] Repository boundaries and the intentionally sparse ORM relationship strategy are documented.
- [ ] Order/VPN FK cycle is covered by PostgreSQL lifecycle tests.

## 9. Next audit targets

1. Compare every column definition and constraint expression between metadata and migration, beyond counts.
2. Review uniqueness scopes and partial unique indexes for tenant isolation and race safety.
3. Review all nullable FKs for orphan semantics and whether nulling destroys required provenance.
4. Review indexes against real query predicates and ordering, including composite tenant-first indexes.
5. Trace each aggregate's deletion/archive path through services and admin endpoints.
6. Inspect CI workflow configuration to establish whether the PostgreSQL integration test is actually mandatory.
