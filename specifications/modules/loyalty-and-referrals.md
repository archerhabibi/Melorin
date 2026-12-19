# Module Specification — Loyalty and Referrals

## 1. Responsibility

Loyalty owns store programs, point earning, ledger, adjustments, tiers, rewards, redemption and summaries. Referral owns referral attachment, program rules, commission calculation and settlement/reversal. Order completion/refund worker invokes reward engines in a defined settlement/reversal order.

Primary areas: `modules.loyalty`, `modules.referral`, `domain.order_rewards`, `domain.commission`, `domain.loyalty`, wallet ledger and relevant kernel models.

## 2. Functional requirements

- **MEL-FR-LOY-001:** A store MUST be able to configure an explicit loyalty program and eligibility rules.
- **MEL-FR-LOY-002:** Points MUST be earned only on qualifying completed orders, not merely created or pending orders.
- **MEL-FR-LOY-003:** Point entries MUST be auditable and idempotent per qualifying order/reward event.
- **MEL-FR-LOY-004:** Redemption MUST enforce balance, store, reward, tier and expiry constraints atomically.
- **MEL-FR-LOY-005:** Manual adjustments MUST record actor, reason, amount and before/after values.
- **MEL-FR-LOY-006:** Tier evaluation MUST use documented thresholds and deterministic boundary behavior.
- **MEL-FR-REF-001:** Referral attribution MUST be immutable or change-controlled after a qualifying event.
- **MEL-FR-REF-002:** Referral commission MUST be calculated from a versioned program/rule snapshot.
- **MEL-FR-REF-003:** Commission settlement MUST be idempotent and tied to order completion.
- **MEL-FR-REF-004:** Refund/cancellation MUST reverse or claw back associated rewards/commissions according to explicit policy.
- **MEL-FR-REF-005:** Referral fraud/abuse controls MUST cover self-referral, duplicate identity and suspicious account linking.
- **MEL-FR-LOY-007:** Loyalty and referral value MUST post through documented ledger accounts and not mutate wallet balance outside finance service.

## 3. Event ordering

Order completion settles reward engines in `domain.order_rewards` order; refund reverses in reverse order. This sequencing must be preserved and tested because reward programs may depend on referral/loyalty posting order.

## 4. Acceptance scenarios

- A duplicate order-completed event does not earn points/commission twice.
- A refunded order reverses all eligible earned value exactly once.
- A customer cannot redeem another store's points.
- Tier boundary values are stable and covered by tests.
- Manual adjustment without reason/authorized actor is rejected.
- Person consolidation does not duplicate referral attribution or loyalty balance.

## 5. Open decisions

Define points monetary value, expiry, negative-balance behavior after refund, tier recalculation schedule, referral attribution window, fraud policy, tax/accounting treatment and whether reward rules can change retroactively.
