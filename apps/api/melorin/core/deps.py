"""Authentication, authorization and StoreContext resolution. Enforced in Core, never trusted from UI."""

import ipaddress
import uuid
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, Header, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import audit, channel, integrations, settings_store, store_team
from melorin.core.channel import BotService, SessionClaims
from melorin.core.context import client_ip
from melorin.core.db import get_session
from melorin.core.config import get_settings
from melorin.core.errors import AppError, Forbidden
from melorin.core.security import decode_access_token
from melorin.domain import admin_access
from melorin.kernel.models.identity import RefreshToken, User
from melorin.kernel.models.stores import Store, StoreMembership

bearer = HTTPBearer(auto_error=False)
Session = Annotated[AsyncSession, Depends(get_session)]


@dataclass(frozen=True)
class AuthSession:
    """A verified access token: the user (from the database) plus the channel binding the token carries."""

    user: User
    claims: SessionClaims

    @property
    def is_admin_session(self) -> bool:
        """Admin rights need BOTH the user flag and an admin-channel session (password+TOTP login of the admin panel)."""
        return self.claims.is_admin and self.user.is_super_admin

    def admin_may_act_in_stores(self, *, write: bool) -> bool:
        """An admin-panel session may use the store endpoints (reseller panel, loyalty, referral programs) only with the grants
        the matching admin screens need (``domain.admin_access.store_context_allowed``)."""
        return self.is_admin_session and admin_access.store_context_allowed(self.user.admin_roles, write=write)


async def _login_is_alive(session: AsyncSession, family_id: uuid.UUID) -> bool:
    """A login is a refresh-token family; rotation revokes the old row and inserts the new one in one transaction, so a live
    login always has exactly one unrevoked row. Logout, reuse detection, sign-out-everywhere and a password change revoke them
    all: the access token dies with the family instead of living out its 15 minutes (audit R-03)."""
    return (
        await session.scalar(select(RefreshToken.id).where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None)).limit(1))
    ) is not None


