# Module Specification — Reports and Analytics

## 1. Responsibility

Reports provides read-only operational/business summaries and time series, including store sales, payment totals, breakdowns, dashboard charts and operational metrics. It is composed into admin and reseller/customer views according to authorization.

Primary areas: `modules.reports`, `kernel.models`, `core.metrics`, admin web reports feature.

## 2. Functional requirements

- **MEL-FR-REP-001:** Every report MUST declare its actor scope, tenant scope, currency grouping and time zone semantics.
- **MEL-FR-REP-002:** Monetary totals MUST never aggregate different currencies into one unqualified amount.
- **MEL-FR-REP-003:** Date filters MUST define inclusive/exclusive boundaries and UTC/local conversion explicitly.
- **MEL-FR-REP-004:** Large reports MUST paginate or aggregate asynchronously with bounded query cost.
- **MEL-FR-REP-005:** Report definitions MUST distinguish order totals, payment totals, wallet movements, revenue and commissions; these are not interchangeable.
- **MEL-FR-REP-006:** Dashboard metrics MUST label whether values are live, cached, delayed or reconciled.
- **MEL-FR-REP-007:** Admin-only reports MUST not be reachable through customer or reseller roles.
- **MEL-FR-REP-008:** Analytical queries MUST not mutate transactional records.

## 3. Acceptance scenarios

- Payment totals grouped by store and currency never combine IRT and another currency.
- Invalid date range returns a stable validation error.
- Reseller report query cannot include another store's rows.
- A delayed analytics snapshot displays its generated-at timestamp.
- Report query limits and pagination prevent unbounded scans.

## 4. Open decisions

Define canonical revenue recognition, timezone for business-day reports, retention/aggregation strategy, data freshness target and export permissions.
