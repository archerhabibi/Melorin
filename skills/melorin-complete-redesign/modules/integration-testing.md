# Module — Integration, QA and Recovery

Test Core/API, admin web, customer web, main Telegram bot, reseller bot/API and workers.
- Core owns rules; channel adapters are thin.
- Store and identity isolation enforced server-side.
- Wallet/ledger/refund operations atomic, immutable and idempotent.
- External panel calls use durable state machines, retries and compensation.
- Migrations tested on empty DB and restored backup before live experimental DB.
- API/OpenAPI and generated clients synchronized.
- CI, import-layer checks, lint, type checks, frontend builds and E2E green or explicitly documented.
Critical E2E: Main Store admin credit/debit isolation; zero-balance purchase -> top-up -> resume same intent; duplicate approval/resume -> one order/debit; configurable renewal across channels; partial return with accounting; third return pending/rejection restores snapshot; panel outage no money movement; separate admin full refund; one Telegram welcome with persistent menu; complete invoice details.
