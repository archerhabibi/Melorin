# 20. Admin API: selected operation catalog and control-plane requirements

## Scope and evidence

This is a source-derived, selected operation catalog extracted from ten Admin route-family modules on `spec/code-derived-requirements`. All listed families declare an `/admin` router prefix. The application adds the global API prefix documented in document 16. This is not a complete Admin API manifest: the Admin composition root also includes panel reconciliation, panel orphan handling, panel operations/monitoring, targets, capacity, templates, broadcasts, identity review/persons/automation, channel join, button styles, and reporting families. Those remain to be extracted operation by operation.

## Selected route inventory

### Admin identity and governance

| Method | Admin-local path | Handler |
|---|---|---|
| GET | `/me` | `admin_me` |
| GET | `/admins/roles` | `admin_roles` |
| GET | `/admins` | `list_admins` |
| POST | `/admins` | `invite_admin` |
| PATCH | `/admins/{admin_id}` | `patch_admin` |
| POST | `/admins/{admin_id}/reset-access` | `reset_admin_access` |
| POST | `/admins/{admin_id}/revoke-sessions` | `revoke_admin_sessions` |
| DELETE | `/admins/{admin_id}` | `remove_admin` |
| GET | `/feature-flags` | `list_flags` |
| PUT | `/feature-flags/{key}` | `update_flag` |
| GET | `/settings` | `settings` |
| PUT | `/settings/{key:path}` | `update_setting` |
| GET | `/audit` | `audit_log` |

### Catalog and bundles

| Method | Admin-local path | Handler |
|---|---|---|
| POST | `/products` | `create_product` |
| GET | `/products` | `list_products` |
| PATCH | `/products/{product_id}` | `update_product` |
| GET | `/products/{product_id}/availability` | `get_availability` |
| POST | `/products/{product_id}/availability` | `set_availability` |
| DELETE | `/products/{product_id}` | `delete_product` |
| GET | `/bundles` | `list_bundles` |
| POST | `/bundles` | `create_bundle` |
| PATCH | `/bundles/{bundle_id}` | `update_bundle` |
| GET | `/bundles/{bundle_id}/products` | `list_bundle_products` |
| PUT | `/bundles/{bundle_id}/products/{product_id}` | `set_bundle_product` |
| DELETE | `/bundles/{bundle_id}/products/{product_id}` | `remove_bundle_product` |
| GET | `/bundle-products/unassigned` | `unassigned_products` |
| PUT | `/bundles/{bundle_id}/stores/{store_id}` | `set_bundle_store` |
| DELETE | `/bundles/{bundle_id}` | `delete_bundle` |

### Panel and server registry

| Method | Admin-local path | Handler |
|---|---|---|
| POST | `/panels` | `create_panel` |
| GET | `/panels` | `panels` |
| PATCH | `/panels/{panel_id}` | `update_panel` |
| POST | `/panels/{panel_id}/state` | `set_panel_state` |
| DELETE | `/panels/{panel_id}` | `delete_panel` |
| POST | `/panels/{panel_id}/health` | `panel_health` |
| GET | `/servers` | `servers` |
| POST | `/servers` | `create_server` |
| PATCH | `/servers/{server_id}` | `update_server` |
| POST | `/servers/{server_id}/state` | `set_server_state` |
| DELETE | `/servers/{server_id}` | `delete_server` |

### Payments, receipts and bank SMS

| Method | Admin-local path | Handler |
|---|---|---|
| GET | `/payment-destinations` | `payment_destinations` |
| PUT | `/payment-destinations/{provider}` | `put_payment_destination` |
| GET | `/payments` | `payments` |
| GET | `/payments/{payment_id}/receipt` | `payment_receipt` |
| GET | `/payments/{payment_id}/receipt-duplicates` | `payment_receipt_duplicates` |
| POST | `/payments/{payment_id}/review` | `review_payment` |
| POST | `/payments/{payment_id}/reconcile-create` | `reconcile_payment_create` |
| POST | `/payments/{payment_id}/refund` | `refund_payment` |
| GET | `/stores/{store_id}/bank-sms` | `bank_sms_overview` |
| PUT | `/stores/{store_id}/bank-sms/source` | `bank_sms_save_source` |
| POST | `/stores/{store_id}/bank-sms/token` | `bank_sms_rotate_token` |
| POST | `/stores/{store_id}/bank-sms/reconcile` | `bank_sms_reconcile` |
| POST | `/stores/{store_id}/bank-sms/{sms_id}/link` | `bank_sms_link` |
| POST | `/stores/{store_id}/bank-sms/{sms_id}/ignore` | `bank_sms_ignore` |
| GET | `/stores/{store_id}/receipt-review` | `receipt_review_queue` |
| PUT | `/stores/{store_id}/receipt-review/settings` | `receipt_review_settings` |
| POST | `/stores/{store_id}/receipt-review/{payment_id}` | `receipt_review_resolve` |
| GET | `/stores/{store_id}/receipt-duplicates/settings` | `receipt_dup_settings` |
| PUT | `/stores/{store_id}/receipt-duplicates/settings` | `receipt_dup_save_settings` |

### Orders, directory, support and reseller governance

