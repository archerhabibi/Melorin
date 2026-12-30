"""/me: profile, visible stores, account linking (Telegram/Google/e-mail), password and TOTP management."""

import uuid

from fastapi import APIRouter, Request, Response
from sqlalchemy import select
from melorin.core import audit, brand, channel, integrations, store_team
from melorin.domain import password_policy
from melorin.core.crypto import decrypt, encrypt
from melorin.core.config import get_settings
from melorin.core.deps import AdminUser, CredentialUser, CurrentAuth, Session, main_store, require_admin
from melorin.core.errors import AppError
from melorin.core.ratelimit import hit
from melorin.core.security import hash_password, normalize_digits, totp_counter, totp_new_secret, verify_password
from melorin.modules.identity import google as google_signin, logins, service
from melorin.modules.identity.account_linking import reauth
from melorin.kernel.models.identity import User
from melorin.modules.identity.schemas import (
    AdminPasswordChange,
    EmailCodeVerify,
    GoogleLink,
    IdentityOut,
    LinkCodeOut,
    MeOut,
    MeUpdate,
    SetPassword,
    TotpEnable,
    TotpSetupIn,
    TotpSetupOut,
    WebHandoffIn,
    WebHandoffOut,
)
from melorin.kernel.models.stores import Store, StoreMembership
from melorin.modules.identity.routes._common import GOOGLE_NONCE_COOKIE, GOOGLE_NONCE_PATH
from melorin.modules.identity.routes.sign_in import auth


me = APIRouter(prefix="/me", tags=["me"])


# ---------------- /me ----------------
def _me_out(u: User, *, admin_session: bool) -> MeOut:
    return MeOut(
        id=u.id,
        display_name=u.display_name,
        email=u.email,
        is_admin=admin_session,
        admin_account=bool(u.is_super_admin),
        is_guest=u.is_guest,
        totp_enabled=u.totp_enabled,
        referral_code=u.referral_code,
        identities=[
            IdentityOut(
                id=i.id,
                provider=i.provider,
                subject=i.subject if i.provider != "telegram" else i.subject,
                verified=i.verified_at is not None,
            )
            for i in u.identities
        ],
    )


@me.get("", response_model=MeOut)
async def get_me(auth: CurrentAuth, session: Session):
    user = auth.user
    await session.refresh(user, ["identities"])
    return _me_out(user, admin_session=auth.is_admin_session)


@me.patch("", response_model=MeOut)
async def update_me(body: MeUpdate, auth: CurrentAuth, session: Session):
    user = auth.user
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(user, k, v)
    await session.commit()
    await session.refresh(user, ["identities"])
    return _me_out(user, admin_session=auth.is_admin_session)


@me.get("/stores")
async def my_stores(auth: CurrentAuth, session: Session):
    """The stores this SESSION may see. A store's own site/bot sees only that store; the main store (account hub) also lists
    the reseller stores the user runs (the panel needs them); the admin panel sees every membership."""
    user, claims = auth.user, auth.claims
    q = select(Store, StoreMembership).join(StoreMembership, StoreMembership.store_id == Store.id).where(StoreMembership.user_id == user.id)
    if not claims.is_admin:
        main = await main_store(session)
        if claims.store_id == main.id:
            q = q.where((Store.id == main.id) | store_team.reseller_store_ids(user.id))
        else:
            q = q.where(Store.id == claims.store_id)
    rows = (await session.execute(q)).all()
    return [{"id": s.id, "name": s.name, "kind": s.kind, "slug": s.slug, "currency": s.currency, "role": m.role} for s, m in rows]


@me.post("/link-codes/telegram", response_model=LinkCodeOut)
async def create_telegram_link_code(user: CredentialUser, session: Session):
    code = await service.create_link_code(session, user)
    store = await main_store(session)
    link = f"https://t.me/{store.bot_username}?start=link_{code}" if store.bot_username else None
    return LinkCodeOut(code=code, expires_in=600, telegram_deeplink=link)


async def _site_base(session, store_id) -> str:
    """Public https base of THIS store's website: its own domain (reseller) or the main store's configured web URL."""
    store = await session.get(Store, store_id)
    domain = ((store.domain if store else None) or "").strip().lower().rstrip(".")
    return f"https://{domain}" if domain else get_settings().store_web_url.rstrip("/")


