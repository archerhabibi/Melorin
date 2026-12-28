import datetime as dt
import uuid

from pydantic import BaseModel, Field


class CreateOrder(BaseModel):
    product_id: uuid.UUID
    payment_method: str = Field(default="wallet", pattern="^wallet$")  # v1.1: wallet-only checkout
    coupon_code: str | None = Field(default=None, max_length=50)
    kind: str = Field(default="purchase", pattern="^(purchase|renewal)$")
    vpn_account_id: uuid.UUID | None = None
    bundle_id: uuid.UUID | None = None
    selected_destination_id: uuid.UUID | None = None
    account_name: str | None = Field(default=None, max_length=40)
    renewal_mode: str = Field(default="replace", pattern="^(replace|queue)$")  # PG-09: only meaningful for kind=renewal


class OrderOut(BaseModel):
    id: uuid.UUID
    number: str
    store_id: uuid.UUID
    user_id: uuid.UUID
    product_id: uuid.UUID
    kind: str
    renewal_mode: str = "replace"
    status: str
    payment_method: str
    channel: str
    currency: str
    unit_price: int
    discount: int
    total: int
    coupon_code: str | None
    product_snapshot: dict
    vpn_account_id: uuid.UUID | None
    bundle_id: uuid.UUID | None = None
    selected_destination_id: uuid.UUID | None = None
    requested_account_name: str | None = None
    needs_review: bool
    created_at: dt.datetime
    paid_at: dt.datetime | None
    completed_at: dt.datetime | None
    payment_id: uuid.UUID | None = None
    payment_instructions: dict | None = None