async def auth_session(session: Session, creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> AuthSession | None:
    if not creds:
        return None
    try:
        payload = decode_access_token(creds.credentials)
    except jwt.PyJWTError:
        raise AppError("UNAUTHORIZED", "نشست نامعتبر یا منقضی است.", 401) from None
    claims = SessionClaims.from_payload(payload)  # a token without a channel binding is refused (SESSION_UNBOUND)
    user = await session.get(User, claims.user_id)
    if not user or not user.is_active:
        raise AppError("UNAUTHORIZED", "حساب کاربری غیرفعال است.", 401)
    if claims.is_admin and not user.is_super_admin:  # demoted since the token was issued
        raise AppError("UNAUTHORIZED", "نشست نامعتبر یا منقضی است.", 401)
    if claims.is_admin and not user.totp_enabled:  # the second factor was reset/removed: force a fresh login (audit V-07)
        raise AppError("UNAUTHORIZED", "نشست نامعتبر یا منقضی است.", 401)
    if claims.family_id is not None and not await _login_is_alive(session, claims.family_id):
        raise AppError("UNAUTHORIZED", "نشست پایان یافته است؛ دوباره وارد شوید.", 401)  # logged out / signed out everywhere (R-03)
    return AuthSession(user=user, claims=claims)


async def current_auth(auth: AuthSession | None = Depends(auth_session)) -> AuthSession:
    if auth is None:
        raise AppError("UNAUTHORIZED", "ابتدا وارد شوید.", 401)
    return auth


async def optional_user(auth: AuthSession | None = Depends(auth_session)) -> User | None:
    return auth.user if auth else None


async def current_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise AppError("UNAUTHORIZED", "ابتدا وارد شوید.", 401)
    return user


async def require_admin(session: Session, user: User = Depends(current_user)) -> User:
    if not user.is_super_admin:
        raise Forbidden()
    if not user.totp_enabled:
        raise AppError("ADMIN_2FA_REQUIRED", "فعال‌سازی احراز هویت دومرحله‌ای برای ادمین الزامی است.", 403)
    if user.allowed_ips and not ip_allowed(client_ip.get(), user.allowed_ips):  # R-07: same CIDR-aware rule as the global list
        raise AppError("IP_NOT_ALLOWED", "دسترسی از این IP مجاز نیست.", 403)
    # Optional global allowlist, configured in the admin panel (Settings -> Integrations). OFF by default.
    access = await integrations.get_admin_access(session)
    if access.get("enabled") and access.get("ips") and not ip_allowed(client_ip.get(), access["ips"]):
        raise AppError("ADMIN_IP_NOT_ALLOWED", "دسترسی ادمین از این IP مجاز نیست.", 403)
    return user


def ip_allowed(ip: str | None, networks: list[str]) -> bool:
    """Fail closed: an unresolvable peer ("?", unix socket, ...) is never allowed."""
    try:
        addr = ipaddress.ip_address(ip or "")
    except ValueError:
        return False
    for n in networks:
        try:
            if addr in ipaddress.ip_network(n, strict=False):
                return True
        except ValueError:
            continue  # a malformed stored entry allows nobody and must not turn the request into a 500
    return False


async def admin_area_guard(
    request: Request, session: Session, auth: AuthSession = Depends(current_auth), user: User = Depends(current_user)
) -> None:
    """Role check of an admin request: the path decides the permission area, the method the level (``domain/admin_access.py``).

    A non-admin, or an admin's customer-channel session, is left to ``require_admin`` / ``require_admin_session`` (their own
    refusal) and leaves no role-denied event. A denied admin is logged as a security
    event, so a team member probing beyond their role is visible in the audit screen.
    """
    if not auth.is_admin_session:
        # Fail closed: a customer-channel session must never reach an /admin/ path through a route that forgot AdminUser (audit V-08).
        if admin_access.normalise(request.url.path).startswith("admin/"):
            raise AppError("ADMIN_ROLE_FORBIDDEN", "نقش شما اجازه‌ی این کار را ندارد.", 403)
        return
    if not user.is_super_admin:
        return
    area, write = admin_access.area_for(request.url.path, request.method)
    if admin_access.allows(user.admin_roles, area, write=write):
        return
    audit.security_event(
        session, "admin_area_denied", user.id, {"area": area, "write": write, "path": admin_access.normalise(request.url.path)}
    )
    await session.commit()
    raise AppError("ADMIN_ROLE_FORBIDDEN", "نقش شما اجازه‌ی این کار را ندارد.", 403, {"area": area})


async def require_admin_session(
    auth: AuthSession = Depends(current_auth), user: User = Depends(require_admin), _area: None = Depends(admin_area_guard)
) -> User:
    """Admin API: the user must be an admin AND the session must come from the admin panel's own login (password + TOTP).

    A session opened through a bot, a store website or an email code is a CUSTOMER session even when the account behind it
    happens to be an admin, so it can never reach ``/admin/*``.
    """
    if not auth.is_admin_session:
        raise Forbidden()
    return user


async def credential_user(request: Request, session: Session, auth: AuthSession = Depends(current_auth)) -> User:
    """The user, for endpoints that change HOW the account signs in: password, 2FA, linked identities, link codes, unlinking.

    An admin ACCOUNT may use the bot and the store website as a customer. That session is proven by a Telegram ID (or an e-mail code),
    never by password + TOTP, so it must never be able to re-key the account: only the admin panel session may. Without this a
    Telegram-only session could set a new password and a new TOTP secret and then log in to the panel (see CHANGELOG). Everybody who is
    not an admin account passes untouched.
    """
    user = auth.user
    if user.is_super_admin and not auth.is_admin_session:
        audit.security_event(
            session, "admin_credential_change_refused", user.id, {"path": request.url.path, "channel": auth.claims.channel}
        )
        await session.commit()
        raise AppError("ADMIN_USE_PANEL", "تغییر رمز، ورود دومرحله‌ای و روش‌های ورود حساب مدیر فقط از پنل مدیریت انجام می‌شود.", 403)
    return user


async def require_bot_service(x_bot_secret: str = Header(default="")) -> BotService:
    bot = channel.identify_bot(x_bot_secret)
    if bot is None:
        raise AppError("UNAUTHORIZED", "invalid bot credentials", 401)
    return bot


CurrentUser = Annotated[User, Depends(current_user)]
CurrentAuth = Annotated[AuthSession, Depends(current_auth)]
AdminUser = Annotated[User, Depends(require_admin_session)]
CredentialUser = Annotated[User, Depends(credential_user)]
BotAuth = Annotated[BotService, Depends(require_bot_service)]


@dataclass
class StoreContext:
    store: Store
    user: User
    membership: StoreMembership | None
    # True only for an admin-panel session of an admin user. A customer session of the same account is NOT an admin here.
    admin_session: bool = False

    @property
    def is_admin(self) -> bool:
        return self.admin_session and self.user.is_super_admin

    @property
    def is_primary(self) -> bool:
        """The reseller account that holds the store and its balance."""
        return self.store.owner_user_id == self.user.id

    @property
    def is_owner(self) -> bool:
        """One of the accounts that run the store: the primary one or an additional reseller account (``core/store_team``)."""
        m = self.membership
        return self.is_primary or bool(m and m.role == store_team.MANAGER and m.status == "active")


async def main_store(session: AsyncSession) -> Store:
    store = await session.scalar(select(Store).where(Store.kind == "main"))
    if not store:
        raise AppError("MAIN_STORE_MISSING", "فروشگاه اصلی پیکربندی نشده است.", 500)
    return store


async def resolve_store_context(session: AsyncSession, store_id: uuid.UUID, user: User, *, admin_session: bool = False) -> StoreContext:
    store = await session.get(Store, store_id)
    if not store:
        raise AppError("NOT_FOUND", "فروشگاه یافت نشد.", 404)
    if (
        store.status != "active"
        and not (admin_session and user.is_super_admin)
        and not await store_team.runs_store(session, store.id, user.id)
    ):
        raise AppError("STORE_SUSPENDED", "این فروشگاه موقتاً غیرفعال است.", 403)
    m = await session.scalar(select(StoreMembership).where(StoreMembership.store_id == store.id, StoreMembership.user_id == user.id))
    if m is None:
        # Joining a store is implicit on first use (customer). Identity stays central.
        m = StoreMembership(store_id=store.id, user_id=user.id, role="owner" if store.owner_user_id == user.id else "customer")
        session.add(m)
        await session.commit()
    elif m.status != "active":
        audit.security_event(session, "blocked_member_access", user.id, {"store_id": str(store.id)})
        await session.commit()
        raise AppError("MEMBERSHIP_BLOCKED", "دسترسی شما به این فروشگاه مسدود است.", 403)
    return StoreContext(store=store, user=user, membership=m, admin_session=admin_session)


def _refuse_unprivileged_admin(auth: AuthSession, request: Request) -> None:
    """An admin-panel session reaches a store's endpoints as a platform admin; a role without the matching grants must not."""
    if auth.claims.is_admin:
        write = request.method.upper() not in {"GET", "HEAD", "OPTIONS"}
        if not auth.admin_may_act_in_stores(write=write):
            raise AppError("ADMIN_ROLE_FORBIDDEN", "نقش شما اجازه‌ی این کار را ندارد.", 403)


async def store_context(session: Session, auth: CurrentAuth, store_id: uuid.UUID = Path(...), *, request: Request) -> StoreContext:
    """Customer plane. The session must have been opened for THIS store (checked before any query), then the usual
    membership / suspension rules apply."""
    channel.ensure_store(auth.claims, store_id)
    _refuse_unprivileged_admin(auth, request)
    return await resolve_store_context(session, store_id, auth.user, admin_session=auth.is_admin_session)


async def owner_store_context(session: Session, auth: CurrentAuth, store_id: uuid.UUID = Path(...), *, request: Request) -> StoreContext:
    """Owner plane (reseller panel): the store's own sessions, or the main store as account hub for the store's real owner."""
    await channel.ensure_owner_store(session, auth.claims, auth.user.id, store_id)
    _refuse_unprivileged_admin(auth, request)
    ctx = await resolve_store_context(session, store_id, auth.user, admin_session=auth.is_admin_session)
    await _ensure_bot_management(session, auth, ctx)
    return ctx


BOT_MANAGEMENT_SETTING = "reseller.bot_management_enabled"


async def _ensure_bot_management(session, auth: AuthSession, ctx: StoreContext) -> None:
    """Managing a reseller store FROM ITS OWN BOT needs the platform switch. Checked here, on the server, for every owner-plane
    request of such a session, so an old button, a typed command or a saved callback cannot get past it. The web panel (the
    store's own website or the main store as account hub) and admin sessions are not affected."""
    claims = auth.claims
    if claims.channel != channel.BOT or claims.store_id != ctx.store.id or ctx.store.kind != "reseller" or not ctx.is_owner:
        return
    if await settings_store.get(session, BOT_MANAGEMENT_SETTING) is True:
        return
    site = get_settings().store_web_url.rstrip("/")
    where = f"\n{site}/#/reseller" if site else ""
    raise AppError(
        "RESELLER_BOT_MANAGEMENT_OFF",
        f"مدیریت فروشگاه در ربات غیرفعال است. فروشگاه خود را از «پنل نماینده» در وب‌سایت فروشگاه اصلی مدیریت کنید.{where}",
        403,
    )


async def owned_store_context(ctx: Annotated[StoreContext, Depends(owner_store_context)]) -> StoreContext:
    if not (ctx.is_owner or ctx.is_admin) or ctx.store.kind != "reseller":
        raise Forbidden()
    return ctx


def store_money_owner_only() -> AppError:
    """The money of a reseller store's customers - card-to-card, gateways, their wallets - is that reseller's business alone
    (owner decision 2026-12-30). The platform admin reads the store's payment archive and nothing more."""
    return AppError("STORE_MONEY_OWNER_ONLY", "پرداخت‌ها و کیف پول مشتریان فروشگاه نماینده فقط با خود نماینده است.", 403)


async def store_money_context(ctx: Annotated[StoreContext, Depends(owned_store_context)]) -> StoreContext:
    if not ctx.is_owner:
        raise store_money_owner_only()
    return ctx


def primary_account_only() -> AppError:
    return AppError("STORE_PRIMARY_ONLY", "این کار فقط با حساب اصلی نماینده انجام می‌شود.", 403)


async def primary_store_context(ctx: Annotated[StoreContext, Depends(owned_store_context)]) -> StoreContext:
    if not (ctx.is_primary or ctx.is_admin):
        raise primary_account_only()
    return ctx


async def primary_money_context(ctx: Annotated[StoreContext, Depends(store_money_context)]) -> StoreContext:
    if not ctx.is_primary:
        raise primary_account_only()
    return ctx


def _require_support_grant(user: User, request: Request) -> None:
    """The grant the admin ticket screens ask for (read for GET, write otherwise), for an admin-panel session that reaches
    tickets through any other route."""
    write = request.method.upper() not in {"GET", "HEAD", "OPTIONS"}
    if not admin_access.allows(user.admin_roles, "support", write=write):
        raise AppError("ADMIN_ROLE_FORBIDDEN", "نقش شما اجازه‌ی این کار را ندارد.", 403)


async def ticket_auth(auth: CurrentAuth, request: Request) -> AuthSession:
    """The shared ``/tickets/{id}`` routes: a customer session passes (the route checks ownership); an admin-panel session,
    which reaches every store's tickets there, needs the ``support`` grant."""
    if auth.is_admin_session:
        _require_support_grant(auth.user, request)
    return auth


async def store_tickets_context(ctx: Annotated[StoreContext, Depends(owned_store_context)], request: Request) -> StoreContext:
    """Customers' tickets inside a reseller panel. An admin-panel session also needs the ``support`` grant; the reseller and
    catalog grants that open the panel itself do not include the conversations."""
    if ctx.admin_session:
        _require_support_grant(ctx.user, request)
    return ctx


StoreCtx = Annotated[StoreContext, Depends(store_context)]
OwnerCtx = Annotated[StoreContext, Depends(owned_store_context)]
TicketAuth = Annotated[AuthSession, Depends(ticket_auth)]
StoreTicketsCtx = Annotated[StoreContext, Depends(store_tickets_context)]
StoreMoneyCtx = Annotated[StoreContext, Depends(store_money_context)]
PrimaryCtx = Annotated[StoreContext, Depends(primary_store_context)]
PrimaryMoneyCtx = Annotated[StoreContext, Depends(primary_money_context)]


def api_access(scope: str):
    """Reseller API plane (``/reseller-api/v1/stores/{store_id}/...``): the ``api`` channel, resolved by Core from the key.

    One dependency per scope, so a route cannot forget the key check, the store binding, or its scope (the guard in
    ``test_channel_binding`` refuses a ``{store_id}`` route that has neither this nor a session dependency).
    The yielded context acts as the store's owner, exactly like the reseller panel does.
    """

    async def api_store_context(
        session: Session,
        store_id: uuid.UUID = Path(...),
        x_api_key: str = Header(default="", alias="X-API-Key"),
    ) -> StoreContext:
        access = await channel.api_channel(session, x_api_key, store_id=store_id, scope=scope, ip=client_ip.get())
        owner = await session.get(User, access.store.owner_user_id) if access.store.owner_user_id else None
        if owner is None or not owner.is_active:  # a deactivated owner's key opens nothing
            raise AppError("API_DISABLED", "Reseller API برای این فروشگاه فعال نیست.", 403)
        return StoreContext(store=access.store, user=owner, membership=None)

    return api_store_context
