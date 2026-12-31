import datetime as dt
import logging
import uuid

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile
from fastapi.responses import RedirectResponse

from melorin.core import integrations
from melorin.core.config import get_settings
from melorin.core import channel
from melorin.core.deps import CurrentAuth, Session, StoreCtx
from melorin.core.errors import AppError
from melorin.core.scope import StoreScope
from melorin.core.storage import Storage, get_storage, validate_upload
from melorin.core.ratelimit import RateLimit, client_ip
from melorin.modules.payments import bank_sms, provisional, queries, receipt_fingerprints, receipt_ocr, service
from melorin.kernel.models.payments import Payment
from melorin.modules.payments.schemas import PaymentOut, TopupRequest, payment_out
from melorin.kernel.models.system import FileObject

router = APIRouter(tags=["payments"])
log = logging.getLogger("melorin.payments")


async def _discard_uncommitted_receipt(storage: Storage, key: str) -> None:
    try:
        await storage.delete(key)
    except (OSError, AppError):
        log.warning("Could not remove rejected receipt upload", exc_info=True)


@router.post("/stores/{store_id}/wallet/topups", response_model=PaymentOut)
async def topup(
    body: TopupRequest,
    ctx: StoreCtx,
    session: Session,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=100),
):
    p, _ = await service.create_intent(
        session,
        user=ctx.user,
        store=ctx.store,
        purpose="wallet_topup",
        amount=body.amount,
        provider=body.provider,
        idempotency_key=idempotency_key,
        callback_base=get_settings().public_api_url.rstrip("/"),
        purchase_intent=body.purchase_intent.model_dump(mode="json") if body.purchase_intent else None,
    )
    return payment_out(p)


@router.get("/stores/{store_id}/payments", response_model=list[PaymentOut])
async def my_payments(ctx: StoreCtx, session: Session):
    """Only the caller's own payments / top-ups of THIS store."""
    rows = await queries.recent_for_scope(session, list(StoreScope.of(ctx).where(Payment)))
    return [payment_out(p) for p in rows]


@router.get("/stores/{store_id}/payments/{payment_id}", response_model=PaymentOut)
async def get_payment(payment_id: uuid.UUID, ctx: StoreCtx, session: Session):
    return payment_out(await StoreScope.of(ctx).get(session, Payment, payment_id, "پرداخت"))


@router.get("/stores/{store_id}/payments/{payment_id}/purchase-intent")
async def get_purchase_intent(payment_id: uuid.UUID, ctx: StoreCtx, session: Session):
    """Return the owner's original checkout choices after a successful top-up; prices are always re-quoted by Core."""
    p = await StoreScope.of(ctx).get(session, Payment, payment_id, "پرداخت")
    if p.purpose != "wallet_topup":
        raise AppError("PURCHASE_INTENT_NOT_FOUND", "برای این پرداخت خرید معلقی ثبت نشده است.", 404)
    if p.status != "succeeded":
        raise AppError("TOPUP_NOT_CONFIRMED", "شارژ کیف پول هنوز تأیید نشده است.", 409)
    meta = p.meta or {}
    intent = meta.get("purchase_intent")
    if not isinstance(intent, dict):
        raise AppError("PURCHASE_INTENT_NOT_FOUND", "برای این پرداخت خرید معلقی ثبت نشده است.", 404)
    try:
        expires = dt.datetime.fromisoformat(str(meta.get("purchase_intent_expires_at")))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        raise AppError("PURCHASE_INTENT_EXPIRED", "مهلت ادامه خرید تمام شده است؛ می‌توانید خرید تازه‌ای آغاز کنید.", 410) from None
    if expires <= dt.datetime.now(dt.timezone.utc):
        raise AppError("PURCHASE_INTENT_EXPIRED", "مهلت ادامه خرید تمام شده است؛ می‌توانید خرید تازه‌ای آغاز کنید.", 410)
    return {"payment_id": p.id, "purchase_intent": intent, "expires_at": expires}


