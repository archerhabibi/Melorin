"""Per-store payment destination: the ONE model (``StorePaymentConfiguration``) for the main store and every reseller store.

Before this module the main store used global settings (``card.info``, ``gateway.zarinpal``) with a fallback in
``service.store_payment_settings``. That fallback is gone: the main store is a store like any other. ``legacy_rows`` converts the old
global values once (alembic 0056); after that nobody reads or writes them.

Editing rules (admin panel and reseller panel share them):

* the public part of a destination is validated per provider (``ManualCardPublic``, ``ZarinpalPublic``, ``GenericPublic``): a card
  number must be a real 16-digit card, limits are integers with ``min <= max``, the display order is a small integer;
* secrets are write-only. A blank or missing secret field KEEPS the stored value (``merge_secret``); the admin view only says
  whether a secret exists (and shows a masked hint of the Zarinpal merchant id), never the value;
* ``upsert`` replaces a destination (PUT), ``patch`` changes some of its fields (PATCH); both audit what changed.
"""

import json
import re
import uuid
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import audit
from melorin.core.crypto import decrypt, encrypt
from melorin.core.errors import AppError
from melorin.kernel.models.stores import StorePaymentConfiguration
from melorin.modules.payments.redaction import strip_secrets

# Providers whose destination the admin may edit for the main store.
MAIN_STORE_PROVIDERS = ("manual_card", "zarinpal")
# Settings keys that used to hold the main store's destination. They are reserved now (the admin API refuses to write them).
LEGACY_KEYS = ("card.info", "gateway.zarinpal")
LEGACY_PREFIXES = ("card.", "gateway.", "destination.")
_CARD_FIELDS = ("card_number", "holder", "bank")
_MAX_AMOUNT = 10**12
_AUDITED_LIMITS = ("min_amount", "max_amount", "sort_order")

# Persian and Arabic-Indic digits are accepted in a card number and stored as ASCII.
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _luhn_ok(number: str) -> bool:
    """ISO/IEC 7812 check digit: every bank card (including Shetab cards) has one, so a single mistyped digit is caught."""
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


