# Module Specification — Webhooks and External Integrations

## 1. Responsibility

This module covers store-owned outbound webhooks and configurable external services including payment providers, VPN panels, Google/Telegram identity, SMTP, OCR and S3-compatible backups. Each integration must have a narrow contract, explicit secret handling, health status and failure policy.

Primary areas: `modules.webhooks`, `modules.payments.adapters`, `modules.panel_integrations.adapters`, `core.integrations`, `core.http`, `core.crypto`.

## 2. Outbound webhooks

- **MEL-INT-WH-001:** Endpoint creation MUST validate URL scheme, DNS and resolved IP addresses against SSRF policy.
- **MEL-INT-WH-002:** Delivery MUST connect to an address that was validated, or revalidate at connection time to close DNS rebinding gaps.
- **MEL-INT-WH-003:** Payload MUST be signed with a per-endpoint secret and include stable event ID, event type and timestamp.
- **MEL-INT-WH-004:** Delivery MUST have bounded total deadline, retry schedule, attempt count and terminal/dead-letter state.
- **MEL-INT-WH-005:** Endpoint secret MUST be shown once at creation/rotation and stored encrypted.
- **MEL-INT-WH-006:** Endpoint event subscription MUST be validated against a finite supported event catalog.
- **MEL-INT-WH-007:** Endpoint disablement MUST stop new deliveries while preserving history and controlled re-enable behavior.
- **MEL-INT-WH-008:** A receiver retry MUST be idempotent using event ID; delivery is at-least-once, not exactly-once.

## 3. Integration configuration

- Config is disabled by default where optional and enabled through admin settings.
- Secret-bearing configuration is encrypted and never returned in clear text.
- A panel-saved configuration may override legacy environment configuration; source precedence must be explicit and eventually migrated away from ambiguous dual sources.
- Integrations need schema validation, connectivity diagnostics, last-success/last-failure state and rotation support.
- Configuration changes must be audited without including secret values.

## 4. Acceptance scenarios

- Webhook URL resolving to loopback/private/link-local/multicast/reserved addresses is rejected.
- DNS answer changes between validation and delivery cannot redirect a request into an internal service.
- Webhook receiver timeout results in retry with same event ID and signature semantics.
- A disabled payment provider still allows existing payment verification/refund where required.
- Rotating an integration secret does not expose the previous/new secret in logs or audit payloads.
- A provider adapter missing a required method fails contract tests before release.

## 5. Open decisions

Define supported webhook event versions, signature algorithm/header, receiver retry windows, endpoint ownership transfer, provider certification matrix and data-processing agreements.