@router.post(
    "/stores/{store_id}/payments/{payment_id}/receipt",
    response_model=PaymentOut,
    dependencies=[Depends(RateLimit("receipt-upload", 6, 60))],  # each upload may trigger a paid OCR call + a store notice (V-20/V-21)
)
async def upload_receipt(
    request: Request,
    auth: CurrentAuth,
    payment_id: uuid.UUID,
    ctx: StoreCtx,
    session: Session,
    file: UploadFile = File(...),
    # Optional: the facts are read from the image automatically; typed values only override / fill what could not be read.
    paid_at: str | None = Form(default=None, max_length=40),
    reference: str | None = Form(default=None, max_length=40),
    source_card_last4: str | None = Form(default=None, max_length=8),
    # Sent by the Telegram bot only: Telegram's stable id of the file (also matches the same picture re-sent from another chat).
    file_unique_id: str | None = Form(default=None, max_length=128),
):
    """Receipt image + the facts printed on it. With bank-SMS auto verification the SMS (not the image) is the proof.

    Independently of the SMS, the picture's fingerprint is checked against every earlier receipt: the store policy
    ``warn`` (default) accepts it and flags the reviewers, ``block`` answers 409 ``RECEIPT_DUPLICATE`` before anything is stored.
    """
    user = ctx.user
    p = await StoreScope.of(ctx).get(session, Payment, payment_id, "پرداخت")
    typed = bank_sms.parse_claim(paid_at, reference, source_card_last4)
    limit = get_settings().max_upload_bytes
    buf = bytearray()
    while chunk := await file.read(1024 * 1024):
        buf.extend(chunk)
        if len(buf) > limit:
            raise AppError("FILE_TOO_LARGE", "حجم فایل زیاد است.", 413)
    data = bytes(buf)
    digest = validate_upload(data, file.content_type or "")
    matches = await receipt_fingerprints.find_matches(session, sha256=digest, file_unique_id=file_unique_id, exclude_payment_id=p.id)
    receipt_fingerprints.reject_if_blocked(await receipt_fingerprints.get_policy(session, p.store_id), matches)
    # The picture is read by the worker (payments.receipt_ocr), never inside this request (V01 V-21): the upload answers at once
    # with what the customer typed, and the reading - capped per store per day - completes the claim a moment later.
    ocr_cfg = receipt_ocr.resolve(await integrations.get_receipt_ocr(session))
    read_later = receipt_ocr.configured_engine(ocr_cfg) is not None and (file.content_type or "") in receipt_ocr.IMAGE_TYPES
    claim = bank_sms.build_claim(typed, None, None)
    storage = get_storage()
    key = await storage.put(data, file.content_type or "")
    try:
        fo = FileObject(
            owner_user_id=user.id,
            store_id=p.store_id,
            purpose="receipt",
            storage_key=key,
            content_type=file.content_type,
            size=len(data),
            sha256=digest,
        )
        session.add(fo)
        await session.flush()
        await receipt_fingerprints.store_fingerprint(session, p, sha256=digest, file_unique_id=file_unique_id)
        duplicate = receipt_fingerprints.summarize(matches, store_id=p.store_id)
        # Only a website session carries the customer's own address; a bot session arrives from its own container.
        origin = provisional.origin_tag(client_ip(request)) if auth.claims.channel == channel.SITE else None
    except BaseException:
        # No commit has been attempted yet, so this newly stored object cannot be referenced by a committed file row.
        await _discard_uncommitted_receipt(storage, key)
        raise
    try:
        await service.attach_receipt(
            session, p, fo.id, claim, duplicate, read_later=read_later, origin=origin
        )  # commits the fingerprint with the receipt
    except AppError as exc:
        # These state checks run before attach_receipt mutates or commits anything. A failed commit has an ambiguous outcome;
        # do not delete the object for other errors because the database might already reference it.
        if exc.code in ("INVALID_PAYMENT_STATE", "PAYMENT_NOT_FOUND"):
            await _discard_uncommitted_receipt(storage, key)
        raise
    await bank_sms.try_auto_verify_payment(session, p)
    await session.refresh(p)
    return payment_out(p)


_SMS_TEXT_KEYS = ("text", "message", "body", "msg", "content", "sms")
_SMS_SENDER_KEYS = ("sender", "from", "address", "number", "originating_address")


def _first(data: dict, keys: tuple[str, ...]) -> str | None:
    for k in keys:
        v = data.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v)
    return None


@router.post("/payments/bank-sms/{store_id}", operation_id="bank_sms_webhook", dependencies=[Depends(RateLimit("bank_sms", 120, 60))])
async def bank_sms_webhook(
    store_id: uuid.UUID,
    request: Request,
    session: Session,
    x_webhook_token: str | None = Header(default=None, alias="X-Webhook-Token"),
    authorization: str | None = Header(default=None),
):
    """Endpoint for an SMS-forwarder app on the store owner's phone. JSON or form body with ``text`` (+ ``sender``)."""
    token = x_webhook_token
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    src = await bank_sms.authenticate(session, store_id, token)
    raw = await request.body()
    if len(raw) > 8192:
        raise AppError("BANK_SMS_TOO_LONG", "درخواست بیش از حد بزرگ است.", 413)
    data: dict = {}
    ctype = (request.headers.get("content-type") or "").lower()
    try:
        if "json" in ctype:
            import json as _json

            parsed = _json.loads(raw.decode("utf-8") or "{}")
            data = parsed if isinstance(parsed, dict) else {}
        else:
            from urllib.parse import parse_qsl

            data = dict(parse_qsl(raw.decode("utf-8"), keep_blank_values=True))
    except (ValueError, UnicodeDecodeError) as exc:
        raise AppError("BANK_SMS_BAD_BODY", "بدنه‌ی درخواست نامعتبر است.", 400) from exc
    text = _first(data, _SMS_TEXT_KEYS)
    if text is None:
        raise AppError("BANK_SMS_EMPTY", "متن پیامک خالی است.", 422)
    m, created = await bank_sms.ingest(session, src, text, sender=_first(data, _SMS_SENDER_KEYS))
    return {"ok": True, "status": m.status, "duplicate": not created}


async def _handle_payment_callback(provider: str, request: Request, session: Session):
    params = dict(request.query_params)
    if request.method == "POST":
        try:
            params.update({k: v for k, v in (await request.form()).items() if isinstance(v, str)})
        except Exception:
            # A gateway may POST an empty or non-form body; the query string still carries the callback fields.
            # Never log the body: it can contain payment authority/token values.
            log.warning("payment callback body is not a parsable form provider=%s", provider)
    p = await service.handle_callback(session, provider, params)
    return RedirectResponse(f"{get_settings().store_web_url}/account/payments/{p.id}?status={p.status}", status_code=303)


# One route per method with an explicit operation_id: a single api_route(methods=[GET, POST]) produced the same
# OpenAPI operationId twice, which breaks client generators.
@router.get("/payments/callbacks/{provider}", operation_id="payment_callback_get")
async def payment_callback_get(provider: str, request: Request, session: Session):
    return await _handle_payment_callback(provider, request, session)


@router.post("/payments/callbacks/{provider}", operation_id="payment_callback_post")
async def payment_callback_post(provider: str, request: Request, session: Session):
    return await _handle_payment_callback(provider, request, session)
