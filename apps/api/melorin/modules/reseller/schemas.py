import datetime as dt
import uuid

from typing import Annotated

from pydantic import BaseModel, Field, HttpUrl, StringConstraints, field_validator, model_validator

from melorin.core.brand import normalize_store_name
from melorin.modules.catalog.schemas import BrandingChanges, RenewalOut
from melorin.core.limits import MAX_MONEY


class ApplicationIn(BaseModel):
    """Reseller application. ``bot_token`` may come with the request (web form: one step) or be left out (Telegram: request first,
    the token is collected after the admin approves). A ``domain`` is never required: a reseller starts with the bot only and the
    admin adds a domain later, which switches the reseller's website on."""

    store_name: str = Field(min_length=2, max_length=200)

    @field_validator("store_name")
    @classmethod
    def _clean_store_name(cls, v: str) -> str:
        """The applicant's store name becomes the brand its customers see (ADR-R3): same rules as every other store name."""
        name = normalize_store_name(v)  # ValueError -> a 422 with the Persian reason
        if len(name) < 2:
            raise ValueError("نام فروشگاه باید دست‌کم ۲ نویسه باشد.")
        return name

    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=2000)] = Field(
        description="required: why the applicant wants a reseller store (min 20 characters)"
    )
    target_store_id: uuid.UUID | None = None
    domain: str | None = Field(
        default=None, min_length=4, max_length=255, description="store hostname, e.g. shop.example.com (scheme/path are stripped)"
    )
    bot_token: str | None = Field(
        default=None,
        min_length=20,
        max_length=100,
        repr=False,
        description="reseller Telegram bot token from BotFather; stored encrypted, never returned",
    )

    @model_validator(mode="after")
    def _domain_needs_bot(self):
        if self.domain is not None and self.bot_token is None:
            raise ValueError("domain can only be sent together with bot_token")
        return self


class ApplicationDetailsIn(BaseModel):
    """Second step of an approved request: the reseller's bot token (and, optionally, a store hostname)."""

    domain: str | None = Field(default=None, min_length=4, max_length=255)
    bot_token: str = Field(min_length=20, max_length=100, repr=False)


class StoreBrandingUpdate(BaseModel):
    """Only what is sent changes: single branding settings and single bot texts."""

    branding: BrandingChanges | None = None
    bot_messages: dict | None = None


class CustomerOut(BaseModel):
    user_id: uuid.UUID
    display_name: str | None
    email: str | None
    status: str
    joined_at: dt.datetime
    telegram_id: str | None = None


class CustomerWalletAdjustment(BaseModel):
    """Reseller top-up/correction of its own customer's wallet in its own store (v1.1)."""

    amount: int = Field(
        ge=-MAX_MONEY, le=MAX_MONEY, description="positive = top-up (cash received by the reseller), negative = correction within balance"
    )
    reason: str = Field(min_length=3, max_length=500)
    reference: str | None = Field(default=None, max_length=200, description="receipt / transfer reference")
    idempotency_key: str = Field(min_length=8, max_length=100)


class PaymentConfigIn(BaseModel):
    """Replace one payment destination (PUT). Validated per provider (``payments.store_config``)."""

    is_enabled: bool = True
    public_config: dict = Field(
        default_factory=dict,
        description="manual_card: card_number (16 digits), holder, bank?, min_amount?, max_amount?, sort_order?; zarinpal: sandbox?, min_amount?, max_amount?, sort_order?",
    )
    secret: dict | None = Field(
        default=None,
        description="write-only gateway secrets; a blank or missing field keeps the stored value. zarinpal: {merchant_id?, access_token?, clear_access_token?}; access_token is only needed for refunds",
    )


class PaymentConfigPatchIn(BaseModel):
    """Change some fields of an existing payment destination (PATCH): only what is sent changes."""

    is_enabled: bool | None = None
    public_config: dict | None = Field(default=None, description="merged over the stored public configuration, then validated as a whole")
    secret: dict | None = Field(default=None, description="write-only; a blank or missing field keeps the stored value")

    @model_validator(mode="after")
    def _something_to_change(self):
        if not self.model_fields_set:
            raise ValueError("send at least one of is_enabled, public_config, secret")
        return self


