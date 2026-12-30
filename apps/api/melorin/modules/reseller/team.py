"""The reseller accounts of one store: the primary one (``stores.owner_user_id``, which holds the store's balance) and the
additional ones (membership role ``manager``).

An additional account runs the store like the primary one. What would outlive its removal stays with the primary account: the
team itself, API keys, webhooks, the bank SMS token, payment destinations and the Telegram event group (``core/deps``)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import audit, events, store_team
from melorin.core.errors import AppError
from melorin.kernel.models.identity import Identity, User
from melorin.kernel.models.stores import Store, StoreMembership

MAX_ACCOUNTS = 10  # the primary one included
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _telegram(*where):
    return select(Identity).where(Identity.provider == "telegram", Identity.status == "active", *where)


async def members(session: AsyncSession, store: Store) -> list[dict]:
    ids = await store_team.reseller_user_ids(session, store)
    users = {u.id: u for u in await session.scalars(select(User).where(User.id.in_(ids)))}
    telegram = {i.user_id: i for i in await session.scalars(_telegram(Identity.user_id.in_(ids)))}
    out = []
    for user_id in ids:
        user, tg = users[user_id], telegram.get(user_id)
        out.append(
            {
                "user_id": user_id,
                "name": user.display_name,
                "email": user.email,
                "telegram_id": tg.subject if tg else None,
                "telegram_username": (tg.data or {}).get("username") if tg else None,
                "primary": user_id == store.owner_user_id,
            }
        )
    return out


async def _find_account(session: AsyncSession, account: str) -> User:
    """An existing account named by e-mail, numeric Telegram id or Telegram @username."""
    text = account.strip().translate(_DIGITS)
    if "@" in text[1:]:
        found = list(await session.scalars(select(User).where(func.lower(User.email) == text.lower())))
    else:
        if text.isascii() and text.isdigit():
            query = _telegram(Identity.subject == text)
        else:
            query = _telegram(func.lower(Identity.data["username"].as_string()) == text.lstrip("@").lower())
        ids = {i.user_id for i in await session.scalars(query)}
        found = list(await session.scalars(select(User).where(User.id.in_(ids))))
    found = [u for u in found if u.is_active and not u.is_guest and u.archived_at is None]
    if not found:
        raise AppError(
            "TEAM_ACCOUNT_NOT_FOUND",
            "حسابی با این مشخصات پیدا نشد. او باید یک بار ربات فروشگاه را شروع کرده باشد یا در سایت ثبت‌نام کرده باشد.",
            404,
        )
    if len(found) > 1:  # a Telegram username can move from one person to another
        raise AppError("TEAM_ACCOUNT_AMBIGUOUS", "چند حساب با این نام کاربری هست؛ شناسهٔ عددی تلگرام یا ایمیل را وارد کنید.", 409)
    return found[0]


async def _locked_reseller_store(session: AsyncSession, store_id: uuid.UUID) -> Store:
    store = await session.scalar(select(Store).where(Store.id == store_id).with_for_update())
    if store is None or store.kind != "reseller":
        raise AppError("NOT_FOUND", "فروشگاه نماینده یافت نشد.", 404)
    return store


async def _tell(session: AsyncSession, store: Store, user_ids: list[uuid.UUID], title: str, body: str, event: str) -> None:
    for user_id in user_ids:
        await events.emit_user_notice(session, user_id, store.id, "reseller_team", title, body, dedup_key=f"team:{event}:{user_id}")


async def add(session: AsyncSession, store_id: uuid.UUID, account: str, *, actor_id: uuid.UUID, actor_type: str) -> list[dict]:
    store = await _locked_reseller_store(session, store_id)
    user = await _find_account(session, account)
    if user.is_super_admin:  # the platform admin reads a reseller's money, he never runs it
        raise AppError("TEAM_ACCOUNT_ADMIN", "حساب مدیر پلتفرم نمی‌تواند حساب نماینده باشد.", 409)
    team = await store_team.reseller_user_ids(session, store)
    if user.id in team:
        raise AppError("TEAM_ACCOUNT_EXISTS", "این حساب همین حالا نمایندهٔ این فروشگاه است.", 409)
    if len(team) >= MAX_ACCOUNTS:
        raise AppError("TEAM_FULL", f"هر فروشگاه حداکثر {MAX_ACCOUNTS} حساب نماینده دارد.", 409)
    membership = await session.scalar(
        select(StoreMembership).where(StoreMembership.store_id == store.id, StoreMembership.user_id == user.id)
    )
    if membership is None:
        membership = StoreMembership(store_id=store.id, user_id=user.id, role=store_team.MANAGER)
        session.add(membership)
    elif membership.status != "active":
        raise AppError("TEAM_ACCOUNT_BLOCKED", "این حساب در فروشگاه مسدود است؛ اول رفع مسدودی کنید.", 409)
    membership.role = store_team.MANAGER
    audit.record(
        session,
        "reseller.account_added",
        actor_id=actor_id,
        actor_type=actor_type,
        entity_type="store",
        entity_id=store.id,
        store_id=store.id,
        data={"user_id": str(user.id)},
    )
    event = f"add:{store.id}:{uuid.uuid4().hex}"
    await _tell(session, store, [user.id], "👥 نمایندهٔ فروشگاه شدید", f"حساب شما به نمایندگان فروشگاه «{store.name}» اضافه شد.", event)
    if store.owner_user_id and store.owner_user_id != actor_id:
        name = user.display_name or user.email or "یک حساب"
        await _tell(session, store, [store.owner_user_id], "👥 حساب نماینده اضافه شد", f"{name} به نمایندگان فروشگاه اضافه شد.", event)
    await session.commit()
    return await members(session, store)


async def remove(session: AsyncSession, store_id: uuid.UUID, user_id: uuid.UUID, *, actor_id: uuid.UUID, actor_type: str) -> list[dict]:
    store = await _locked_reseller_store(session, store_id)
    if user_id == store.owner_user_id:
        raise AppError("TEAM_PRIMARY", "حساب اصلی نماینده حذف نمی‌شود.", 409)
    membership = await session.scalar(
        select(StoreMembership).where(
            StoreMembership.store_id == store.id, StoreMembership.user_id == user_id, StoreMembership.role == store_team.MANAGER
        )
    )
    if membership is None:
        raise AppError("NOT_FOUND", "این حساب نمایندهٔ این فروشگاه نیست.", 404)
    membership.role = "customer"  # his powers end with the next request: every check reads the membership
    audit.record(
        session,
        "reseller.account_removed",
        actor_id=actor_id,
        actor_type=actor_type,
        entity_type="store",
        entity_id=store.id,
        store_id=store.id,
        data={"user_id": str(user_id)},
    )
    event = f"remove:{store.id}:{uuid.uuid4().hex}"
    await _tell(
        session, store, [user_id], "👥 دسترسی نمایندگی برداشته شد", f"دسترسی شما به مدیریت فروشگاه «{store.name}» برداشته شد.", event
    )
    await session.commit()
    return await members(session, store)
