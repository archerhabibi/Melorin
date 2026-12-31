"""Admin API - payments routes (split from the former 1,900-line router; paths unchanged)."""

import logging
import uuid
from fastapi import APIRouter, Query
from sqlalchemy import select
from melorin.core import audit
from melorin.core.deps import AdminUser, Session, main_store, store_money_owner_only
from melorin.core.errors import NotFound
from melorin.kernel.models.stores import Store
from melorin.modules.payments import store_config, bank_sms, provisional, receipt_file, receipt_fingerprints, service as payment_service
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
    PaymentArchiveOut,
    PaymentCreateReconcileIn,
    ReceiptDupSettingsIn,
    ReceiptDupSettingsOut,
)
from melorin.kernel.models.payments import Payment
from melorin.modules.reseller.schemas import PaymentConfigIn, PaymentConfigPatchIn, PaymentDestinationOut
from melorin.modules.admin.schemas import (
    OrderAction,
    ReviewPayment,
)

router = APIRouter(prefix="/admin", tags=["admin"])
log = logging.getLogger("melorin.admin")


# ----- Main store payment destination (the same per-store model resellers use) -----
@router.get("/payment-destinations", response_model=list[PaymentDestinationOut], response_model_exclude_none=True)
async def payment_destinations(_: AdminUser, session: Session):
    """The main store's destinations in display order. Secrets are write-only: only whether they exist is returned."""
    store = await main_store(session)
    return [store_config.admin_view(r) for r in await store_config.list_configs(session, store.id)]


@router.put("/payment-destinations/{provider}", response_model=PaymentDestinationOut, response_model_exclude_none=True)
async def put_payment_destination(provider: str, body: PaymentConfigIn, admin: AdminUser, session: Session):
    """Create or replace a destination. Validated per provider (422 ``PAYMENT_CONFIG_INVALID`` names the fields); a blank secret
    field keeps the stored value."""
    store_config.require_main_store_provider(provider)
    store = await main_store(session)
    row = await store_config.upsert(
        session,
        store_id=store.id,
        provider=provider,
        is_enabled=body.is_enabled,
        public_config=body.public_config,
        secret=body.secret,
        actor_id=admin.id,
        actor_type="admin",
    )
    await session.commit()
    return store_config.admin_view(row)


@router.patch("/payment-destinations/{provider}", response_model=PaymentDestinationOut, response_model_exclude_none=True)
async def patch_payment_destination(provider: str, body: PaymentConfigPatchIn, admin: AdminUser, session: Session):
    """Change some fields of a configured destination (enable / disable, limits, order, card details, secrets); what is not sent
    stays. 404 ``PAYMENT_DESTINATION_NOT_FOUND`` when the destination was never configured."""
    store_config.require_main_store_provider(provider)
    store = await main_store(session)
    row = await store_config.patch(
        session,
        store_id=store.id,
        provider=provider,
        is_enabled=body.is_enabled,
        public_config=body.public_config,
        secret=body.secret,
        actor_id=admin.id,
        actor_type="admin",
    )
    await session.commit()
    return store_config.admin_view(row)


# ----- Payments, orders, manual recovery -----
# Only the Main Store's money is the admin's: a reseller store's payments are decided by that reseller, in his own panel and bot.
async def _platform_store(session, store_id: uuid.UUID) -> Store:
    store = await session.get(Store, store_id)
    if not store:
        raise NotFound("فروشگاه")
    if store.kind != "main":
        raise store_money_owner_only()
    return store


async def _platform_payment(session, payment_id: uuid.UUID) -> Payment:
    p = await session.get(Payment, payment_id)
    if not p:
        raise NotFound("پرداخت")
    await _platform_store(session, p.store_id)
    return p