# ---------------------------------------------------------------------------------------------------------------- public part
class _PublicBase(BaseModel):
    """Fields every destination has: purchase limits (0 / empty = no limit) and the display order (small first)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    min_amount: StrictInt | None = Field(default=None, ge=0, le=_MAX_AMOUNT)
    max_amount: StrictInt | None = Field(default=None, ge=0, le=_MAX_AMOUNT)
    sort_order: StrictInt = Field(default=0, ge=0, le=9999)

    @field_validator("max_amount")
    @classmethod
    def _max_not_below_min(cls, v: int | None, info) -> int | None:
        low = info.data.get("min_amount")
        if v and low and v < low:
            raise ValueError("حداکثر مبلغ نباید از حداقل مبلغ کمتر باشد.")
        return v


class ManualCardPublic(_PublicBase):
    card_number: StrictStr
    holder: StrictStr = Field(min_length=2, max_length=100)
    bank: StrictStr = Field(default="", max_length=60)

    @field_validator("card_number")
    @classmethod
    def _real_card(cls, v: str) -> str:
        digits = re.sub(r"[\s\-]", "", v.translate(_DIGITS))
        if not (len(digits) == 16 and digits.isascii() and digits.isdigit() and _luhn_ok(digits)):
            raise ValueError("شمارهٔ کارت باید ۱۶ رقم و معتبر باشد.")
        return digits


class ZarinpalPublic(_PublicBase):
    sandbox: StrictBool = False


class GenericPublic(_PublicBase):
    """Any other destination (external gateway link, crypto wallet, ...): the typed limits plus plain destination details that the
    customer sees. Credentials never belong here - they go in ``secret``."""

    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    @model_validator(mode="after")
    def _details(self):
        extra = self.model_extra or {}
        if len(extra) > 20:
            raise ValueError("تعداد فیلدهای مقصد بیش از حد مجاز است.")
        for key, value in extra.items():
            if strip_secrets({key: value}) != {key: value}:
                raise ValueError(f"«{key}» شبیه اطلاعات محرمانه است؛ آن را در بخش اطلاعات محرمانه وارد کنید.")
            if not isinstance(value, str | int | float | bool) or (isinstance(value, str) and len(value) > 500):
                raise ValueError(f"مقدار «{key}» نامعتبر است.")
        return self


_PUBLIC_MODELS: dict[str, type[_PublicBase]] = {"manual_card": ManualCardPublic, "zarinpal": ZarinpalPublic}
_FIELD_MESSAGES = {
    "card_number": "شمارهٔ کارت باید ۱۶ رقم و معتبر باشد.",
    "holder": "نام صاحب کارت الزامی است (۲ تا ۱۰۰ نویسه).",
    "bank": "نام بانک حداکثر ۶۰ نویسه است.",
    "min_amount": "حداقل مبلغ باید عدد صحیح غیرمنفی باشد.",
    "max_amount": "حداکثر مبلغ باید عدد صحیح غیرمنفی باشد.",
    "sort_order": "ترتیب نمایش باید عددی صحیح بین ۰ و ۹۹۹۹ باشد.",
    "sandbox": "حالت آزمایشی باید درست یا نادرست باشد.",
}


def _invalid_config(exc: ValidationError) -> AppError:
    fields: dict[str, str] = {}
    for e in exc.errors():
        name = str(e["loc"][0]) if e["loc"] else "public_config"
        if e["type"] == "value_error":
            msg = e["msg"].removeprefix("Value error, ")
        elif e["type"] == "extra_forbidden":
            msg = "این فیلد برای این روش پشتیبانی نمی‌شود."
        elif e["type"] == "missing":
            msg = _FIELD_MESSAGES.get(name, "این فیلد الزامی است.")
        else:
            msg = _FIELD_MESSAGES.get(name, "مقدار نامعتبر است.")
        fields.setdefault(name, msg)
    return AppError("PAYMENT_CONFIG_INVALID", "تنظیمات درگاه نامعتبر است: " + " ".join(fields.values()), 422, {"fields": fields})


def validate_public_config(provider: str, raw: Mapping[str, object]) -> dict:
    """The normalised public configuration of ``provider`` (a card number comes back as 16 ASCII digits), or a 422 that names the fields."""
    model = _PUBLIC_MODELS.get(provider, GenericPublic)
    try:
        return model.model_validate(dict(raw)).model_dump(exclude_none=True)
    except ValidationError as exc:
        raise _invalid_config(exc) from exc


# --------------------------------------------------------------------------------------------------------------------- secrets
class ZarinpalSecretIn(BaseModel):
    """Write-only Zarinpal credentials. Every field follows the same rule: omitted / blank -> keep the stored value; non-blank -> replace.

    ``access_token`` (needed only for refunds) can also be deleted on an explicit ``clear_access_token``. A blank password field is
    never read as a deletion, and replace + delete in one request is ambiguous, so it is refused. ``merchant_id`` is required only
    while none is stored yet.
    """

    model_config = ConfigDict(extra="forbid")

    merchant_id: StrictStr | None = Field(default=None, max_length=128)
    access_token: StrictStr | None = Field(default=None, max_length=2048)
    clear_access_token: StrictBool = False

    @field_validator("merchant_id", "access_token")
    @classmethod
    def _blank_is_not_provided(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    def merged_with(self, stored: Mapping[str, object]) -> dict:
        if self.clear_access_token and self.access_token:
            raise ValueError("send either access_token or clear_access_token, not both")
        merchant = self.merchant_id or stored.get("merchant_id")
        if not merchant:
            raise ValueError("merchant_id is required")
        out: dict = {"merchant_id": merchant}
        token = None if self.clear_access_token else (self.access_token or stored.get("access_token"))
        if token:
            out["access_token"] = token
        return out


def _zarinpal_secret(secret: Mapping[str, object], stored: Mapping[str, object]) -> dict:
    try:
        return ZarinpalSecretIn.model_validate(dict(secret)).merged_with(stored)
    except (ValidationError, ValueError) as exc:
        raise AppError(
            "PAYMENT_CONFIG_INVALID",
            "اطلاعات محرمانهٔ زرین‌پال نامعتبر است (Merchant ID الزامی است و فقط یکی از «جایگزینی توکن» یا «حذف توکن» مجاز است).",
            422,
            {"fields": {"secret": "اطلاعات محرمانهٔ زرین‌پال نامعتبر است."}},
        ) from exc


def merge_secret(provider: str, stored: Mapping[str, object], incoming: Mapping[str, object]) -> dict:
    """The secret to store after an edit: blank / missing fields keep their stored value, non-blank ones replace it."""
    if provider == "zarinpal":
        return _zarinpal_secret(incoming, stored)
    out = dict(stored)
    for key, value in incoming.items():
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        out[key] = value.strip() if isinstance(value, str) else value
    return out


def _stored_secret(row: StorePaymentConfiguration | None) -> dict:
    return json.loads(decrypt(row.secret_enc) or "{}") if row is not None and row.secret_enc else {}


def _hint(value: str) -> str:
    """A recognisable but useless fragment of an identifier (last four characters)."""
    return "••••" + value[-4:] if len(value) >= 8 else "••••"


# -------------------------------------------------------------------------------------------------------------------- legacy
def is_legacy_key(key: str) -> bool:
    return key.startswith(LEGACY_PREFIXES)


def legacy_rows(settings: Mapping[str, object]) -> list[tuple[str, dict, dict]]:
    """Pure conversion of the old global values to ``(provider, public_config, secret)``; incomplete destinations are skipped."""
    out: list[tuple[str, dict, dict]] = []
    card = settings.get("card.info")
    if isinstance(card, dict) and card.get("card_number") and card.get("holder"):
        out.append(("manual_card", {k: card.get(k, "") for k in _CARD_FIELDS}, {}))
    zp = settings.get("gateway.zarinpal")
    if isinstance(zp, dict) and zp.get("merchant_id"):
        secret = {k: zp[k] for k in ("merchant_id", "access_token") if zp.get(k)}
        out.append(("zarinpal", {"sandbox": bool(zp.get("sandbox"))}, secret))
    return out


def admin_view(row: StorePaymentConfiguration) -> dict:
    """What the admin screen shows. Secrets are write-only: only their presence (and the NAMES of the stored fields) is exposed, and
    the Zarinpal merchant id appears as a masked hint. Whoever edits leaves a secret field blank to keep it."""
    secret = _stored_secret(row)
    out = {
        "provider": row.provider,
        "is_enabled": row.is_enabled,
        "public_config": strip_secrets(row.public_config or {}),
        "has_secret": bool(row.secret_enc),
        "secret_fields": sorted(secret),
    }
    if row.provider == "zarinpal":
        merchant = str(secret.get("merchant_id") or "")
        out["has_merchant_id"] = bool(merchant)
        out["merchant_id_hint"] = _hint(merchant) if merchant else ""
        # Only the *presence* of the refund token is ever exposed, never its value.
        out["has_access_token"] = bool(secret.get("access_token"))
    return out


def _order_key(row: StorePaymentConfiguration) -> tuple[int, str]:
    order = (row.public_config or {}).get("sort_order")
    return (order if isinstance(order, int) and not isinstance(order, bool) else 0, row.provider)


async def list_configs(session: AsyncSession, store_id: uuid.UUID) -> list[StorePaymentConfiguration]:
    """A store's destinations in display order (``sort_order`` ascending, then provider name)."""
    rows = (await session.scalars(select(StorePaymentConfiguration).where(StorePaymentConfiguration.store_id == store_id))).all()
    return sorted(rows, key=_order_key)


