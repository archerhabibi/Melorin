"""A reseller starts with a bot only. The website needs a domain AND the main administrator switching it on; off is the default."""

import types

import pytest
from sqlalchemy import select

from _chan import auth_for

from melorin.core.errors import AppError
from melorin.kernel.models.stores import AdminTask, ResellerApplication
from melorin.kernel.models.system import OutboxEvent
from melorin.modules.admin import resellers as r
from melorin.modules.identity import router
from melorin.modules.identity.schemas import WebHandoffIn
from melorin.modules.referral.router import _links
from test_reseller_bot_admin import ADMIN, make_store, session  # noqa: F401  (the fixture)

OWNER = types.SimpleNamespace(id=ADMIN.id, admin_roles=["owner"])
MANAGER = types.SimpleNamespace(id=ADMIN.id, admin_roles=["manager"])


async def _application(s, st):
    a = ResellerApplication(
        user_id=st.owner_user_id, target_store_id=st.id, store_id=st.id, store_name=st.name, message="x" * 25, status="approved"
    )
    s.add(a)
    await s.commit()
    return a


async def _notices(s):
    events = (await s.scalars(select(OutboxEvent))).all()
    return [e for e in events if e.topic == "notification.send" and e.payload.get("title", "").startswith("🌐")]


async def test_a_domain_alone_leaves_the_website_off_until_the_main_administrator_switches_it_on(session):  # noqa: F811
    st = await make_store(session, domain=None, site_enabled=False, parent_store_id=None)
    main = await make_store(session, "parent", domain=None, token=None)
    st.parent_store_id = main.id
    a = await _application(session, st)
    out = await r.edit_reseller(st.id, r.ResellerEdit(domain="https://Vip.Example.com/"), ADMIN, session)
    assert out["domain"] == "vip.example.com" and out["site_enabled"] is False and await _notices(session) == []
    out = await r.edit_reseller(st.id, r.ResellerEdit(site_enabled=True), OWNER, session)
    assert out["site_enabled"] is True
    assert (await session.get(ResellerApplication, a.id)).domain == "vip.example.com"
    tasks = (await session.scalars(select(AdminTask))).all()
    assert {t.kind for t in tasks} == {"dns_tls", "google_origin", "telegram_login"}
    assert all("vip.example.com" in t.title for t in tasks)
    (notice,) = await _notices(session)
    assert "https://vip.example.com" in notice.payload["body"] and str(notice.payload["store_id"]) == str(main.id)

    # changing the domain keeps the switch and re-opens the checklist for the new name, without duplicating rows
    out = await r.edit_reseller(st.id, r.ResellerEdit(domain="new.example.com"), ADMIN, session)
    assert out["domain"] == "new.example.com" and out["site_enabled"] is True
    tasks = (await session.scalars(select(AdminTask))).all()
    assert len(tasks) == 3 and all("new.example.com" in t.title and t.status == "open" for t in tasks)

    # removing it turns the website off and clears the open tasks
    out = await r.edit_reseller(st.id, r.ResellerEdit(domain=""), ADMIN, session)
    assert out["domain"] is None and out["site_enabled"] is False
    assert (await session.scalars(select(AdminTask))).all() == []

    # a later domain starts from "off" again
    out = await r.edit_reseller(st.id, r.ResellerEdit(domain="again.example.com"), ADMIN, session)
    assert out["domain"] == "again.example.com" and out["site_enabled"] is False


async def test_an_admin_may_enter_a_domain_and_keep_the_website_off(session):  # noqa: F811
    st = await make_store(session, domain=None, site_enabled=False)
    out = await r.edit_reseller(st.id, r.ResellerEdit(domain="later.example.com", site_enabled=False), ADMIN, session)
    assert out["domain"] == "later.example.com" and out["site_enabled"] is False and await _notices(session) == []


async def test_the_website_cannot_be_switched_on_without_a_domain(session):  # noqa: F811
    st = await make_store(session, domain=None, site_enabled=False)
    for edit in (r.ResellerEdit(site_enabled=True), r.ResellerEdit(domain="", site_enabled=True)):
        with pytest.raises(AppError) as e:
            await r.edit_reseller(st.id, edit, OWNER, session)
        assert e.value.code == "DOMAIN_REQUIRED"


@pytest.mark.parametrize("site", [False, True])
async def test_only_the_main_administrator_changes_the_website_switch(session, site):  # noqa: F811
    st = await make_store(session, domain="shop.example.com", site_enabled=site)
    with pytest.raises(AppError) as e:
        await r.edit_reseller(st.id, r.ResellerEdit(site_enabled=not site), MANAGER, session)
    assert e.value.code == "RESELLER_SITE_OWNER_ONLY" and st.site_enabled is site
    # the rest of the reseller's settings stay editable, also when the form repeats the current switch
    out = await r.edit_reseller(st.id, r.ResellerEdit(name="New name", site_enabled=site), MANAGER, session)
    assert out["name"] == "New name" and out["site_enabled"] is site


@pytest.mark.parametrize(("domain", "site"), [(None, True), ("shop.example.com", False)])
async def test_a_store_without_a_website_gives_no_web_links(session, domain, site):  # noqa: F811
    from melorin.kernel.models.identity import User

    st = await make_store(session, domain=domain, site_enabled=site)
    st.kind = "reseller"
    owner = await session.get(User, st.owner_user_id)
    assert _links(st, "abc")["web"] is None
    with pytest.raises(AppError) as e:  # never a link to the MAIN store's website in its place
        await router.create_web_handoff(WebHandoffIn(store_id=st.id), auth_for(owner, st, "bot"), session)
    assert e.value.code == "SITE_NOT_AVAILABLE"
