"""Small operational CLI for first-install administration."""

import argparse
import asyncio
import uuid
from melorin.domain.timeutil import utcnow
import base64
import binascii
import getpass

from sqlalchemy import select

from melorin.core.config import get_settings, is_placeholder_value
from melorin.core.db import session_factory
from melorin.core.security import hash_password
from melorin.core.crypto import encrypt
from melorin.core import admin_telegram, settings_store
from melorin.core.brand import DEFAULT_MAIN_STORE_NAME, normalize_store_name
from melorin.core.errors import AppError
from melorin import models  # noqa: F401
from melorin.kernel.models.catalog import Product, StoreProduct
from melorin.kernel.models.identity import Identity, User
from melorin.kernel.models.stores import Store, StoreMembership
from melorin.kernel.models.system import OutboxEvent


async def bootstrap() -> None:
    settings = get_settings()
    if not settings.bootstrap_admin_email or not settings.bootstrap_admin_password:
        raise SystemExit("MELORIN_BOOTSTRAP_ADMIN_EMAIL and MELORIN_BOOTSTRAP_ADMIN_PASSWORD are required")
    # V-004: the login schema uses pydantic's EmailStr (email-validator), which refuses special-use domains (.test, .local,
    # .invalid ...). Validate with the SAME library here so an unusable admin e-mail fails the install loudly instead of
    # creating a super-admin who is locked out forever with HTTP 422.
    try:
        from email_validator import EmailNotValidError, validate_email

        validate_email(settings.bootstrap_admin_email.strip(), check_deliverability=False)
    except EmailNotValidError as exc:
        raise SystemExit(
            f"MELORIN_BOOTSTRAP_ADMIN_EMAIL is not accepted by the login validator ({exc}). "
            "Use a real address on a public domain (not .test/.local/.invalid/.example)."
        ) from exc
    if (
        len(settings.bootstrap_admin_password) < 24
        or settings.bootstrap_admin_password in {"change-me-now", "password"}
        or is_placeholder_value(settings.bootstrap_admin_password)
    ):
        raise SystemExit("MELORIN_BOOTSTRAP_ADMIN_PASSWORD must be a strong one-time credential")
    totp_secret = (settings.bootstrap_admin_totp_secret or "").strip().upper()
    try:
        if len(totp_secret) < 16:
            raise ValueError
        base64.b32decode(totp_secret + "=" * (-len(totp_secret) % 8), casefold=True)
    except (binascii.Error, ValueError) as exc:
        raise SystemExit("MELORIN_BOOTSTRAP_ADMIN_TOTP_SECRET is required for the first admin bootstrap") from exc
    try:
        main_store_name = normalize_store_name(getattr(settings, "bootstrap_main_store_name", None) or DEFAULT_MAIN_STORE_NAME)
    except ValueError as exc:
        raise SystemExit(f"MELORIN_BOOTSTRAP_MAIN_STORE_NAME is not usable: {exc}") from exc
    async with session_factory()() as session:
        email = settings.bootstrap_admin_email.strip().lower()
        user = await session.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                display_name="Admin",
                password_hash=await hash_password(settings.bootstrap_admin_password),
                is_super_admin=True,
                admin_roles=["owner"],
                is_active=True,
                locale="fa",
            )
            session.add(user)
            await session.flush()
        else:
            user.is_super_admin = True
            user.admin_roles = ["owner"]  # the bootstrap admin is the first owner (docs/09-ADMIN-UI-ARCHITECTURE.md)
            user.is_active = True
            if not user.password_hash:
                user.password_hash = await hash_password(settings.bootstrap_admin_password)
        if settings.bootstrap_admin_totp_secret:
            user.totp_secret_enc = encrypt(totp_secret)
            user.totp_enabled = True
            user.totp_last_counter = None
        if await session.scalar(select(Identity).where(Identity.provider == "email", Identity.subject == email)) is None:
            session.add(Identity(user_id=user.id, provider="email", subject=email, verified_at=utcnow()))

        tg_note = ""
        tg_raw = (getattr(settings, "bootstrap_admin_telegram_id", None) or "").strip()
        if tg_raw:
            try:
                tg_note = f" telegram_id={await admin_telegram.link(session, user, tg_raw)}"
            except AppError as exc:
                # A wrong or already-used ID must not stop the first install: the admin can set it later (Admin panel or CLI).
                print(f"warning: the admin Telegram ID was not linked: {exc.message}")

        store = await session.scalar(select(Store).where(Store.kind == "main"))
        if store is None:
            store = Store(kind="main", name=main_store_name, slug="main", currency=settings.default_currency, status="active")
            session.add(store)
            await session.flush()
        membership = await session.scalar(
            select(StoreMembership).where(StoreMembership.store_id == store.id, StoreMembership.user_id == user.id)
        )
        if membership is None:
            session.add(StoreMembership(store_id=store.id, user_id=user.id, role="owner", status="active"))
        else:
            membership.role, membership.status = "owner", "active"
        for key, value in settings_store.DEFAULTS.items():
            if await session.scalar(select(settings_store.SystemSetting).where(settings_store.SystemSetting.key == key)) is None:
                await settings_store.set_value(session, key, value)
        if settings.seed_demo_data:
            product = await session.scalar(select(Product).where(Product.code == "TEST"))
            if product is None:
                product = Product(
                    code="TEST",
                    name="Test VPN",
                    description="Development-only test plan",
                    category="test",
                    duration_days=1,
                    traffic_gb=1,
                    max_devices=1,
                    main_price=0,
                    reseller_price=0,
                    currency=store.currency,
                    is_active=True,
                    is_test=True,
                    sort=999,
                )
                session.add(product)
                await session.flush()
            link = await session.scalar(
                select(StoreProduct).where(StoreProduct.store_id == store.id, StoreProduct.product_id == product.id)
            )
            if link is None:
                session.add(StoreProduct(store_id=store.id, product_id=product.id, is_enabled=True, is_listed=False))
        await session.commit()
        print(f"bootstrap complete: admin={email} main_store={store.slug} demo_seeded={settings.seed_demo_data}{tg_note}")


