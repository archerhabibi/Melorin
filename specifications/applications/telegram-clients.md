# Application Specification — Telegram Clients

## 1. Main bot

The main bot is a long-poll runner built around a Core HTTP transport. Its handlers are organized by identity, plans, wallet, accounts, tickets and notifications. It has no direct DB access and delegates business decisions to Core.

## 2. Reseller bot fleet

A single process hosts multiple reseller bots. Core provides active bot configuration and encrypted tokens to an internal authenticated runner endpoint. The supervisor maintains one isolated runner per store and reports status back to Core.

## 3. Requirements

- **MEL-FR-TG-001:** Bot commands and callback actions MUST be thin clients of Core use cases.
- **MEL-FR-TG-002:** Update offsets and conversation state MUST be persisted atomically and recover safely after process crash.
- **MEL-FR-TG-003:** State MUST expire after a bounded TTL and must not persist credentials or payment secrets.
- **MEL-FR-TG-004:** Purchase/top-up/renewal actions MUST use stable update-derived idempotency keys.
- **MEL-FR-TG-005:** Each reseller bot MUST have isolated token, offset, state and store binding.
- **MEL-FR-TG-006:** Owner commands MUST be authorized by Core, not by username/Telegram chat ID cached only in the runner.
- **MEL-FR-TG-007:** Token rotation/revocation MUST converge safely without exposing secrets.
- **MEL-FR-TG-008:** Telegram 429 and transport failures MUST use bounded backoff honoring retry-after.
- **MEL-FR-TG-009:** Message editing/callback handling MUST tolerate deleted messages, stale callbacks and Telegram API partial failure.
- **MEL-FR-TG-010:** Bot health MUST include polling heartbeat and Core connectivity status, not merely process alive.
- **MEL-FR-TG-011:** A single bot/store failure MUST NOT stop the entire fleet.
- **MEL-FR-TG-012:** Bot runner MUST close shared HTTP/Telegram clients on shutdown.

## 4. Acceptance scenarios

- Replaying a Telegram update after crash does not duplicate financial mutation.
- Restarting main bot resumes from persisted offset without losing or replaying an unbounded update range.
- A reseller token change restarts only the matching store bot.
- Core temporarily unavailable leaves existing bots according to documented stale-config policy and alerts after threshold.
- Telegram 429 waits for provider retry-after and does not spin.
- An incoming reseller token message is never echoed or persisted in conversation state.

## 5. Open decisions

Define whether Telegram is a first-class supported channel or convenience channel, message retention, bot availability SLO, multi-language UX, callback versioning and whether webhook-based updates are preferable to long polling at scale.
