import datetime as dt
import uuid

from pydantic import BaseModel, Field, field_validator

from melorin.core.limits import MAX_MONEY


class WalletOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    kind: str
    currency: str
    balance: int
    # The owner's numeric Telegram ID (identities.subject of provider "telegram"); None when no Telegram is linked.
    telegram_id: str | None = None


class LedgerEntryOut(BaseModel):
    transaction_id: uuid.UUID
    kind: str
    amount: int
    balance_after: int | None
    memo: str | None
    order_id: uuid.UUID | None
    created_at: dt.datetime


class ManualWalletAdjustmentIn(BaseModel):
    """Signed amount: positive credits, negative debits. Zero is not an operation."""

    amount: int = Field(ge=-MAX_MONEY, le=MAX_MONEY)
    reason: str = Field(min_length=3, max_length=500)
    reference: str | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=100)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("دلیل باید دست‌کم ۳ نویسه باشد.")
        return value

    @field_validator("reference")
    @classmethod
    def clean_reference(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None