async def _locked_row(session: AsyncSession, store_id: uuid.UUID, provider: str) -> StorePaymentConfiguration | None:
    """The destination row, locked until the request commits: two concurrent edits queue instead of overwriting each other."""
    return await session.scalar(
        select(StorePaymentConfiguration)
        .where(StorePaymentConfiguration.store_id == store_id, StorePaymentConfiguration.provider == provider)
        .with_for_update()
    )


def _changed_public(before: Mapping[str, object], after: Mapping[str, object]) -> dict:
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    data: dict = {"changed_fields": changed}
    for key in _AUDITED_LIMITS:
        if key in changed:
            data[key] = [before.get(key), after.get(key)]
    if "card_number" in changed:  # the card is shown to customers anyway; the audit keeps only its last digits
        data["card_last4"] = [str(before.get("card_number") or "")[-4:], str(after.get("card_number") or "")[-4:]]
    return data


async def upsert(
    session: AsyncSession,
    *,
    store_id: uuid.UUID,
    provider: str,
    is_enabled: bool,
    public_config: dict | None,
    secret: dict | None,
    actor_id: uuid.UUID,
    actor_type: str,
) -> StorePaymentConfiguration:
    """Create or replace one destination and audit it; the caller commits.

    ``public_config`` is validated (and normalised) per provider; ``None`` keeps the stored one. ``secret=None`` keeps the stored
    secret and a given secret is merged into it (``merge_secret``: blank fields keep their value). Everything is validated BEFORE the
    row is touched, so a refused request leaves nothing half-applied. The row is locked while it is read, so concurrent edits queue.
    """
    from melorin.modules.payments.adapters.registry import get_adapter

    get_adapter(provider)  # unknown provider -> the registry's own error
    row = await _locked_row(session, store_id, provider)
    before = dict(row.public_config or {}) if row is not None else {}
    new_public = before if (public_config is None and row is not None) else validate_public_config(provider, public_config or {})
    stored = _stored_secret(row)
    new_secret = merge_secret(provider, stored, secret) if secret is not None else None
    if provider == "zarinpal" and is_enabled and not (new_secret or stored).get("merchant_id"):
        raise AppError(
            "PAYMENT_CONFIG_INVALID",
            "برای فعال‌سازی زرین‌پال Merchant ID لازم است.",
            422,
            {"fields": {"secret": "Merchant ID الزامی است."}},
        )
    token_changed = provider == "zarinpal" and new_secret is not None and new_secret.get("access_token") != stored.get("access_token")
    was_enabled = row.is_enabled if row is not None else None
    created = row is None
    if row is None:
        row = StorePaymentConfiguration(store_id=store_id, provider=provider)
        session.add(row)
    row.is_enabled, row.public_config, row.updated_by = is_enabled, new_public, actor_id
    if new_secret is not None:
        row.secret_enc = encrypt(json.dumps(new_secret))
    audit.record(
        session,
        "store.payment_config_updated",
        actor_id=actor_id,
        actor_type=actor_type,
        entity_type="store",
        entity_id=store_id,
        store_id=store_id,
        data={
            "provider": provider,
            "enabled": is_enabled,
            "was_enabled": was_enabled,
            "created": created,
            "secret_changed": new_secret is not None and new_secret != stored,
            "access_token_changed": token_changed,
            **_changed_public(before, new_public),
        },
    )
    return row


