import uuid

from fastapi import APIRouter, Header

from melorin.core.deps import Session, StoreCtx
from melorin.core.scope import StoreScope
from melorin.modules.orders import queries, service
from melorin.kernel.models.orders import Order
from melorin.modules.orders.schemas import CreateOrder, OrderOut, ReturnOut, ReturnPreviewOut, ReturnRequestIn
from melorin.kernel.models.vpn import AccountReturn
from melorin.modules.orders.service import account_return

router = APIRouter(tags=["orders"])


def out(o: Order) -> OrderOut:
    return OrderOut(
        id=o.id,
        number=o.number,
        store_id=o.store_id,
        user_id=o.user_id,
        product_id=o.product_id,
        kind=o.kind,
        renewal_mode=o.renewal_mode,
        status=o.status,
        payment_method=o.payment_method,
        channel=o.channel,
        currency=o.currency,
        unit_price=o.unit_price,
        discount=o.discount,
        total=o.total,
        refunded_total=o.refunded_total,
        net_total=max(0, o.total - o.refunded_total),
        coupon_code=o.coupon_code,
        product_snapshot=o.product_snapshot,
        vpn_account_id=o.vpn_account_id,
        bundle_id=o.bundle_id,
        selected_destination_id=o.selected_destination_id,
        requested_account_name=o.requested_account_name,
        needs_review=o.needs_review,
        created_at=o.created_at,
        paid_at=o.paid_at,
        completed_at=o.completed_at,
    )


@router.post("/stores/{store_id}/orders", response_model=OrderOut, status_code=201)
async def create_order(
    body: CreateOrder,
    ctx: StoreCtx,
    session: Session,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=100),
):
    o = await service.create_order(
        session,
        ctx,
        product_id=body.product_id,
        payment_method=body.payment_method,
        idempotency_key=idempotency_key,
        coupon_code=body.coupon_code,
        kind=body.kind,
        vpn_account_id=body.vpn_account_id,
        bundle_id=body.bundle_id,
        selected_destination_id=body.selected_destination_id,
        account_name=body.account_name,
        channel="web",
        renewal_mode=body.renewal_mode,
    )
    return out(o)


@router.post("/stores/{store_id}/test-account", response_model=OrderOut, status_code=201)
async def test_account(ctx: StoreCtx, session: Session):
    return out(await service.create_test_order(session, ctx, "web"))


@router.get("/stores/{store_id}/orders", response_model=list[OrderOut])
async def list_orders(ctx: StoreCtx, session: Session):
    """Only the caller's own orders of THIS store."""
    rows = await queries.recent_for_scope(session, list(StoreScope.of(ctx).where(Order)))
    return [out(o) for o in rows]


@router.get("/stores/{store_id}/orders/{order_id}", response_model=OrderOut)
async def get_order(order_id: uuid.UUID, ctx: StoreCtx, session: Session):
    """One of the caller's own orders of THIS store (another user's or another store's order: 404). Admins use /admin/orders."""
    return out(await StoreScope.of(ctx).get(session, Order, order_id, "سفارش"))


@router.get("/stores/{store_id}/vpn-accounts/{account_id}/return-preview", response_model=ReturnPreviewOut, tags=["vpn-accounts"])
async def return_preview(account_id: uuid.UUID, ctx: StoreCtx, session: Session):
    """Approximate refund before reason selection and explicit confirmation."""
    return await account_return.preview_return(session, StoreScope.of(ctx), account_id)


@router.post("/stores/{store_id}/vpn-accounts/{account_id}/return", response_model=ReturnOut, tags=["vpn-accounts"])
async def return_vpn_account(account_id: uuid.UUID, body: ReturnRequestIn, ctx: StoreCtx, session: Session):
    """Run the Core customer-return saga; the customer never triggers panel or wallet operations directly."""
    row = await account_return.request_return(session, StoreScope.of(ctx), account_id, reason=body.reason, confirm=body.confirm)
    order = await session.get(Order, row.order_id)
    messages = {
        "pending_admin": "درخواست شما در انتظار بررسی فروشگاه است؛ اکانت تا پایان بررسی غیرفعال می‌ماند.",
        "refunding": "مبلغ به کیف پول برگشت داده شده و حذف نهایی اکانت در حال تکمیل است.",
        "refunded": "مرجوعی اکانت تکمیل شده است.",
        "failed": "مرجوعی انجام نشد و وضعیت قبلی اکانت بازیابی شد.",
        "restore_failed": "بازیابی اکانت در حال پیگیری است؛ مبلغی جابه‌جا نشده است.",
        "rejected": "درخواست مرجوعی رد شد و وضعیت قبلی اکانت بازیابی شد.",
        "disabling": "درخواست در حال بررسی و غیرفعال‌سازی امن اکانت است.",
    }
    return ReturnOut(
        id=row.id,
        order_id=row.order_id,
        status=row.status,
        reason=row.reason,
        refund_amount=int(row.amount or 0),
        deducted_amount=int(row.deducted_amount or 0),
        currency=order.currency if order else "IRT",
        requested_at=row.requested_at,
        completed_at=row.completed_at,
        message=messages.get(row.status, "درخواست مرجوعی ثبت شد."),
    )


@router.get("/stores/{store_id}/account-returns/{return_id}", response_model=ReturnOut, tags=["vpn-accounts"])
async def get_return(return_id: uuid.UUID, ctx: StoreCtx, session: Session):
    """A customer can inspect only their own return in the current store."""
    row = await StoreScope.of(ctx).get(session, AccountReturn, return_id, "درخواست مرجوعی")
    order = await session.get(Order, row.order_id)
    messages = {
        "pending_admin": "درخواست شما در انتظار بررسی فروشگاه است.",
        "refunding": "مبلغ برگشت داده شده و حذف اکانت در حال تکمیل است.",
        "refunded": "مرجوعی تکمیل شد.",
        "failed": "مرجوعی انجام نشد و اکانت به وضعیت قبلی برگشت.",
        "restore_failed": "بازیابی وضعیت قبلی اکانت در حال پیگیری است.",
        "rejected": "درخواست رد شد و وضعیت قبلی اکانت بازیابی شد.",
        "disabling": "در حال بررسی نهایی درخواست هستیم.",
    }
    return ReturnOut(
        id=row.id,
        order_id=row.order_id,
        status=row.status,
        reason=row.reason,
        refund_amount=int(row.amount or 0),
        deducted_amount=int(row.deducted_amount or 0),
        currency=order.currency if order else "IRT",
        requested_at=row.requested_at,
        completed_at=row.completed_at,
        message=messages.get(row.status, "درخواست مرجوعی ثبت شد."),
    )