@router.get("/payments", response_model=list[dict])
async def payments(_: AdminUser, session: Session, status: str | None = Query(default=None)):
    store = await main_store(session)
    q = select(Payment).where(Payment.store_id == store.id).order_by(Payment.created_at.desc()).limit(200)
    if status:
        q = q.where(Payment.status == status)
    return [
        {
            "id": p.id,
            "user_id": p.user_id,
            "store_id": p.store_id,
            "amount": p.amount,
            "currency": p.currency,
            "provider": p.provider,
            "status": p.status,
            "has_receipt": bool(p.receipt_file_id),
            "receipt_duplicate": bool((p.meta or {}).get("receipt_duplicate")),
            "reconciliation_required": bool((p.meta or {}).get("reconciliation_required")),
            "created_at": p.created_at,
        }
        for p in (await session.scalars(q)).all()
    ]


@router.get("/payments/{payment_id}/receipt")
async def payment_receipt(payment_id: uuid.UUID, admin: AdminUser, session: Session):
    """Admin-only receipt download. Files stay private; every view is audited."""
    return await receipt_file.response(session, await _platform_payment(session, payment_id), actor_id=admin.id, actor_type="admin")


@router.get("/payments/{payment_id}/receipt-duplicates")
async def payment_receipt_duplicates(payment_id: uuid.UUID, _: AdminUser, session: Session):
    """Every other payment (any store) whose receipt picture has the same fingerprint, with how it matched."""
    await _platform_payment(session, payment_id)
    matches = await receipt_fingerprints.matches_for_payment(session, payment_id)
    return {
        "payment_id": payment_id,
        "duplicates": [{"payment_id": m.payment_id, "store_id": m.store_id, "status": m.status, "matched_by": list(m.by)} for m in matches],
    }


@router.post("/payments/{payment_id}/review")
async def review_payment(payment_id: uuid.UUID, body: ReviewPayment, admin: AdminUser, session: Session):
    p = await _platform_payment(session, payment_id)
    if provisional.state(p):  # a provisional credit: confirm keeps it, reject reverses it through the ledger
        await provisional.resolve(session, p.store_id, p.id, approve=body.approve, actor_id=admin.id, actor_type="admin", note=body.reason)
        await session.refresh(p)
        return {"ok": True, "status": p.status}
    if body.approve:
        await payment_service.mark_succeeded(session, p.id, actor_id=admin.id, actor_type="admin", note=body.reason)
    else:
        await payment_service.mark_failed(session, p.id, actor_id=admin.id, reason=body.reason)
    audit.record(
        session,
        "payment.reviewed",
        actor_id=admin.id,
        actor_type="admin",
        entity_type="payment",
        entity_id=p.id,
        data={"approve": body.approve, "reason": body.reason},
    )
    await session.commit()
    return {"ok": True, "status": p.status}


@router.post("/payments/{payment_id}/reconcile-create")
async def reconcile_payment_create(payment_id: uuid.UUID, body: PaymentCreateReconcileIn, admin: AdminUser, session: Session):
    """Resolve a payment whose gateway create outcome is unknown (timeout/lost response)."""
    await _platform_payment(session, payment_id)
    p = await payment_service.reconcile_unknown_create(
        session, payment_id, action=body.action, actor_id=admin.id, external_ref=body.external_ref, reason=body.reason
    )
    return {"ok": True, "status": p.status, "payment_id": p.id}


@router.post("/payments/{payment_id}/refund")
async def refund_payment(payment_id: uuid.UUID, body: OrderAction, admin: AdminUser, session: Session):
    await _platform_payment(session, payment_id)
    p = await payment_service.refund_payment(session, payment_id, actor_id=admin.id, reason=body.reason)
    return {"ok": True, "status": p.status, "payment_id": p.id}


# ----- Card-to-card auto verification (bank SMS) -----
@router.get("/stores/{store_id}/bank-sms", response_model=BankSmsOverviewOut)
async def bank_sms_overview(store_id: uuid.UUID, _: AdminUser, session: Session, status: str | None = Query(default=None)):
    store = await _platform_store(session, store_id)
    src = await bank_sms.get_source(session, store.id)
    return {
        "source": bank_sms.source_out(src, store_id=store.id),
        "messages": [bank_sms.message_out(m) for m in await bank_sms.list_messages(session, store.id, status=status)],
    }


