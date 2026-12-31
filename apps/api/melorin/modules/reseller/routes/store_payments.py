"""The store's own payment destination (gateway config) and review of manual-card payments."""

import uuid

from fastapi import APIRouter, Query
from sqlalchemy import select

from melorin.core.deps import PrimaryMoneyCtx, Session, StoreMoneyCtx
from melorin.core.errors import AppError, NotFound
from melorin.kernel.models.payments import Payment
from melorin.modules.payments import store_config, bank_sms, payers, provisional, receipt_file, receipt_fingerprints, service as payments
from melorin.modules.payments.schemas import (
    BankSmsIgnoreIn,
    BankSmsLinkIn,
    BankSmsMessageOut,
    BankSmsOverviewOut,
    BankSmsReconcileOut,
    BankSmsSourceIn,
    BankSmsSourceSavedOut,
    BankSmsTokenOut,
    GraceResolveIn,
    GraceSettingsIn,
    PaymentCreateReconcileIn,
    PaymentRefundIn,
    ReceiptDupSettingsIn,
    ReceiptDupSettingsOut,
    payment_out,
)
from melorin.modules.reseller.schemas import (
    PaymentConfigIn,
    PaymentDestinationOut,
    PaymentReview,
)

router = APIRouter(tags=["reseller"])


@router.get("/stores/{store_id}/reseller/payment-config", response_model=list[PaymentDestinationOut], response_model_exclude_none=True)
async def get_payment_config(ctx: StoreMoneyCtx, session: Session):
    return [store_config.admin_view(r) for r in await store_config.list_configs(session, ctx.store.id)]


@router.put("/stores/{store_id}/reseller/payment-config/{provider}")
async def put_payment_config(provider: str, body: PaymentConfigIn, ctx: PrimaryMoneyCtx, session: Session):
    await store_config.upsert(
        session,
        store_id=ctx.store.id,
        provider=provider,
        is_enabled=body.is_enabled,
        public_config=body.public_config,
        secret=body.secret,
        actor_id=ctx.user.id,
        actor_type="reseller",
    )
    await session.commit()
    return {"ok": True}


@router.get("/stores/{store_id}/reseller/payments")
async def store_payments(ctx: StoreMoneyCtx, session: Session, status: str | None = None):
    q = select(Payment).where(Payment.store_id == ctx.store.id).order_by(Payment.created_at.desc()).limit(200)
    if status:
        q = q.where(Payment.status == status)
    rows = (await session.scalars(q)).all()
    who = await payers.payers(session, (p.user_id for p in rows))  # payers of THIS store's payments only
    return [{**payment_out(p).model_dump(mode="json"), "payer": who.get(p.user_id)} for p in rows]


@router.post("/stores/{store_id}/reseller/payments/{payment_id}/review")
async def review_store_payment(payment_id: uuid.UUID, body: PaymentReview, ctx: StoreMoneyCtx, session: Session):
    p = await _own_payment(session, ctx.store.id, payment_id)
    if p.provider != "manual_card":
        raise AppError("PAYMENT_REVIEW_FORBIDDEN", "تأیید پرداخت‌های درگاه فقط پس از callback معتبر انجام می‌شود.", 403)
    if provisional.state(p):
        p = await provisional.resolve(
            session, ctx.store.id, p.id, approve=body.approve, actor_id=ctx.user.id, actor_type="reseller", note=body.note
        )
        return payment_out(p)
    if body.approve:
        p = await payments.mark_succeeded(session, p.id, actor_id=ctx.user.id, actor_type="reseller", note=body.note)
    else:
        p = await payments.mark_failed(session, p.id, actor_id=ctx.user.id, actor_type="reseller", reason=body.note)
    return payment_out(p)


@router.get("/stores/{store_id}/reseller/payments/{payment_id}/receipt")
async def store_payment_receipt(payment_id: uuid.UUID, ctx: StoreMoneyCtx, session: Session):
    """The receipt picture of a payment of THIS store: the reseller looks at it before approving or rejecting."""
    p = await _own_payment(session, ctx.store.id, payment_id)
    return await receipt_file.response(session, p, actor_id=ctx.user.id, actor_type="reseller")


async def _own_payment(session, store_id: uuid.UUID, payment_id: uuid.UUID) -> Payment:
    p = await session.get(Payment, payment_id)
    if not p or p.store_id != store_id:
        raise NotFound("پرداخت")
    return p


@router.post("/stores/{store_id}/reseller/payments/{payment_id}/reconcile-create")
async def reconcile_store_payment_create(payment_id: uuid.UUID, body: PaymentCreateReconcileIn, ctx: StoreMoneyCtx, session: Session):
    """Resolve a gateway payment of this store whose create outcome is unknown (timeout/lost response)."""
    await _own_payment(session, ctx.store.id, payment_id)
    p = await payments.reconcile_unknown_create(
        session,
        payment_id,
        action=body.action,
        actor_id=ctx.user.id,
        actor_type="reseller",
        external_ref=body.external_ref,
        reason=body.reason,
    )
    return payment_out(p)


@router.post("/stores/{store_id}/reseller/payments/{payment_id}/refund")
async def refund_store_payment(payment_id: uuid.UUID, body: PaymentRefundIn, ctx: StoreMoneyCtx, session: Session):
    """Send a gateway payment of this store back to the customer and reverse its wallet credit."""
    await _own_payment(session, ctx.store.id, payment_id)
    p = await payments.refund_payment(session, payment_id, actor_id=ctx.user.id, actor_type="reseller", reason=body.reason)
    return payment_out(p)


