"""Serving a payment's receipt picture. Files stay private and every view is audited; the CALLER has already decided who may see it."""

from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import audit
from melorin.core.errors import NotFound
from melorin.core.storage import get_storage
from melorin.kernel.models.payments import Payment
from melorin.kernel.models.system import FileObject


async def response(session: AsyncSession, payment: Payment | None, *, actor_id, actor_type: str) -> Response:
    fo = await session.get(FileObject, payment.receipt_file_id) if payment and payment.receipt_file_id else None
    if payment is None or fo is None:
        raise NotFound("رسید")
    data = await get_storage().get(fo.storage_key)
    audit.record(
        session,
        "payment.receipt_viewed",
        actor_id=actor_id,
        actor_type=actor_type,
        entity_type="payment",
        entity_id=payment.id,
        store_id=payment.store_id,
    )
    await session.commit()
    return Response(
        content=data,
        media_type=fo.content_type,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"},
    )
