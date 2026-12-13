"""Ending logins. A login is a refresh-token family; the access token carries the family id (``fam``) and ``core.deps.auth_session``
refuses it as soon as the family has no live refresh token, so revoking the family ends BOTH tokens at once (audit R-03).

A leaf module on purpose (models and db only): ``service`` (logout), ``admin_team`` (sign out everywhere) and ``account_linking``
(unlink, merge) all end logins, and ``service`` already imports ``account_linking``."""

import uuid

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core.db import utcnow
from melorin.kernel.models.identity import RefreshToken


async def revoke_all(session: AsyncSession, user_id: uuid.UUID, *, keep_family: uuid.UUID | None = None) -> None:
    """End every login of the user, except ``keep_family``: the login the person is using right now when it is the one that just
    proved who it is (a password change, an unlink). The caller commits."""
    stmt = update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
    if keep_family is not None:
        stmt = stmt.where(RefreshToken.family_id != keep_family)
    await session.execute(stmt.values(revoked_at=utcnow()))