async def outbox_replay(event_id: str) -> None:
    async with session_factory()() as session:
        event = await session.get(OutboxEvent, uuid.UUID(event_id))
        if event is None:
            raise SystemExit("outbox event not found")
        event.status, event.locked_at, event.available_at = "pending", None, utcnow()
        event.last_error = None
        await session.commit()
        print(f"outbox replay queued: {event.id}")


async def rotate_encryption_key(new_key: str | None = None) -> None:
    """Re-encrypt every encrypted column with the PRIMARY key.

    Procedure (zero downtime): 1) generate a key; 2) set ``MELORIN_ENCRYPTION_KEY=<new>`` and
    ``MELORIN_ENCRYPTION_KEY_PREVIOUS=<old>``; 3) run this command; 4) remove the previous key.
    Passing ``new_key`` is still accepted: it is validated and must equal the configured primary key.
    """
    from cryptography.fernet import Fernet
    from sqlalchemy import select

    from cryptography.fernet import MultiFernet
    from melorin.kernel.models.stores import ResellerApplication, Store, StorePaymentConfiguration
    from melorin.kernel.models.vpn import Panel, VpnAccount  # noqa: F401
    from melorin.kernel.models.webhooks import WebhookEndpoint

    settings = get_settings()
    if not settings.encryption_key:
        raise SystemExit("current MELORIN_ENCRYPTION_KEY (the NEW primary key) is required")
    if new_key:
        Fernet(new_key.encode())  # validates format (ValueError on garbage)
        if new_key != settings.encryption_key:
            raise SystemExit("the key argument must equal MELORIN_ENCRYPTION_KEY; put the old key in MELORIN_ENCRYPTION_KEY_PREVIOUS")
    older = [k.strip() for k in (getattr(settings, "encryption_key_previous", "") or "").split(",") if k.strip()]
    try:
        mf = MultiFernet([Fernet(k.encode()) for k in [settings.encryption_key, *older]])  # first key encrypts, all decrypt
    except (ValueError, TypeError) as exc:
        raise SystemExit("MELORIN_ENCRYPTION_KEY / MELORIN_ENCRYPTION_KEY_PREVIOUS must be valid Fernet keys") from exc
    targets = [
        (Store, "bot_token_enc"),
        (ResellerApplication, "bot_token_enc"),
        (Panel, "credentials_enc"),
        (Panel, "webhook_secret_enc"),
        (StorePaymentConfiguration, "secret_enc"),
        (User, "totp_secret_enc"),
        (WebhookEndpoint, "secret_enc"),
        (WebhookEndpoint, "previous_secret_enc"),
    ]
    async with session_factory()() as session:
        n = 0
        for model, field in targets:
            if not hasattr(model, field):
                continue
            for row in (await session.scalars(select(model))).all():
                value = getattr(row, field, None)
                if value:
                    setattr(row, field, mf.rotate(value.encode()).decode())  # decrypt with any known key, encrypt with primary
                    n += 1
        await session.commit()
    print(f"re-encrypted {n} values with the primary key; you may now remove MELORIN_ENCRYPTION_KEY_PREVIOUS")


