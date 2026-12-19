# Module Specification — Administration and Governance

## 1. Responsibility

Admin is the platform control plane. It composes route families for administrators, overview, reports, catalog, panels, panel admins, reconciliation/orphans, live events, panel operations/monitoring, targets/capacity/templates, payments, orders, directory, tickets, reseller applications, settings, coupons, identity reviews and automation.

Primary areas: `modules.admin`, `modules.panelops`, `modules.reports.admin_router`, `domain.admin_access`, `core.deps`, `core.audit`, `core.flags`.

## 2. Authorization model

Admin access requires a verified privileged user and admin-channel session, TOTP, optional user IP allowlist and optional global admin IP allowlist. Admin roles/areas determine read/write access. A privileged user using customer channels does not automatically receive admin permissions.

## 3. Functional requirements

- **MEL-FR-ADM-001:** Every admin endpoint MUST declare the permission area and read/write level it requires.
- **MEL-FR-ADM-002:** Admin route composition MUST not bypass the common admin guard.
- **MEL-FR-ADM-003:** Admin user management MUST support invite, activation/deactivation, role/area assignment and credential lifecycle.
- **MEL-FR-ADM-004:** High-risk actions MUST require explicit confirmation and record actor, target, reason and result.
- **MEL-FR-ADM-005:** Panel management MUST separate configuration, credential management, capability discovery and operational actions.
- **MEL-FR-ADM-006:** Bulk operations MUST be bounded, resumable, observable and idempotent per target item.
- **MEL-FR-ADM-007:** Reconciliation/orphan workflows MUST distinguish local-only, remote-only and drifted resources and avoid automatic destructive cleanup without policy.
- **MEL-FR-ADM-008:** Feature flags MUST support global/store/channel scope and emergency disablement of critical workflows.
- **MEL-FR-ADM-009:** Integration settings MUST validate schemas and expose secret values write-only.
- **MEL-FR-ADM-010:** Audit views MUST support pagination/filtering without exposing sensitive payloads.
- **MEL-FR-ADM-011:** Admin dashboards MUST distinguish live provider state, cached/local projection and last successful refresh time.
- **MEL-FR-ADM-012:** Permission changes, admin demotion and TOTP reset MUST take effect for existing sessions promptly.

## 4. Operational governance requirements

- Panel access and admin accounts should follow least privilege.
- Reconciliation actions must be reversible where possible.
- Settings drift should show expected vs observed values and identify whether remediation is safe.
- Bulk actions should expose progress, skipped/failing items, retryability and a final summary.
- Emergency flags should have owner, reason, timestamp and automatic expiry option for temporary maintenance.
- Admin APIs should rate-limit destructive operations and protect against CSRF/session misuse.

## 5. Acceptance scenarios

- Admin customer-channel token cannot invoke a privileged endpoint.
- Admin without TOTP is denied even when the account retains super-admin flag.
- Admin role lacking write permission can view but cannot mutate its area.
- Bulk operation worker crash resumes safely without duplicate destructive side effects.
- A panel reconciliation action records before/after state and the initiating admin.
- A disabled purchase flag blocks checkout consistently across web and Telegram channels.

## 6. Open decisions

Define permission matrix by role/area, dual control for financial or infrastructure operations, approval workflow, break-glass access, audit retention and administrator separation of duties.
