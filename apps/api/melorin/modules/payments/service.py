
    ``duplicate`` = summary of earlier payments that used the same picture (see ``receipt_fingerprints.summarize``); it is
    kept on the payment and added to the reviewers' notice. The upload itself was already accepted by the store's policy.

    ``read_later`` queues the automatic reading of the picture (OCR/vision) for the worker; ``claim`` then holds only what the
    customer typed and is completed by ``ocr_job.run`` (V01 V-21). A replaced receipt discards the older reading.
    """
    # Uploads may start before a reviewer or SMS settles the payment. Serialize the decision and re-read it
    # before changing the receipt, so stale request state cannot reopen or overwrite a completed payment.
    current = await session.get(Payment, payment.id, with_for_update=True, populate_existing=True)
    if current is None:
        raise AppError("PAYMENT_NOT_FOUND", "پرداخت یافت نشد.", 404)
    payment = current
    if payment.provider != "manual_card" or payment.status not in (P.PENDING, P.AWAITING_REVIEW):
        raise AppError("INVALID_PAYMENT_STATE", "برای این پرداخت امکان ارسال رسید نیست.", 409)
    payment.receipt_file_id = file_id
    payment.meta = {**(payment.meta or {}), "receipt_attached_at": utcnow().isoformat()}  # start of the grace clock
    if claim:
        payment.meta = {**payment.meta, "receipt_claim": claim}
    meta = {
        k: v for k, v in payment.meta.items() if k not in ("receipt_duplicate", "receipt_ocr", "receipt_origin")
    }  # a replaced receipt starts clean
    if origin:
        meta["receipt_origin"] = origin  # keyed tag of the uploader's network (provisional.origin_tag), never the raw address
    meta = {**meta, "receipt_duplicate": duplicate} if duplicate else meta
    if read_later:
        from melorin.modules.payments import ocr_job  # deferred: ocr_job imports the bank-SMS package, which imports this module

        typed = {k: v for k, v in (claim or {}).items() if k in ("paid_at", "reference", "source_card_last4")}
        meta["receipt_ocr"] = ocr_job.pending_state(file_id)
        await events.emit(
            session,
            events.RECEIPT_OCR,
            {"payment_id": payment.id, "store_id": payment.store_id, "file_id": file_id, "typed": typed},
            dedup_key=f"receipt-ocr:{payment.id}:{file_id}",
        )
    payment.meta = meta
    payment.status = P.AWAITING_REVIEW
    note = receipt_fingerprints.warning_text(duplicate)
    await events.emit_admin_notice(
        session,
        "payment_receipt_review",
        f"🧾 رسید جدید برای بررسی\nمبلغ: {payment.amount:,}\nشناسه: {payment.id}" + (f"\n{note}" if note else ""),
        store_id=payment.store_id,
    )
    await session.commit()


async def mark_succeeded(session: AsyncSession, payment_id: uuid.UUID, *, actor_id=None, actor_type="system", note=None) -> Payment:
    """Idempotent: duplicate callbacks/approvals never double-credit (row lock + ledger idempotency key)."""
    p = await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    if p is None:
        raise AppError("PAYMENT_NOT_FOUND", "پرداخت یافت نشد.", 404)
    if p.status == P.SUCCEEDED:
        return p
    if p.status == P.REFUNDED:  # an admin override must not resurrect a refunded payment (ledger shows a reversal)
        raise AppError("INVALID_PAYMENT_STATE", "این پرداخت استرداد شده و قابل تأیید مجدد نیست.", 409)
    if p.status in (P.FAILED, P.CANCELLED) and actor_type != "admin":
        raise AppError("INVALID_PAYMENT_STATE", "وضعیت پرداخت نامعتبر است.", 409)
    p.status = P.SUCCEEDED
    p.reviewed_by, p.reviewed_at = actor_id, utcnow() if actor_id else None
    w = await wallet.get_wallet(session, p.user_id, p.store_id, currency=p.currency)
    await wallet.post(
        session,
        kind="topup",
        key=f"payment:{p.id}",
        currency=p.currency,
        store_id=p.store_id,
        payment_id=p.id,
        actor_id=actor_id,
        postings=[wallet.Posting(-p.amount, account=wallet.acc_store_topup(p.store_id, p.provider)), wallet.Posting(p.amount, wallet=w)],
        memo="شارژ کیف پول",
    )
    audit.record(
        session,
        "payment.succeeded",
        actor_id=actor_id,
        actor_type=actor_type,
        entity_type="payment",
        entity_id=p.id,
        store_id=p.store_id,
        data={"amount": p.amount, "note": note},
    )
    await events.emit(session, events.PAYMENT_SUCCEEDED, {"payment_id": p.id, "store_id": p.store_id})
    purchase_intent = (p.meta or {}).get("purchase_intent") if p.purpose == "wallet_topup" else None
    await events.emit_user_notice(
        session,
        p.user_id,
        p.store_id,
        "payment",
        "پرداخت تأیید شد",
        (
            f"پرداخت {p.amount:,} تأیید شد و کیف پول شارژ شد. برای ادامه خرید قبلی، دکمه زیر را بزنید."
            if purchase_intent
            else f"پرداخت {p.amount:,} تأیید شد."
        ),
        dedup_key=f"notify:payment:{p.id}",
        reply_markup=({"inline_keyboard": [[{"text": "ادامه خرید", "callback_data": f"resume:{p.id}"}]]} if purchase_intent else None),
    )
    await session.commit()
    return p


async def mark_failed(session: AsyncSession, payment_id: uuid.UUID, *, actor_id=None, reason=None) -> Payment:
    p = await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    if p is None:
        raise AppError("PAYMENT_NOT_FOUND", "پرداخت یافت نشد.", 404)
    if p.status in (P.SUCCEEDED, P.FAILED):
        if (p.meta or {}).get("provisional", {}).get("state") == "open":
            # The wallet still holds the provisional credit: rejecting must go through provisional.resolve (it reverses the ledger).
            raise AppError("PROVISIONAL_CREDIT_OPEN", "برای این پرداخت اعتبار موقت باز است؛ از مسیر لغو تأیید موقت استفاده کنید.", 409)
        return p
    p.status = P.FAILED
    p.reviewed_by, p.reviewed_at = actor_id, utcnow()
    audit.record(
        session,
        "payment.failed",
        actor_id=actor_id,
        actor_type="admin" if actor_id else "system",
        entity_type="payment",
        entity_id=p.id,
        data={"reason": reason},
    )
    await events.emit(session, events.PAYMENT_FAILED, {"payment_id": p.id, "store_id": p.store_id})
    await events.emit_user_notice(session, p.user_id, p.store_id, "payment", "پرداخت ناموفق", reason or "پرداخت شما تأیید نشد.")
    await session.commit()
    return p


REFUND_LEASE_SECONDS = 180  # > the adapters' HTTP timeouts; a longer silence means the worker died mid-call
REFUND_MAX_ATTEMPTS = 5


def _refund_key(payment_id: uuid.UUID) -> str:
    return f"payment:{payment_id}:refund"


async def _lock_payment(session: AsyncSession, payment_id: uuid.UUID) -> Payment:
    p = await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    if not p:
        raise AppError("PAYMENT_NOT_FOUND", "پرداخت یافت نشد.", 404)
    return p


async def _get_payment(session: AsyncSession, payment_id: uuid.UUID) -> Payment:
    p = await session.get(Payment, payment_id, populate_existing=True)
    if p is None:
        raise AppError("PAYMENT_NOT_FOUND", "پرداخت یافت نشد.", 404)
    return p


async def _lock_refund_op(session: AsyncSession, payment_id: uuid.UUID) -> RefundOperation | None:
    return await session.scalar(
        select(RefundOperation).where(RefundOperation.payment_id == payment_id).with_for_update().execution_options(populate_existing=True)
    )


def _lease_active(op: RefundOperation) -> bool:
    exp = op.lease_expires_at
    if exp is None:
        return False
    if exp.tzinfo is None:  # SQLite returns naive datetimes
        exp = exp.replace(tzinfo=dt.timezone.utc)
    return exp > utcnow()


def _set_refund_meta(p: Payment, state: str, **extra) -> None:
    p.meta = {**(p.meta or {}), "refund_operation": state, **extra}


async def _claim_refund(session: AsyncSession, payment_id: uuid.UUID, *, actor_id, reason: str | None) -> tuple[RefundOperation, dict, str]:
    """Phase 1 (short transaction): validate, create-or-reclaim the operation, take a lease, COMMIT (drops the row lock)."""
    p = await _lock_payment(session, payment_id)
    if p.status == P.REFUNDED:
        raise _AlreadyRefunded(p)
    if p.status != P.SUCCEEDED:
        raise AppError("INVALID_PAYMENT_STATE", "فقط پرداخت موفق قابل استرداد است.", 409)
    store = await session.get(Store, p.store_id)
    if store is None:
        raise AppError("STORE_NOT_FOUND", "فروشگاه یافت نشد.", 404)
    cfg = await store_payment_settings(session, store, p.provider, require_enabled=False)
    op = await _lock_refund_op(session, p.id)
    if op is None:
        op = RefundOperation(
            payment_id=p.id,
            store_id=p.store_id,
            status="pending",
            amount=p.amount,
            currency=p.currency,
            idempotency_key=_refund_key(p.id),
            requested_by=actor_id,
            reason=(reason or "")[:500] or None,
            started_at=utcnow(),
        )
        session.add(op)
        await session.flush()
    elif op.status == "manual_review":
        raise AppError("REFUND_MANUAL_REVIEW", "این استرداد برای بررسی دستی علامت خورده است.", 409)
    elif op.status == "processing" and _lease_active(op):
        raise AppError("REFUND_IN_PROGRESS", "استرداد در حال انجام است.", 409)
    elif op.status == "processing" and op.external_ref:
        pass  # gateway already refunded; the caller finishes the ledger step without another gateway call
    elif op.status == "processing":
        # lease expired with no recorded gateway outcome: never re-send blindly
        op.status, op.last_error = "manual_review", "gateway outcome unknown after lease expiry"
        _set_refund_meta(p, "manual_review")
        await session.commit()
        raise AppError("REFUND_MANUAL_REVIEW", "نتیجهٔ استرداد نامشخص است؛ بررسی دستی لازم است.", 409)
    if op.attempts >= REFUND_MAX_ATTEMPTS and not op.external_ref:
        op.status, op.last_error = "manual_review", op.last_error or "max attempts reached"
        _set_refund_meta(p, "manual_review")
        await session.commit()
        raise AppError("REFUND_MANUAL_REVIEW", "تعداد تلاش‌ها به سقف رسید؛ بررسی دستی لازم است.", 409)
    op.status = "processing"
    op.attempts += 1
    op.lease_owner = uuid.uuid4().hex
    op.lease_expires_at = utcnow() + dt.timedelta(seconds=REFUND_LEASE_SECONDS)
    _set_refund_meta(p, "pending")
    await session.commit()
    return op, cfg, op.lease_owner


class _AlreadyRefunded(Exception):
    def __init__(self, payment: Payment):
        self.payment = payment


async def _record_refund_failure(session: AsyncSession, payment_id: uuid.UUID, lease: str, exc: Exception) -> None:
    """Phase 2b (failure): release the lease. Money stays in the wallet; NotImplementedError goes to manual review."""
    p = await _lock_payment(session, payment_id)
    op = await _lock_refund_op(session, payment_id)
    unsupported = isinstance(exc, NotImplementedError)
    if op is not None and op.lease_owner == lease:
        op.status = "manual_review" if unsupported else "failed"
        op.last_error = str(exc)[:500]
        op.lease_owner = op.lease_expires_at = None
        op.finished_at = utcnow()
    _set_refund_meta(p, "failed", refund_error=str(exc)[:300])
    session.add(PaymentAttempt(payment_id=p.id, action="refund", result="failed", data={"error": str(exc)[:500]}))
    await session.commit()


async def finalize_refund(
    session: AsyncSession, payment_id: uuid.UUID, *, actor_id=None, reason: str | None = None, raw: dict | None = None
) -> Payment:
    """Phase 3 (short transaction): the gateway outcome is recorded on the operation, so reverse the ledger exactly once
    (idempotency key), mark the payment REFUNDED and close the operation. Safe to call again after a crash."""
    p = await _lock_payment(session, payment_id)
    op = await _lock_refund_op(session, payment_id)
    if op is None or not op.external_ref:
        raise AppError("REFUND_NOT_CONFIRMED", "نتیجهٔ درگاه برای این استرداد ثبت نشده است.", 409)
    if p.status != P.REFUNDED:
        tx = await wallet.find_tx(session, f"payment:{p.id}")
        if p.status != P.SUCCEEDED or tx is None:
            # The gateway already refunded the money, but our books disagree (payment no longer SUCCEEDED, or no ledger credit to
            # reverse). Never mark it REFUNDED on guesswork: park the operation for a human and keep the evidence.
            op.status, op.finished_at = "manual_review", None
            op.last_error = f"cannot finalize: payment status={p.status}, ledger credit={'present' if tx else 'missing'}"
            op.lease_owner = op.lease_expires_at = None
            _set_refund_meta(p, "manual_review")
            audit.record(
                session,
                "payment.refund_needs_review",
                actor_id=actor_id or op.requested_by,
                actor_type="admin",
                entity_type="payment",
                entity_id=p.id,
                store_id=p.store_id,
                data={"detail": op.last_error},
            )
            await session.commit()
            return p
        await wallet.reverse(
            session,
            tx,
            key=_refund_key(p.id),
            kind="topup_refund",
            actor_id=actor_id or op.requested_by,
            memo=reason or op.reason or "استرداد شارژ",
        )
        p.status = P.REFUNDED
        session.add(PaymentAttempt(payment_id=p.id, action="refund", result="ok", data=raw or {"external_ref": op.external_ref}))
        audit.record(
            session,
            "payment.refunded",
            actor_id=actor_id or op.requested_by,
            actor_type="admin",
            entity_type="payment",
            entity_id=p.id,
            store_id=p.store_id,
            data={"reason": reason or op.reason, "external_ref": op.external_ref, "operation_id": str(op.id)},
        )
    op.status, op.finished_at, op.last_error = "succeeded", utcnow(), None
    op.lease_owner = op.lease_expires_at = None
    _set_refund_meta(p, "succeeded", refund_external_ref=op.external_ref)
    await session.commit()
    return p


async def refund_payment(session: AsyncSession, payment_id: uuid.UUID, *, actor_id, reason: str | None = None) -> Payment:
    """Refund the external payment, then reverse its wallet credit once (durable, three short transactions).

    1. claim: lock the payment, create/reclaim the RefundOperation with a lease, commit;
    2. gateway: call the adapter with NO transaction or lock open, then commit its outcome (external_ref) on the operation;
    3. finalize: reverse the ledger (idempotent key), mark REFUNDED, close the operation.
    A crash after 2 is repaired by ``recover_refunds`` (no second gateway call); an unknown gateway outcome goes to
    manual_review instead of being retried blindly.
    """
    try:
        op, cfg, lease = await _claim_refund(session, payment_id, actor_id=actor_id, reason=reason)
    except _AlreadyRefunded as done:
        return done.payment
    p = await _get_payment(session, payment_id)
    if not op.external_ref:
        try:
            result = await get_adapter(p.provider).refund(p, settings=cfg)
        except Exception as exc:
            log.warning("payment refund failed payment=%s provider=%s", payment_id, p.provider, exc_info=True)
            await _record_refund_failure(session, payment_id, lease, exc)
            if isinstance(exc, NotImplementedError):
                # manual card / destination providers have no automatic refund: a clean 409 for the admin, not a 500
                raise AppError(
                    "REFUND_NOT_SUPPORTED",
                    "این روش پرداخت استرداد خودکار ندارد؛ جبران دستی از کیف پول انجام شود.",
                    409,
                ) from exc
            raise
        await _lock_payment(session, payment_id)
        confirmed = require(await _lock_refund_op(session, payment_id), "refund operation")
        confirmed.external_ref = result.external_ref or f"refund-{confirmed.id}"
        await session.commit()  # the gateway outcome is durable BEFORE the ledger changes
        raw = result.raw
    else:
        raw = None
    return await finalize_refund(session, payment_id, actor_id=actor_id, reason=reason, raw=raw)


async def recover_refunds(session: AsyncSession, *, limit: int = 50) -> dict:
    """Worker sweep: finish refunds whose gateway call succeeded but whose ledger step never committed, and park
    operations whose lease expired without a gateway outcome in manual_review (never re-sent blindly)."""
    ops = (
        await session.scalars(
            select(RefundOperation).where(RefundOperation.status == "processing", RefundOperation.lease_expires_at < utcnow()).limit(limit)
        )
    ).all()
    out = {"finalized": 0, "manual_review": 0}
    for stale in [(o.payment_id, o.external_ref) for o in ops]:
        payment_id, ref = stale
        if ref:
            await finalize_refund(session, payment_id)
            out["finalized"] += 1
            continue
        p = await _lock_payment(session, payment_id)
        op = await _lock_refund_op(session, payment_id)
        if op is not None and op.status == "processing" and not op.external_ref and not _lease_active(op):
            op.status, op.last_error = "manual_review", "gateway outcome unknown after lease expiry"
            op.lease_owner = op.lease_expires_at = None
            _set_refund_meta(p, "manual_review")
            out["manual_review"] += 1
        await session.commit()
    return out


RECON_MIN_AGE = dt.timedelta(minutes=15)  # give the customer's own callback time to arrive first
RECON_BACKOFF_BASE = dt.timedelta(minutes=10)
RECON_BACKOFF_MAX = dt.timedelta(hours=6)
RECON_STALE_AFTER = dt.timedelta(hours=24)  # still pending after this long -> needs human review (alert)
_RECON_NOT_BOUND = ("creating", "create_unknown", "unknown", "create_abandoned")


def _recon_state(p: Payment) -> dict:
    return dict((p.meta or {}).get("reconciliation") or {})


def _recon_due(p: Payment, now: dt.datetime) -> bool:
    st = _recon_state(p)
    next_at = st.get("next_at")
    if next_at:
        try:
            due_at = dt.datetime.fromisoformat(next_at)
        except ValueError:
            due_at = None
        if due_at is not None:
            if due_at.tzinfo is None:
                due_at = due_at.replace(tzinfo=dt.UTC)
            return now >= due_at
    last = st.get("last_at")
    if not last:
        return True
    try:
        last_at = dt.datetime.fromisoformat(last)
    except ValueError:
        return True
    if last_at.tzinfo is None:
        last_at = last_at.replace(tzinfo=dt.UTC)
    wait = min(RECON_BACKOFF_BASE * (2 ** min(int(st.get("count", 0)), 10)), RECON_BACKOFF_MAX)
    return now - last_at >= wait


async def reconcile_pending_gateway_payments(session: AsyncSession, *, limit: int = 25) -> dict:
    """Worker sweep for gateway payments whose callback never arrived (PRE-006).

    Asks the provider (read-only inquiry) about old pending payments. Inquiry NEVER credits anything: the only path that
    can credit is the same verify used by the customer callback (``handle_callback``), which re-checks authority and
    amount and is idempotent through the payment row lock + the ledger key. Outcomes: PAID/VERIFIED -> verify once;
    FAILED -> mark failed; REVERSED / unrecognised / stale -> flagged ``needs_review``; IN_BANK / provider error -> retry
    later with exponential backoff. The provider is called with no DB lock held.
    """
    now = utcnow()
    out = {"checked": 0, "verified": 0, "failed": 0, "needs_review": 0, "pending": 0, "errors": 0}
    # Query the due timestamp in SQL. Filtering only the oldest `limit * 4` rows in Python can starve newer
    # due payments behind a large backlog of older rows still inside exponential backoff. Missing next_at is
    # treated as due so rows written before this field existed remain eligible.
    next_at = Payment.meta["reconciliation"]["next_at"].as_string()
    last_at = Payment.meta["reconciliation"]["last_at"].as_string()
    count = Payment.meta["reconciliation"]["count"].as_integer()
    # Backward compatibility: old rows have last_at/count but no next_at. Translate their existing
    # exponential backoff into SQL predicates, otherwise the same oldest legacy rows could occupy every batch.
    legacy_due = [and_(next_at.is_(None), last_at.is_(None))]
    for attempts in range(6):
        wait = min(RECON_BACKOFF_BASE * (2**attempts), RECON_BACKOFF_MAX)
        count_match = or_(count.is_(None), count <= 0) if attempts == 0 else count == attempts
        legacy_due.append(and_(next_at.is_(None), count_match, last_at <= (now - wait).isoformat()))
    legacy_due.append(and_(next_at.is_(None), count >= 6, last_at <= (now - RECON_BACKOFF_MAX).isoformat()))
    ids = (
        await session.scalars(
            select(Payment.id)
            .where(
                Payment.status == P.PENDING,
                Payment.external_ref.is_not(None),
                Payment.created_at < now - RECON_MIN_AGE,
                or_(next_at <= now.isoformat(), *legacy_due),
            )
            .order_by(Payment.created_at, Payment.id)
            .limit(limit)
        )
    ).all()
    for pid in ids:
        if out["checked"] >= limit:
            break
        # Claim: stamp the attempt under a short row lock so concurrent workers skip this payment, then release the lock.
        p = await session.get(Payment, pid, with_for_update=True, populate_existing=True)
        if p is None or p.status != P.PENDING or not p.external_ref:
            await session.rollback()
            continue
        meta = p.meta or {}
        adapter = None
        try:
            adapter = get_adapter(p.provider)
        except AppError:
            pass
        if (
            adapter is None
            or not _has_external_side_effect(adapter)
            or meta.get("external_operation") in _RECON_NOT_BOUND
            or not _recon_due(p, now)
        ):
            await session.rollback()
            continue
        st = _recon_state(p)
        count = int(st.get("count", 0)) + 1
        wait = min(RECON_BACKOFF_BASE * (2 ** min(count, 10)), RECON_BACKOFF_MAX)
        st.update(last_at=now.isoformat(), count=count, next_at=(now + wait).isoformat())
        p.meta = {**meta, "reconciliation": st}
        provider, store_id, ref, age = (
            p.provider,
            p.store_id,
            p.external_ref,
            now - (p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=dt.UTC)),
        )
        await session.commit()
        out["checked"] += 1
        status: str | None = None
        try:
            store = await session.get(Store, store_id)
            if store is None:
                raise AppError("STORE_NOT_FOUND", "فروشگاه یافت نشد.", 404)
            cfg = await store_payment_settings(session, store, provider, require_enabled=False)
            snapshot = await session.get(Payment, pid)
            await session.commit()  # read-only: release the pooled connection before the outbound call (objects stay loaded)
            status = await adapter.query_payment_status(snapshot, settings=cfg)
        except Exception as exc:  # noqa: BLE001 - any provider/config failure must leave the payment pending and retryable
            await session.rollback()
            session.add(PaymentAttempt(payment_id=pid, action="inquiry", result="error", data={"error": type(exc).__name__}))
            await session.commit()
            out["errors"] += 1
            log.warning("payment inquiry failed payment=%s provider=%s", pid, provider, exc_info=True)
            continue
        session.add(PaymentAttempt(payment_id=pid, action="inquiry", result=str(status)[:30], data={"status": status}))
        await session.commit()
        if status in ("PAID", "VERIFIED"):
            res = await handle_callback(session, provider, {"pid": str(pid), "Authority": ref, "Status": "OK"})
            if res.status == P.SUCCEEDED:
                out["verified"] += 1
            else:
                out["pending"] += 1
        elif status == "FAILED":
            await mark_failed(session, pid, reason="پرداخت در درگاه ناموفق ثبت شده است.")
            out["failed"] += 1
        elif status == "IN_BANK" and age < RECON_STALE_AFTER:
            out["pending"] += 1
        else:
            await _flag_needs_review(session, pid, reason=f"provider_status={status}" if status != "IN_BANK" else "stale_in_bank")
            out["needs_review"] += 1
    return out


async def reconciliation_backlog(session: AsyncSession, now: dt.datetime | None = None) -> dict[str, int]:
    """Count unresolved gateway payments for worker metrics; status is read from the durable Payment rows."""
    now = now or utcnow()
    rows = (
        await session.execute(
            select(Payment.created_at, Payment.meta).where(Payment.status == P.PENDING, Payment.external_ref.is_not(None))
        )
    ).all()
    needs_review = stale_pending = 0
    for created_at, meta in rows:
        state = (meta or {}).get("reconciliation") or {}
        needs_review += int(bool(state.get("needs_review")))
        created_at = created_at if created_at.tzinfo else created_at.replace(tzinfo=dt.UTC)
        stale_pending += int(now - created_at >= RECON_STALE_AFTER)
    return {"needs_review": needs_review, "stale_pending": stale_pending}


async def _flag_needs_review(session: AsyncSession, payment_id: uuid.UUID, *, reason: str) -> None:
    p = await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    if p is None or p.status != P.PENDING or _recon_state(p).get("needs_review"):
        await session.rollback()
        return
    st = _recon_state(p)
    st.update(needs_review=True, reason=reason)
    p.meta = {**(p.meta or {}), "reconciliation": st}
    audit.record(
        session,
        "payment.reconcile_needs_review",
        actor_id=None,
        actor_type="system",
        entity_type="payment",
        entity_id=p.id,
        store_id=p.store_id,
        data={"reason": reason},
    )
    await session.commit()
    log.warning("payment needs review payment=%s reason=%s", payment_id, reason)


async def reconcile_unknown_create(
    session: AsyncSession,
    payment_id: uuid.UUID,
    *,
    action: str,
    actor_id: uuid.UUID,
    external_ref: str | None = None,
    reason: str | None = None,
) -> Payment:
    """Admin resolution of a ``create_unknown`` payment (the only way out; automatic recovery is deliberately absent).

    ``bind``: the admin looked the transaction up at the provider and confirmed it belongs to THIS payment; it is attached and the
    payment becomes a normal pending one, so the customer's callback can verify it. ``abandon``: the provider has no such
    transaction (or it is unwanted); the payment fails and the customer may start over with a new key.
    """
    p = await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    if p is None:
        raise AppError("PAYMENT_NOT_FOUND", "پرداخت یافت نشد.", 404)
    meta = p.meta or {}
    if meta.get("external_operation") not in ("create_unknown", "creating") or p.status != P.PENDING:
        raise AppError("PAYMENT_NOT_RECONCILABLE", "این پرداخت در وضعیت نتیجهٔ نامعلوم نیست.", 409)
    if action == "bind":
        ref = (external_ref or "").strip()
        if not ref:
            raise AppError("PAYMENT_REFERENCE_REQUIRED", "شناسهٔ تراکنش درگاه لازم است.", 400)
        clash = await session.scalar(
            select(Payment.id).where(Payment.provider == p.provider, Payment.external_ref == ref, Payment.id != p.id)
        )
        if clash is not None:
            raise AppError("PAYMENT_REFERENCE_MISMATCH", "این شناسهٔ درگاه پیش‌تر به پرداخت دیگری متصل شده است.", 409)
        p.external_ref = ref
        p.meta = {
            **meta,
            "external_operation": "created",
            "reconciliation_required": False,
            "reconciled_by": str(actor_id),
            "instructions": {},
        }
        session.add(PaymentAttempt(payment_id=p.id, action="reconcile", result="bound", data={"external_ref": ref, "reason": reason}))
    elif action == "abandon":
        p.meta = {**meta, "external_operation": "create_abandoned", "reconciliation_required": False, "reconciled_by": str(actor_id)}
        session.add(PaymentAttempt(payment_id=p.id, action="reconcile", result="abandoned", data={"reason": reason}))
    else:
        raise AppError("PAYMENT_RECONCILE_ACTION", "عملیات نامعتبر است.", 400)
    audit.record(
        session,
        "payment.create_reconciled",
        actor_id=actor_id,
        actor_type="admin",
        entity_type="payment",
        entity_id=p.id,
        store_id=p.store_id,
        data={"action": action, "external_ref": p.external_ref if action == "bind" else None, "reason": reason},
    )
    await session.commit()
    if action == "abandon":
        return await mark_failed(session, p.id, actor_id=actor_id, reason=reason or "ایجاد پرداخت در درگاه تأیید نشد.")
    return p


async def handle_callback(session: AsyncSession, provider: str, params: dict) -> Payment:
    adapter = get_adapter(provider)
    pid = params.get("pid")
    try:
        payment_id = uuid.UUID(pid) if pid else None
    except (ValueError, AttributeError) as exc:
        raise AppError("PAYMENT_NOT_FOUND", "شناسه پرداخت نامعتبر است.", 404) from exc
    # NO row lock and NO open transaction across the gateway call (it can take up to 15 s and would pin a pooled connection):
    # read what is needed, release the connection, verify, then let ``mark_succeeded``/``mark_failed`` lock briefly. Both are
    # idempotent (status + ledger key), so a duplicate or racing callback is safe.
    p = await session.get(Payment, payment_id) if payment_id else None
    if not p or p.provider != provider:
        raise AppError("PAYMENT_NOT_FOUND", "پرداخت یافت نشد.", 404)
    pid_, status = p.id, p.status
    if status == P.SUCCEEDED:
        # The payment id is the only secret an unauthenticated duplicate callback needs: bound what it can make us store.
        seen = await session.scalar(
            select(func.count()).select_from(PaymentAttempt).where(PaymentAttempt.payment_id == pid_, PaymentAttempt.result == "duplicate")
        )
        if (seen or 0) < MAX_DUPLICATE_ATTEMPTS:
            session.add(PaymentAttempt(payment_id=pid_, action="callback", result="duplicate", data=bounded_callback_params(params)))
            await session.commit()
        return p
    store = await session.get(Store, p.store_id)
    if store is None:
        raise AppError("STORE_NOT_FOUND", "فروشگاه یافت نشد.", 404)
    cfg = await store_payment_settings(session, store, provider, require_enabled=False)
    session.expunge(p)  # keep a detached, fully-loaded copy for the adapter
    await (
        session.commit()
    )  # read-only: releases the pooled connection before the outbound HTTP call (expire_on_commit=False keeps objects usable)
    try:
        res = await adapter.verify_callback(params, p, settings=cfg)
    except AppError:
        raise
    except Exception as exc:
        # R-04: a gateway timeout / non-JSON answer must not turn the customer's return trip into a generic 500. Nothing was
        # decided, so the payment stays pending (the reconciliation sweep verifies it later) and the customer lands on its page.
        log.warning("payment callback verification failed payment=%s provider=%s error=%s", pid_, provider, type(exc).__name__)
        session.add(PaymentAttempt(payment_id=pid_, action="callback", result="error", data={"error": type(exc).__name__}))
        await session.commit()
        return p
    operation = (p.meta or {}).get("external_operation")
    if operation in ("creating", "create_unknown", "unknown") and not p.external_ref:
        # A callback authority alone is not enough to bind a lost create response to this payment:
        # another customer's same-amount authority could otherwise be replayed against this pid.
        # Even a positive provider verification is not sufficient without a trusted binding to this
        # payment ID. Keep it pending and retain the result for an authenticated reconciliation flow.
        session.add(
            PaymentAttempt(
                payment_id=pid_,
                action="callback",
                result="unmatched_unknown",
                data={"raw": res.raw, "provider_verification_succeeded": res.succeeded},
            )
        )
        await session.commit()
        return p
    if res.succeeded and res.external_ref:
        locked = await session.get(Payment, pid_, with_for_update=True, populate_existing=True)
        if locked is None:
            raise AppError("PAYMENT_NOT_FOUND", "پرداخت یافت نشد.", 404)
        if locked.external_ref and locked.external_ref != res.external_ref:
            raise AppError("PAYMENT_REFERENCE_MISMATCH", "شناسه پرداخت درگاه با رکورد پرداخت سازگار نیست.", 409)
        if not locked.external_ref:
            locked.external_ref = res.external_ref
    session.add(PaymentAttempt(payment_id=pid_, action="callback", result="ok" if res.succeeded else "failed", data=res.raw))
    await session.commit()
    if not res.succeeded:
        return await mark_failed(session, pid_, reason="پرداخت ناموفق بود.")
    try:
        return await mark_succeeded(session, pid_)
    except AppError as exc:
        if exc.code == "INVALID_PAYMENT_STATE":
            # ``mark_succeeded`` only read/locked the row before refusing, so nothing is pending. No rollback here: it would expire
            # every object the caller still holds (the helper re-locks the row inside the same transaction, which cannot self-block).
            await _flag_paid_but_not_credited(session, pid_, provider_ref=res.external_ref)
        raise


async def _flag_paid_but_not_credited(session: AsyncSession, payment_id: uuid.UUID, *, provider_ref: str | None) -> None:
    """R-01: the provider verified a payment that Melorin had already closed as failed/cancelled.

    By design nothing is credited automatically (a closed payment is never resurrected by a callback; only an admin may approve it),
    but the money is settled at the gateway, so the situation must not stay silent: flag it for review, audit it and tell the admins.
    Idempotent (one flag, one notice per payment); a refunded payment is a plain replay and is not flagged."""
    p = await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    if p is None or p.status not in (P.FAILED, P.CANCELLED):
        await session.commit()  # nothing to write; ends the transaction (releases the row lock) without expiring caller objects
        return
    st = _recon_state(p)
    reason = f"paid_at_gateway_while_{p.status}"
    if st.get("needs_review") and st.get("reason") == reason:
        await session.commit()
        return
    st.update(needs_review=True, reason=reason)
    p.meta = {**(p.meta or {}), "reconciliation": st}
    audit.record(
        session,
        "payment.paid_at_gateway_not_credited",
        actor_id=None,
        actor_type="system",
        entity_type="payment",
        entity_id=p.id,
        store_id=p.store_id,
        data={"reason": reason, "provider": p.provider, "external_ref": p.external_ref or provider_ref},
    )
    await events.emit_admin_notice(
        session,
        "payment_paid_not_credited",
        f"⚠️ پرداخت در درگاه تأیید شد اما در سیستم «{'ناموفق' if p.status == P.FAILED else 'لغوشده'}» ثبت شده و اعتباری داده نشد.\n"
        f"مبلغ: {p.amount:,}\nشناسه: {p.id}\nبررسی دستی لازم است (تأیید ادمین یا استرداد).",
        store_id=p.store_id,
        dedup_key=f"payment-paid-not-credited:{p.id}",
    )
    await session.commit()
    log.warning("payment paid at gateway but not credited payment=%s status=%s", payment_id, p.status)


async def can_review(session: AsyncSession, user: User, payment: Payment) -> bool:
    """Admin, or the owner of the (reseller) store whose destination received the money."""
    if user.is_super_admin:
        return True
    store = await session.get(Store, payment.store_id)
    return bool(store and store.kind == "reseller" and store.owner_user_id == user.id)