| Method | Admin-local path | Handler |
|---|---|---|
| GET | `/orders` | `orders` |
| POST | `/orders/{order_id}/retry` | `retry_order` |
| POST | `/orders/{order_id}/manual-review` | `review_order` |
| POST | `/orders/{order_id}/refund` | `refund_order` |
| POST | `/orders/{order_id}/attach-account` | `attach_account` |
| GET | `/users` | `users` |
| GET | `/stores` | `stores` |
| GET | `/stores/{store_id}/reseller-prices` | `reseller_store_prices` |
| PATCH | `/stores/main` | `rename_main_store` |
| GET | `/vpn-accounts` | `vpn_accounts` |
| GET | `/tickets` | `tickets` |
| GET | `/tickets/{ticket_id}` | `ticket_detail` |
| PATCH | `/tickets/{ticket_id}` | `update_ticket` |
| POST | `/tickets/attachments` | `ticket_upload_attachment` |
| GET | `/tickets/{ticket_id}/messages/{message_id}/attachment` | `ticket_message_attachment` |
| POST | `/tickets/{ticket_id}/messages` | `ticket_reply` |
| PATCH | `/tickets/{ticket_id}/messages/{message_id}` | `ticket_edit_message` |
| GET | `/reseller-applications` | `applications` |
| POST | `/reseller-applications/{application_id}/review` | `review_application` |
| POST | `/reseller-applications/{application_id}/verify-bot` | `verify_application_bot` |
| PUT | `/reseller-stores/{store_id}/api` | `toggle_reseller_api` |

## Required Admin control-plane contracts

### 1. Authorization and privilege boundaries

- Every operation must declare a stable permission code and a resource scope; the generic `admin` role must not imply unrestricted access to financial, identity, security, and infrastructure actions.
- Separate read, create, update, destructive, approval, refund, credential-rotation, and session-revocation permissions.
- Enforce authorization in application use cases, not only in UI visibility or router-level dependencies.
- Admin access must be auditable with actor, target, action, reason, correlation ID, timestamp, and before/after diff where safe.
- Support explicit break-glass access with time bounds, justification, elevated audit severity, and post-action review where applicable.

### 2. High-risk actions

| Action | Required contract |
|---|---|
| Admin invite / role update / remove | Invitation expiry and single use; prohibit privilege escalation; prevent removal of the final required super-admin; revoke affected sessions on role downgrade/removal. |
| Reset access / revoke sessions | Require explicit target identity and reason; revoke refresh-token families and relevant sessions; publish audit event. |
| Product and bundle mutation | Validate price/currency, availability windows, store applicability, reseller eligibility, and active-order compatibility. Avoid hard delete where historical orders reference the item. |
| Panel/server state and deletion | Model maintenance/draining/disabled states; reject new allocations while draining; preserve assignments and historical operations; require explicit orphan/reconciliation handling before destructive removal. |
| Payment review/reconcile/refund | Use idempotent commands; enforce payment/order/ledger invariants; distinguish review decision from money movement; never call external provider while holding database locks. |
| Bank SMS token rotation | Encrypt credentials at rest, show secret once, revoke prior credential safely, audit rotation, and never echo tokens in logs or read APIs. |
| Ticket attachment and reply | Validate MIME/content/size, malware-scan where available, authorize both ticket and attachment access, and use private non-guessable object keys. |
| Reseller application approval | Enforce state machine and uniqueness; validate verified domain/bot ownership; create store/profile atomically; prevent duplicate approval side effects. |
| Feature flags/settings | Validate key/type/schema and scope; record actor/reason; protect secrets from ordinary settings read; support rollback and effective-value explanation. |

### 3. Query and response behavior

- List endpoints need bounded pagination, deterministic ordering, stable filters, and explicit total/next-page semantics.
- Detail and mutation endpoints must enforce object-level authorization and avoid cross-store identifier probing.
- Financial list and detail responses must expose immutable identifiers, currency, amount units, status, timestamps, and linked ledger/order references consistently.
- State-changing commands should return the resulting state plus an operation/correlation identifier; asynchronous work must expose status and retryability.
- File/receipt endpoints must use private access, explicit content type, cache policy, size limits, and audit events for sensitive downloads.

## Acceptance scenarios

- An admin with read-only payment permission can inspect a payment but cannot approve, reconcile, or refund it.
- Removing or downgrading an admin revokes their active sessions and cannot leave the system without a viable top-level administrator.
- A panel in draining state receives no new allocation, while existing accounts remain manageable.
- Repeating the same refund command with the same idempotency key cannot create a second ledger movement.
- A bank SMS credential is not returned by GET after it has been stored or rotated.
- A support agent cannot fetch an attachment by guessing its ID from a ticket they cannot access.
- Approving the same reseller application twice does not create duplicate stores, profiles, or provisioning side effects.
- A settings change records who changed it, why, its scope, and the previous effective value.

## Remaining work

1. Extract the remaining Admin route families and their permission dependencies.
2. For every operation, extract Pydantic request/response schema, status codes, headers, query/path constraints, dependency graph, and service call graph.
3. Build a generated route registry from the imported FastAPI app and compare it to this source catalog.
4. Trace each sensitive operation through application service, repository transaction boundary, audit, event/outbox, and tests.
5. Execute authorization matrix tests, payment/refund idempotency tests, panel-drain tests, and attachment access tests against PostgreSQL.
