"""«🏪 مدیریت فروشگاه»: the platform switch for managing a reseller store from its own bot. Off until the main administrator turns it on,
enforced in Core for every owner-plane request of a store-bot session; the web panel is not affected."""

import types
import uuid

import pytest

from _chan import BOT, SITE, admin_auth, auth_for, fake_request
from _db import make_store, make_user, open_session
from melorin.core import deps, settings_store
from melorin.core.errors import AppError
from melorin.modules.admin import settings as admin_settings
from melorin.modules.admin.schemas import SettingUpdate

KEY = "reseller.bot_management_enabled"
ADMIN = types.SimpleNamespace(id=uuid.uuid4())


async def _world(s):
    main = await make_store(s, kind="main")
    owner = await make_user(s)
    shop = await make_store(s, kind="reseller", owner=owner)
    await s.commit()
    return main, owner, shop


async def _owner_plane(s, auth, store):
    return await deps.owner_store_context(s, auth, store.id, request=fake_request())


async def _refused(s, auth, store):
    with pytest.raises(AppError) as e:
        await _owner_plane(s, auth, store)
    return e.value.code


async def test_off_by_default_only_the_store_bot_is_refused():
    async with open_session() as s:
        main, owner, shop = await _world(s)
        assert await settings_store.get(s, KEY) is False
        assert await _refused(s, auth_for(owner, shop, BOT), shop) == "RESELLER_BOT_MANAGEMENT_OFF"
        # the web panel: the store's own website, and the main store as the owner's account hub
        for auth in (auth_for(owner, shop, SITE), auth_for(owner, main, SITE)):
            assert (await _owner_plane(s, auth, shop)).is_owner


async def test_the_main_administrator_turns_it_on_and_off_again():
    async with open_session() as s:
        _main, owner, shop = await _world(s)
        for value in (True, False):
            await admin_settings.update_setting(KEY, SettingUpdate(value=value), ADMIN, s)
            if value:
                assert (await _owner_plane(s, auth_for(owner, shop, BOT), shop)).is_owner
            else:
                assert await _refused(s, auth_for(owner, shop, BOT), shop) == "RESELLER_BOT_MANAGEMENT_OFF"


@pytest.mark.parametrize("value", ["true", 1, None, {"on": True}])
async def test_only_a_boolean_is_accepted(value):
    async with open_session() as s:
        with pytest.raises(AppError) as e:
            await admin_settings.update_setting(KEY, SettingUpdate(value=value), ADMIN, s)
        assert e.value.code == "BAD_BOT_MANAGEMENT_SETTING"


async def test_a_stranger_in_the_bot_learns_nothing_new_and_admin_sessions_are_not_affected():
    async with open_session() as s:
        _main, _owner, shop = await _world(s)
        stranger = await make_user(s)
        admin = await make_user(s, super_admin=True)
        await s.commit()
        # a customer of the bot gets past this check exactly as before (the owner requirement then refuses him)
        ctx = await _owner_plane(s, auth_for(stranger, shop, BOT), shop)
        with pytest.raises(AppError) as e:
            await deps.owned_store_context(ctx)
        assert e.value.code != "RESELLER_BOT_MANAGEMENT_OFF"
        assert (await _owner_plane(s, admin_auth(admin), shop)).is_admin


def test_only_the_owner_admin_role_may_change_it():
    from melorin.domain import admin_access

    area, write = admin_access.area_for(f"/api/v1/admin/settings/{KEY}", "PUT")
    assert [r for r in admin_access.GRANTS if admin_access.allows([r], area, write=write)] == [admin_access.OWNER]