async def reset_admin_password(email: str) -> None:
    async with session_factory()() as session:
        user = await session.scalar(select(User).where(User.email == email.strip().lower(), User.is_super_admin.is_(True)))
        if not user:
            raise SystemExit("super-admin not found")
        password = getpass.getpass("New admin password (hidden): ")
        confirm = getpass.getpass("Repeat new admin password: ")
        if len(password) < 24 or password != confirm:
            raise SystemExit("password must match and be at least 24 characters")
        user.password_hash = await hash_password(password)
        await session.commit()
        print(f"admin password reset for {user.email}; existing TOTP remains unchanged")


async def set_admin_telegram(email: str, telegram_id: str) -> None:
    """Menu / break-glass: (re)link the numeric Telegram ID that receives the admin alerts."""
    async with session_factory()() as session:
        user = await session.scalar(select(User).where(User.email == email.strip().lower(), User.is_super_admin.is_(True)))
        if not user:
            raise SystemExit("super-admin not found")
        try:
            tg = await admin_telegram.link(session, user, telegram_id)
        except AppError as exc:
            raise SystemExit(exc.message) from exc
        await session.commit()
        print(f"admin Telegram ID set for {user.email}: {tg}")


async def disable_admin_ip_allowlist() -> None:
    """Break-glass: turn the admin IP allowlist off if an admin locked themselves out."""
    from melorin.core import integrations

    async with session_factory()() as session:
        await integrations.save(session, integrations.ADMIN_ACCESS_KEY, {"enabled": False, "ips": []})
        await session.commit()
    print("admin IP allowlist disabled")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m melorin.cli")
    parser.add_argument(
        "command",
        choices=(
            "bootstrap",
            "outbox-replay",
            "rotate-encryption-key",
            "reset-admin-password",
            "disable-admin-ip-allowlist",
            "set-admin-telegram",
        ),
    )
    parser.add_argument("value", nargs="?")
    parser.add_argument("extra", nargs="?")
    args = parser.parse_args()
    if args.command == "bootstrap":
        asyncio.run(bootstrap())
    elif args.command == "outbox-replay":
        if not args.value:
            parser.error("outbox-replay requires an event UUID")
        asyncio.run(outbox_replay(args.value))
    elif args.command == "rotate-encryption-key":
        asyncio.run(rotate_encryption_key(args.value))
    elif args.command == "disable-admin-ip-allowlist":
        asyncio.run(disable_admin_ip_allowlist())
    elif args.command == "set-admin-telegram":
        if not args.value or not args.extra:
            parser.error("set-admin-telegram requires the admin email and the numeric Telegram ID")
        asyncio.run(set_admin_telegram(args.value, args.extra))
    else:
        if not args.value:
            parser.error("reset-admin-password requires the admin email")
        asyncio.run(reset_admin_password(args.value))


if __name__ == "__main__":
    main()