def _bot_customer_claims(auth) -> tuple[channel.SessionClaims, uuid.UUID]:
    """The bot session of an ordinary customer and the store it is bound to. Admin-panel sessions and site sessions never get a hand-off."""
    claims = auth.claims
    if claims.is_admin or claims.channel != channel.BOT:
        raise AppError("ADMIN_USE_PANEL", "ورود مدیران فقط از پنل مدیریت انجام می‌شود.", 403)
    store_id = claims.store_id
    if store_id is None:
        raise channel.mismatch()
    return claims, store_id


@me.post("/web-handoff", response_model=WebHandoffOut)
async def create_web_handoff(body: WebHandoffIn, auth: CurrentAuth, session: Session):
    """Called by the Telegram bots (with the user's own bot session): returns the URL behind the bot's single «🌐 حساب من در سایت»
    button. It is built here, from the store's domain (or the main store web URL).

    With Google's redirect flow configured the URL is ``/api/v1/auth/google/start?h=<token>``: the browser goes straight to Google's
    "Choose an account" page and the site opens this account only after Google proves who is there (a guest otherwise). Without it,
    the URL falls back to the older hand-off (``/#/auth/handoff?t=<token>``) that signs the site in directly."""
    user = auth.user
    claims, store_id = _bot_customer_claims(auth)
    if not await hit(f"web-handoff:{user.id}", 10, 60):
        raise AppError("RATE_LIMITED", "درخواست‌ها زیاد است؛ کمی بعد دوباره امتحان کنید.", 429)
    if body.store_id is not None and body.store_id != claims.store_id:
        raise channel.mismatch()  # a bot session can only hand off to its own store's website
    store = await session.get(Store, store_id)
    if store is not None and not store.has_website:  # never send a reseller's customer to the main store's website instead
        raise AppError("SITE_NOT_AVAILABLE", "این فروشگاه وب‌سایت ندارد؛ همهٔ کارها از همین ربات انجام می‌شود.", 409)
    base = await _site_base(session, store_id)
    google_flow = integrations.google_redirect_ready(await integrations.get_google(session))
    token = await service.create_web_handoff(session, user, store_id)
    await session.refresh(user, ["identities"])
    url = f"{base}/api/v1/auth/google/start?h={token}" if google_flow else f"{base}/#/auth/handoff?t={token}"
    return WebHandoffOut(url=url, google_linked=any(i.provider == "google" for i in user.identities), google_flow=google_flow)


@me.post("/identities/google")
async def attach_google(body: GoogleLink, user: CredentialUser, session: Session, request: Request, response: Response):
    """Link a Google account to the signed-in user (same nonce-cookie binding as Google sign-in)."""
    cookies = getattr(request, "cookies", None) or {}
    outcome = await google_signin.link_google(session, user, body.id_token, cookies.get(GOOGLE_NONCE_COOKIE))
    response.delete_cookie(GOOGLE_NONCE_COOKIE, path=GOOGLE_NONCE_PATH)
    return {"ok": True, "outcome": outcome}  # same answer as POST /identity/link/google: the site says what actually happened


@me.post("/identities/email")
async def attach_email(body: EmailCodeVerify, user: CredentialUser, session: Session):
    await service.attach_email(session, user, body.email, body.code)
    return {"ok": True}


@auth.post("/admin/password")
async def change_admin_password(body: AdminPasswordChange, admin: AdminUser, auth: CurrentAuth, session: Session):
    verified_hash = admin.password_hash
    if not await verify_password(body.current_password, verified_hash):
        audit.security_event(session, "admin.password_change_failed", admin.id)
        await session.commit()
        raise AppError("INVALID_CURRENT_PASSWORD", "رمز فعلی نادرست است.", 401)
    if body.current_password == body.new_password:
        raise AppError("PASSWORD_UNCHANGED", "رمز جدید باید با رمز فعلی متفاوت باشد.", 400)
    broken = password_policy.violation(body.new_password, admin.email or "")  # same rules as invite acceptance
    if broken:
        raise AppError(broken, password_policy.MESSAGES_FA[broken], 422)
    new_hash = await hash_password(body.new_password)  # do expensive work before taking the user row lock
    current = await session.get(User, admin.id, with_for_update=True, populate_existing=True)
    if not current or not current.is_active or not current.is_super_admin or not current.totp_enabled:
        raise AppError("UNAUTHORIZED", "نشست نامعتبر یا منقضی است.", 401)
    await require_admin(session, current)  # recheck IP restrictions against the refreshed account
    if current.password_hash != verified_hash:
        audit.security_event(session, "admin.password_change_failed", current.id)
        await session.commit()
        raise AppError("INVALID_CURRENT_PASSWORD", "رمز فعلی نادرست است.", 401)
    broken = password_policy.violation(body.new_password, current.email or "")
    if broken:
        raise AppError(broken, password_policy.MESSAGES_FA[broken], 422)
    current.password_hash = new_hash
    # R-03: a new password signs every OTHER login out (a stolen session must not survive the very change meant to cut it off);
    # the login that is changing it carries on.
    await logins.revoke_all(session, current.id, keep_family=auth.claims.family_id)
    audit.record(session, "admin.password_changed", actor_id=current.id, actor_type="admin", entity_type="user", entity_id=current.id)
    await session.commit()
    return {"ok": True}


