# Module Specification — Communications and Support

## 1. Responsibility

Communications spans Telegram transport runners, Core Telegram auth adapters, notifications, Event Center, broadcast delivery, support tickets and user-facing messaging policy. Runners render and transport; Core decides authorization, content policy, destination, deduplication and durable delivery.

Primary areas: `channels.telegram`, `modules.notifications`, `modules.eventcenter`, `modules.broadcast`, `modules.tickets`, `domain.messaging_policy`, `core.events`, `apps/telegram-main`, `apps/telegram-reseller`.

## 2. Functional requirements

- **MEL-FR-COM-001:** Notification creation MUST be durable and deduplicated using a stable semantic key where duplicate user-visible messages are harmful.
- **MEL-FR-COM-002:** Notification delivery MUST retry transient failures and expose terminal failures for operations.
- **MEL-FR-COM-003:** Event Center topics and destination policy MUST be centralized; business call sites MUST not independently choose privileged notification channels.
- **MEL-FR-COM-004:** Admin alerts MUST be limited to policy-approved critical event kinds.
- **MEL-FR-COM-005:** Broadcasts MUST support audience scoping, bounded batches, rate control, progress and cancellation semantics.
- **MEL-FR-COM-006:** Ticket creation/reply MUST enforce user/store scope; reseller owner and admin views must follow separate authorization paths.
- **MEL-FR-COM-007:** Ticket attachments MUST be validated and linked to an authorized ticket/store/user.
- **MEL-FR-COM-008:** Telegram runner state MUST be crash-safe, bounded by TTL and isolated by chat/store/bot.
- **MEL-FR-COM-009:** Telegram update replay MUST not duplicate purchases/top-ups; idempotency key should derive from stable update/callback identity.
- **MEL-FR-COM-010:** Telegram callbacks MUST be validated against the current flow/context and stale buttons must fail safely.
- **MEL-FR-COM-011:** Bot secrets and tokens MUST be redacted from all transport and supervisor logs.
- **MEL-FR-COM-012:** Customer-visible messages MUST use stable error codes translated consistently across web and Telegram clients.

## 3. Main Telegram client behavior

The main bot supports commands/flows for plans, quote/purchase, wallet/top-up and receipt, orders, accounts, renewal, test account, tickets, notifications, identity linking, referral and reseller application. Conversation state and Telegram update offset are persisted atomically. Core HTTP 4xx responses are presented to the user; 5xx/transport errors retry with backoff.

## 4. Reseller Telegram client behavior

One process hosts all reseller bots. Each bot has its own store identity and isolated state. Customer-facing storefront is branded per store; owner management commands are exposed only when Core confirms owner permissions. Pricing, wallet, order and receipt approval authority remains in Core.

## 5. Acceptance scenarios

- Replayed Telegram callback for a purchase returns the same order and never debits twice.
- Expired conversation state does not leave a user stuck in a receipt/credential input flow.
- A stale callback from a prior bundle selection cannot purchase a package in a different current bundle.
- Notification worker retry does not send duplicate messages when the provider accepted a message but response was lost (requires dedup strategy or explicit uncertainty state).
- A ticket from another store/customer cannot be read or replied to by a customer.
- A reseller bot token never appears in logs or user-visible error messages.

## 6. Open decisions

Define supported locales, broadcast consent/opt-out rules, Telegram rate-limit budgets, delivery guarantees under Telegram ambiguous responses, attachment retention, ticket SLA and moderation/escalation rules.