class PaymentDestinationOut(BaseModel):
    """A payment destination as the admin / reseller screen sees it. Secrets are never included: only whether they exist."""

    provider: str
    is_enabled: bool
    public_config: dict
    has_secret: bool
    secret_fields: list[str] = Field(default_factory=list, description="names of the stored secret fields, never their values")
    has_merchant_id: bool | None = Field(default=None, description="zarinpal only")
    merchant_id_hint: str | None = Field(default=None, description="zarinpal only: masked, e.g. '••••1a2b'")
    has_access_token: bool | None = Field(default=None, description="zarinpal only")


class PaymentReview(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


class ApiCredentialIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    scopes: list[str] = Field(default_factory=lambda: ["catalog:read", "customers:read", "orders:read"])
    rate_limit_per_minute: int = Field(default=120, ge=1, le=6000)
    ip_allowlist: list[str] | None = None
    activate: bool = True
    expires_at: dt.datetime | None = None


class WebhookEndpointIn(BaseModel):
    url: HttpUrl
    events: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=200)


class WebhookEndpointPatch(BaseModel):
    url: HttpUrl | None = None
    events: list[str] | None = None
    description: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, pattern="^(active|disabled)$")


class PriceIn(BaseModel):
    """Retail price of one product in the reseller's own store. Null or 0 removes the price (product hidden)."""

    customer_price: int | None = Field(default=None, ge=0, le=MAX_MONEY)


class PriceBatchItem(BaseModel):
    """One price edit: ``bundle_id`` = the sales bundle the price is for, or null for the store-wide price of the package.
    ``customer_price`` null or 0 removes that price (a bundle then falls back to the store-wide price)."""

    bundle_id: uuid.UUID | None = None
    product_id: uuid.UUID
    customer_price: int | None = Field(default=None, ge=0, le=10**12)


class PriceBatchIn(BaseModel):
    items: list[PriceBatchItem] = Field(min_length=1, max_length=500)


class OwnerRenewalOut(RenewalOut):
    """A reseller's renewal offer: the same promise the account's holder would get, plus who pays (Core's words)."""

    payer_note: str | None = None


class ResellerOrderOut(BaseModel):
    id: uuid.UUID
    number: str
    kind: str
    status: str
    total: int
    refunded_total: int
    reseller_cost: int
    reseller_cost_refunded: int
    currency: str
    customer_name: str | None
    username: str | None
    created_at: dt.datetime
    return_open: bool
    refundable: bool


class ResellerRefundIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class ResellerRefundQuoteOut(BaseModel):
    order_id: uuid.UUID
    number: str
    currency: str
    customer_refund: int
    reseller_cost: int
    cost_returned: int
    rule: str
    message: str


class ResellerReturnOut(BaseModel):
    id: uuid.UUID
    status: str
    reason: str
    automatic: bool
    customer_name: str | None
    username: str
    order_id: uuid.UUID
    order_number: str
    gross_paid: int
    refund_amount: int
    deducted_amount: int
    currency: str
    used_bytes: int
    limit_bytes: int
    returns_in_window: int
    requested_at: dt.datetime
    reviewed_at: dt.datetime | None
    rejection_reason: str | None
    error: str | None


class ResellerReturnRejectIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class ResellerReturnDecisionOut(BaseModel):
    id: uuid.UUID
    status: str
    refund_amount: int
    deducted_amount: int
    error: str | None


class ResellerTeamAddIn(BaseModel):
    account: str = Field(min_length=3, max_length=320)  # e-mail, Telegram numeric id or @username


class ResellerTeamMemberOut(BaseModel):
    user_id: uuid.UUID
    name: str | None
    email: str | None
    telegram_id: str | None
    telegram_username: str | None
    primary: bool


class ResellerTeamOut(BaseModel):
    items: list[ResellerTeamMemberOut]
    can_manage: bool
    limit: int