@router.put("/stores/{store_id}/bank-sms/source", response_model=BankSmsSourceSavedOut)
async def bank_sms_save_source(store_id: uuid.UUID, body: BankSmsSourceIn, admin: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    src, token = await bank_sms.save_source(session, store, actor_id=admin.id, actor_type="admin", **body.model_dump(exclude_unset=True))
    return {"source": bank_sms.source_out(src), "token": token}


@router.post("/stores/{store_id}/bank-sms/token", response_model=BankSmsTokenOut)
async def bank_sms_rotate_token(store_id: uuid.UUID, admin: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    return {"token": await bank_sms.rotate_token(session, store, actor_id=admin.id, actor_type="admin")}


@router.post("/stores/{store_id}/bank-sms/reconcile", response_model=BankSmsReconcileOut)
async def bank_sms_reconcile(store_id: uuid.UUID, _: AdminUser, session: Session):
    return await bank_sms.reconcile_store(session, await _platform_store(session, store_id))


@router.post("/stores/{store_id}/bank-sms/{sms_id}/link", response_model=BankSmsMessageOut)
async def bank_sms_link(store_id: uuid.UUID, sms_id: uuid.UUID, body: BankSmsLinkIn, admin: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    m = await bank_sms.manual_link(session, store, sms_id, body.payment_id, actor_id=admin.id, actor_type="admin")
    return bank_sms.message_out(m)


@router.post("/stores/{store_id}/bank-sms/{sms_id}/ignore", response_model=BankSmsMessageOut)
async def bank_sms_ignore(store_id: uuid.UUID, sms_id: uuid.UUID, body: BankSmsIgnoreIn, admin: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    m = await bank_sms.set_ignored(session, store, sms_id, ignored=body.ignored, actor_id=admin.id, actor_type="admin")
    return bank_sms.message_out(m)


# ----- Time-boxed manual review (provisional approval after N minutes) -----
@router.get("/stores/{store_id}/receipt-review")
async def receipt_review_queue(store_id: uuid.UUID, _: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    return await provisional.queue(session, store.id)


@router.put("/stores/{store_id}/receipt-review/settings")
async def receipt_review_settings(store_id: uuid.UUID, body: GraceSettingsIn, admin: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    return await provisional.save_config(session, store, body.model_dump(exclude_unset=True), actor_id=admin.id, actor_type="admin")


@router.post("/stores/{store_id}/receipt-review/{payment_id}")
async def receipt_review_resolve(store_id: uuid.UUID, payment_id: uuid.UUID, body: GraceResolveIn, admin: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    p = await provisional.resolve(
        session, store.id, payment_id, approve=body.approve, actor_id=admin.id, actor_type="admin", note=body.note
    )
    return {"ok": True, "status": p.status, "provisional": provisional.state(p)}


# ----- Duplicate receipt pictures -----
@router.get("/stores/{store_id}/receipt-duplicates/settings", response_model=ReceiptDupSettingsOut)
async def receipt_dup_settings(store_id: uuid.UUID, _: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    return {"policy": await receipt_fingerprints.get_policy(session, store.id)}


@router.put("/stores/{store_id}/receipt-duplicates/settings", response_model=ReceiptDupSettingsOut)
async def receipt_dup_save_settings(store_id: uuid.UUID, body: ReceiptDupSettingsIn, admin: AdminUser, session: Session):
    store = await _platform_store(session, store_id)
    return await receipt_fingerprints.save_policy(session, store, body.policy, actor_id=admin.id, actor_type="admin")


# ----- A store's payment archive: a record kept with the store's information, nothing to decide -----
@router.get("/stores/{store_id}/payment-archive", response_model=list[PaymentArchiveOut])
async def store_payment_archive(store_id: uuid.UUID, _: AdminUser, session: Session):
    if not await session.get(Store, store_id):
        raise NotFound("فروشگاه")
    q = select(Payment).where(Payment.store_id == store_id).order_by(Payment.created_at.desc()).limit(200)
    return [
        {
            "id": p.id,
            "amount": p.amount,
            "currency": p.currency,
            "provider": p.provider,
            "status": p.status,
            "has_receipt": bool(p.receipt_file_id),
            "created_at": p.created_at,
            "reviewed_at": p.reviewed_at,
        }
        for p in (await session.scalars(q)).all()
    ]