# ----- Card-to-card auto verification (bank SMS) for the reseller's own store -----
@router.get("/stores/{store_id}/reseller/bank-sms", response_model=BankSmsOverviewOut)
async def reseller_bank_sms_overview(ctx: StoreMoneyCtx, session: Session, status: str | None = Query(default=None)):
    src = await bank_sms.get_source(session, ctx.store.id)
    return {
        "source": bank_sms.source_out(src, store_id=ctx.store.id),
        "messages": [bank_sms.message_out(m) for m in await bank_sms.list_messages(session, ctx.store.id, status=status)],
    }


@router.put("/stores/{store_id}/reseller/bank-sms/source", response_model=BankSmsSourceSavedOut)
async def reseller_bank_sms_save_source(body: BankSmsSourceIn, ctx: PrimaryMoneyCtx, session: Session):
    src, token = await bank_sms.save_source(
        session, ctx.store, actor_id=ctx.user.id, actor_type="reseller", **body.model_dump(exclude_unset=True)
    )
    return {"source": bank_sms.source_out(src), "token": token}


@router.post("/stores/{store_id}/reseller/bank-sms/token", response_model=BankSmsTokenOut)
async def reseller_bank_sms_rotate_token(ctx: PrimaryMoneyCtx, session: Session):
    return {"token": await bank_sms.rotate_token(session, ctx.store, actor_id=ctx.user.id, actor_type="reseller")}


@router.post("/stores/{store_id}/reseller/bank-sms/reconcile", response_model=BankSmsReconcileOut)
async def reseller_bank_sms_reconcile(ctx: StoreMoneyCtx, session: Session):
    return await bank_sms.reconcile_store(session, ctx.store)


@router.post("/stores/{store_id}/reseller/bank-sms/{sms_id}/link", response_model=BankSmsMessageOut)
async def reseller_bank_sms_link(sms_id: uuid.UUID, body: BankSmsLinkIn, ctx: StoreMoneyCtx, session: Session):
    m = await bank_sms.manual_link(session, ctx.store, sms_id, body.payment_id, actor_id=ctx.user.id, actor_type="reseller")
    return bank_sms.message_out(m)


@router.post("/stores/{store_id}/reseller/bank-sms/{sms_id}/ignore", response_model=BankSmsMessageOut)
async def reseller_bank_sms_ignore(sms_id: uuid.UUID, body: BankSmsIgnoreIn, ctx: StoreMoneyCtx, session: Session):
    m = await bank_sms.set_ignored(session, ctx.store, sms_id, ignored=body.ignored, actor_id=ctx.user.id, actor_type="reseller")
    return bank_sms.message_out(m)


# ----- Time-boxed manual review for the reseller's own store -----
@router.get("/stores/{store_id}/reseller/receipt-review")
async def reseller_receipt_review_queue(ctx: StoreMoneyCtx, session: Session):
    data = await provisional.queue(session, ctx.store.id)
    items = [*data["waiting"], *data["provisional"], *data["recent"]]
    who = await payers.payers(session, (uuid.UUID(i["user_id"]) for i in items))
    for item in items:
        item["payer"] = who.get(uuid.UUID(item["user_id"]))
    return data


@router.put("/stores/{store_id}/reseller/receipt-review/settings")
async def reseller_receipt_review_settings(body: GraceSettingsIn, ctx: StoreMoneyCtx, session: Session):
    return await provisional.save_config(
        session, ctx.store, body.model_dump(exclude_unset=True), actor_id=ctx.user.id, actor_type="reseller"
    )


@router.post("/stores/{store_id}/reseller/receipt-review/{payment_id}")
async def reseller_receipt_review_resolve(payment_id: uuid.UUID, body: GraceResolveIn, ctx: StoreMoneyCtx, session: Session):
    p = await provisional.resolve(
        session, ctx.store.id, payment_id, approve=body.approve, actor_id=ctx.user.id, actor_type="reseller", note=body.note
    )
    return {"ok": True, "status": p.status, "provisional": provisional.state(p)}


# ----- Duplicate receipt pictures (the reseller's own store) -----
@router.get("/stores/{store_id}/reseller/receipt-duplicates/settings", response_model=ReceiptDupSettingsOut)
async def reseller_receipt_dup_settings(ctx: StoreMoneyCtx, session: Session):
    return {"policy": await receipt_fingerprints.get_policy(session, ctx.store.id)}


@router.put("/stores/{store_id}/reseller/receipt-duplicates/settings", response_model=ReceiptDupSettingsOut)
async def reseller_receipt_dup_save_settings(body: ReceiptDupSettingsIn, ctx: StoreMoneyCtx, session: Session):
    return await receipt_fingerprints.save_policy(session, ctx.store, body.policy, actor_id=ctx.user.id, actor_type="reseller")


@router.get("/stores/{store_id}/reseller/payments/{payment_id}/receipt-duplicates")
async def reseller_payment_receipt_duplicates(payment_id: uuid.UUID, ctx: StoreMoneyCtx, session: Session):
    """Own-store payments that share this picture; payments of other stores are only counted, never named."""
    await _own_payment(session, ctx.store.id, payment_id)
    matches = await receipt_fingerprints.matches_for_payment(session, payment_id)
    return {
        "payment_id": payment_id,
        "duplicates": [
            {"payment_id": m.payment_id, "status": m.status, "matched_by": list(m.by)} for m in matches if m.store_id == ctx.store.id
        ],
        "other_stores": sum(1 for m in matches if m.store_id != ctx.store.id),
    }