@me.post("/password")
async def set_password(body: SetPassword, user: CredentialUser, auth: CurrentAuth, session: Session):
    if user.is_super_admin:
        # An admin's password has one door: it needs the current password, rechecks the IP allowlist and locks the row.
        raise AppError("ADMIN_PASSWORD_ELSEWHERE", "رمز مدیر فقط از بخش تنظیمات پنل ادمین (تغییر رمز) عوض می‌شود.", 403)
    if not user.email:
        raise AppError("EMAIL_REQUIRED", "ابتدا یک ایمیل تأییدشده اضافه کنید.", 400)
    if not await hit(f"set-password:{user.id}", 5, 900):  # a stolen token must not be able to guess the current password / code
        raise AppError("RATE_LIMITED", "تلاش‌های ناموفق زیاد بود؛ کمی بعد دوباره امتحان کنید.", 429)
    # R-13: a bearer token alone never re-keys the account. Proof that fits the account: its current password, or (for an
    # account that has none yet, e.g. Google / Telegram sign-up) the code mailed to its verified e-mail.
    await reauth.require(session, user, password=body.current_password, code=body.reauth_code)
    if body.current_password and body.current_password == body.password:
        raise AppError("PASSWORD_UNCHANGED", "رمز جدید باید با رمز فعلی متفاوت باشد.", 400)
    user.password_hash = await hash_password(body.password)
    await logins.revoke_all(session, user.id, keep_family=auth.claims.family_id)  # R-03: every other login ends
    audit.record(session, "user.password_set", actor_id=user.id, entity_type="user", entity_id=user.id)
    await session.commit()
    return {"ok": True}


@me.post("/2fa/setup", response_model=TotpSetupOut)
async def totp_setup(user: CredentialUser, auth: CurrentAuth, session: Session, body: TotpSetupIn | None = None):
    claims = auth.claims
    if user.totp_enabled:
        # R-13: a token alone must not swap an armed second factor (that would turn a stolen 15-minute token into a lasting
        # takeover). The current code proves the holder has the authenticator; a code already used for a sign-in does not count.
        if not await hit(f"2fa-setup:{user.id}", 5, 900):  # a stolen token must not be able to guess the code
            raise AppError("RATE_LIMITED", "تلاش‌های ناموفق زیاد بود؛ کمی بعد دوباره امتحان کنید.", 429)
        code = normalize_digits(body.code if body else None)
        counter = totp_counter(decrypt(user.totp_secret_enc) or "", code) if code and user.totp_secret_enc else None
        if counter is None or (user.totp_last_counter is not None and counter <= user.totp_last_counter):
            audit.security_event(session, "totp_failed", user.id, {"via": "2fa_setup"})
            await session.commit()
            raise AppError(
                "REAUTH_REQUIRED", "برای تعویض ورود دومرحله‌ای، کد فعلی برنامه‌ی احراز هویت را وارد کنید.", 401, {"method": "totp"}
            )
        user.totp_last_counter = counter
    secret = totp_new_secret()
    user.totp_secret_enc = encrypt(secret)
    user.totp_enabled = False
    await session.commit()
    # A customer's authenticator app shows the name of the store they signed in to; the admin panel (and a session with no store)
    # shows the product name.
    issuer = brand.PRODUCT_NAME if claims.is_admin or claims.store_id is None else await brand.store_brand(session, claims.store_id)
    return TotpSetupOut(secret=secret, otpauth_url=brand.otpauth_url(issuer, str(user.email or user.id), secret))


@me.post("/2fa/enable")
async def totp_enable(body: TotpEnable, user: CredentialUser, session: Session):
    counter = totp_counter(decrypt(user.totp_secret_enc) or "", body.code) if user.totp_secret_enc else None
    if counter is None:
        raise AppError("TOTP_INVALID", "کد نادرست است.", 400)
    user.totp_enabled = True
    user.totp_last_counter = counter
    audit.record(session, "user.2fa_enabled", actor_id=user.id, entity_type="user", entity_id=user.id)
    await session.commit()
    return {"ok": True}