async def patch(
    session: AsyncSession,
    *,
    store_id: uuid.UUID,
    provider: str,
    is_enabled: bool | None,
    public_config: dict | None,
    secret: dict | None,
    actor_id: uuid.UUID,
    actor_type: str,
) -> StorePaymentConfiguration:
    """Change some fields of an EXISTING destination: ``public_config`` is merged over the stored one (then validated as a whole),
    ``is_enabled`` and ``secret`` are applied when given. A destination that was never configured answers 404; the caller commits."""
    row = await _locked_row(session, store_id, provider)
    if row is None:
        raise AppError("PAYMENT_DESTINATION_NOT_FOUND", "این روش پرداخت هنوز تنظیم نشده است.", 404)
    merged = {**(row.public_config or {}), **public_config} if public_config is not None else None
    return await upsert(
        session,
        store_id=store_id,
        provider=provider,
        is_enabled=row.is_enabled if is_enabled is None else is_enabled,
        public_config=merged,
        secret=secret,
        actor_id=actor_id,
        actor_type=actor_type,
    )


def require_main_store_provider(provider: str) -> None:
    if provider not in MAIN_STORE_PROVIDERS:
        raise AppError("PAYMENT_PROVIDER_UNSUPPORTED", "این روش برای فروشگاه اصلی قابل تنظیم نیست.", 400)
