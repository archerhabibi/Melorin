# Module Specification — VPN Accounts and Panel Integrations

## 1. Responsibility

VPN Accounts owns the platform's local view of customer VPN accounts, account inquiry, renewal policy, live refresh, returns, reconciliation and lifecycle coordination. Panel Integrations owns provider adapters and normalized capability/error contracts. Orders provisioning coordinates a paid order with remote account creation and compensation.

Primary code areas: `modules.vpn_accounts`, `modules.orders.provisioning`, `modules.panel_integrations`, `modules.panelops`, `domain.order_state`, `domain.renewal_policy`, `kernel.models.vpn`.

## 2. Adapter contract

A panel adapter exposes normalized account data and operations. Error classes distinguish:
- transient: timeout/5xx; retry may be possible;
- permanent: validation/authorization failure; manual correction required;
- unknown: remote side effect may have happened but result is uncertain; inspect/reconcile before retry.

Capabilities are explicit opt-ins. Core capabilities include suspend, extend, subscription URL and traffic reset; optional capabilities include nodes, device operations, bulk operations, admin governance, templates, queued plans, event source, infrastructure control and subscription probes.

## 3. Functional requirements

- **MEL-FR-VPN-001:** A paid order MUST provision only to a validated, sellable target/panel and persist remote reference plus normalized account state.
- **MEL-FR-VPN-002:** Account creation MUST be idempotent or protected by a stable remote correlation key where provider supports it.
- **MEL-FR-VPN-003:** On timeout/unknown create outcome, the platform MUST search/reconcile remote panel state before retrying creation.
- **MEL-FR-VPN-004:** Provider raw status MUST be preserved where operationally useful while normalized status is exposed consistently.
- **MEL-FR-VPN-005:** Adapter capabilities MUST be explicit and checked before operations; unsupported capability must fail predictably.
- **MEL-FR-VPN-006:** Customer account list/detail/refresh/renew/return MUST enforce user+store scope.
- **MEL-FR-VPN-007:** Renewal MUST lock the scoped account, revalidate eligibility after lock and prevent concurrent duplicate charges/provisioning.
- **MEL-FR-VPN-008:** Return policy MUST be centralized in domain/service code and exposed to clients from the same source of truth.
- **MEL-FR-VPN-009:** Panel sync MUST detect remote/local drift, missing remote account and orphan remote account; destructive cleanup requires explicit policy/approval.
- **MEL-FR-VPN-010:** Panel credentials MUST be encrypted, write-only and excluded from logs and customer payloads.
- **MEL-FR-VPN-011:** Hosted adapter egress MUST validate TLS, DNS resolution and destination IP policy; redirects must not bypass policy.
- **MEL-FR-VPN-012:** Every provider family MUST implement adapter contract tests, error mapping tests and capability tests.
- **MEL-FR-VPN-013:** Provider-specific fields MUST remain behind adapter boundaries; feature modules consume normalized models.
- **MEL-FR-VPN-014:** Panel operational actions MUST record actor, target, requested operation, result and correlation ID.

## 4. Provisioning sequence

1. Worker receives order-paid outbox event.
2. Load order and verify current paid/provisionable state.
3. Resolve target/panel and adapter capabilities.
4. Construct normalized account specification from immutable order snapshot.
5. Invoke remote create with bounded timeout.
6. On success, persist panel reference and account snapshot.
7. On transient error, retry under bounded backoff.
8. On permanent error, mark failure and invoke configured manual/auto-refund policy.
9. On unknown error, reconcile remote state before retry.
10. Emit order completed/delivery events only after local state is consistent.

## 5. Acceptance scenarios

- A provider lacking queued-renewal capability rejects queue mode without corrupting local state.
- A remote create timeout followed by an existing matching remote account is reconciled, not duplicated.
- A foreign account ID is indistinguishable from missing for customer requests and is not locked.
- A panel reporting raw `on_hold` maps to the documented normalized status while preserving raw value.
- A DNS answer that includes a private/reserved IP is refused in hosted egress policy.
- A panel with a disabled credential/capability cannot be used for an operation requiring that capability.
- A local account missing remotely is surfaced for reconciliation rather than silently recreated/deleted.

## 6. Open decisions

Define supported panel providers and version matrix, expected provider rate limits, private-network panel support, remote account naming policy, disaster recovery if a panel is lost, and whether panel operations require dual approval.
