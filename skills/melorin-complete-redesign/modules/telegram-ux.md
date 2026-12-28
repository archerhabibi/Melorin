# Telegram UX

## `/start`
- Bare `/start` sends exactly one welcome message.
- The existing persistent bottom reply keyboard remains attached to that welcome message.
- Do not call `cmd_home` or send a second dashboard/inline-menu message after the welcome.
- Preserve specialized deep-link handling (`link_...`, `wl_...`) where applicable; the one-message rule applies to the ordinary start path.

## Purchase invoice
- Use the quote returned by Core as the only source of commercial values.
- Show package name, selected option/destination, username when applicable, volume (`0 = نامحدود`), duration in days, discount/coupon and final amount.
- Do not infer volume/duration from bot-local catalog caches or hard-code them in the bot.
- The quote API returns `product_name`, `traffic_gb` and `duration_days` for this purpose.

## Top-up continuation
- Insufficient balance stores a server-side purchase intent and preserves the FSM while requesting a receipt.
- After a confirmed top-up, show an explicit `ادامه خرید` callback; it retrieves the owner-scoped Core intent, restores selections and re-quotes.
- Never automatically buy or debit immediately after top-up approval.

## Current implementation paths
- `apps/telegram-main/tgmain/core.py`: ordinary `/start` path and `resume` callback dispatch.
- `apps/telegram-main/tgmain/handlers/plans.py`: Core quote display and resume reconstruction.
- `apps/telegram-main/tgmain/handlers/wallet.py`: top-up request carries intent and receipt state is merged.
- `apps/api/melorin/worker/runner.py`: Telegram notification keyboard delivery.

## Acceptance tests
- One welcome send for ordinary `/start`; reply keyboard remains.
- Repeated `/start` does not duplicate dashboard messages.
- Invoice includes quota and duration from Core.
- Top-up receipt and approval callback preserve/recover the complete purchase selection.
