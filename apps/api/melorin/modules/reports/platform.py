"""What counts as the platform's own money in admin reports.

A reseller store's customers pay the reseller (cards, gateways, wallet top-ups); none of it reaches the platform. The
platform is paid by the main store's customers and by resellers topping up their own balance - both are main-store
payments. So every platform-wide total counts main-store payments only; one reseller store's figures are shown only when
that store is asked for by name.
"""

from sqlalchemy import ColumnElement, select

from melorin.kernel.models.payments import Payment
from melorin.kernel.models.stores import Store


def platform_payments() -> ColumnElement[bool]:
    return Payment.store_id.in_(select(Store.id).where(Store.kind == "main"))
