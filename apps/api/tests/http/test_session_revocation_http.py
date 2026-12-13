"""Audit R-03: an access token dies with the login it belongs to.

An access token used to live out its 15 minutes after logout, after a refresh-token theft was detected, after the owner signed an
admin out everywhere and after a password change: the one thing meant to cut a stolen session off did not cut off its access
token. Now the token names its login (the refresh-token family, claim ``fam``) and ``core.deps.auth_session`` refuses it the moment
that login is revoked. A login is only ever ended on purpose, so these tests pin both sides: the revoked login stops at once, and
the logins nobody touched (another device, the session that is changing the password) keep working."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from _http import PASSWORD, add_user, api_client, totp_now
from melorin.domain.account_linking import Evidence
from melorin.core.security import create_access_token, decode_access_token
from melorin.kernel.models.identity import Identity, RefreshToken
from melorin.modules.identity.account_linking import linking

pytestmark = pytest.mark.asyncio

API = "/api/v1/auth"
ME = "/api/v1/me"
NEW_PASSWORD = "Another-Passw0rd!"


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _login(c, email: str = "user@example.com") -> dict:
    r = await c.post(f"{API}/password/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    c.cookies.clear()  # the refresh token is passed explicitly, so two logins of one client stay two logins
    return r.json()


async def _alive(c, pair: dict) -> bool:
    r = await c.get(f"{ME}/stores", headers=_h(pair["access_token"]))
    assert r.status_code in (200, 401), r.text
    return r.status_code == 200


async def test_a_session_token_names_its_login_and_rotation_keeps_the_name():
    async with api_client() as (c, maker, _):
        await add_user(maker)
        pair = await _login(c)
        fam = decode_access_token(pair["access_token"])["fam"]
        async with maker() as s:
            assert {str(t.family_id) for t in (await s.scalars(select(RefreshToken))).all()} == {fam}
        nxt = await c.post(f"{API}/refresh", json={"refresh_token": pair["refresh_token"]})
        assert nxt.status_code == 200, nxt.text
        assert decode_access_token(nxt.json()["access_token"])["fam"] == fam  # the same login, a new token pair
        assert await _alive(c, nxt.json())


async def test_logging_out_ends_the_access_token_at_once():
    async with api_client() as (c, maker, _):
        await add_user(maker)
        pair = await _login(c)
        assert await _alive(c, pair)
        out = await c.post(f"{API}/logout", json={"refresh_token": pair["refresh_token"]})
        assert out.status_code == 200
        assert not await _alive(c, pair)  # before: this token kept working for the rest of its 15 minutes


async def test_logging_out_one_device_leaves_the_others_signed_in():
    async with api_client() as (c, maker, _):
        await add_user(maker)
        phone, laptop = await _login(c), await _login(c)
        assert decode_access_token(phone["access_token"])["fam"] != decode_access_token(laptop["access_token"])["fam"]
        await c.post(f"{API}/logout", json={"refresh_token": phone["refresh_token"]})
        assert not await _alive(c, phone)
        assert await _alive(c, laptop)
        assert (await c.post(f"{API}/refresh", json={"refresh_token": laptop["refresh_token"]})).status_code == 200


async def test_a_detected_refresh_token_theft_ends_the_access_tokens_of_that_login_too():
    async with api_client() as (c, maker, _):
        await add_user(maker)
        first = await _login(c)
        second = (await c.post(f"{API}/refresh", json={"refresh_token": first["refresh_token"]})).json()
        assert await _alive(c, second)
        theft = await c.post(f"{API}/refresh", json={"refresh_token": first["refresh_token"]})  # the old token shows up again
        assert theft.status_code == 401
        assert not await _alive(c, second)  # the family is burned, access token included


async def test_a_token_naming_a_login_that_does_not_exist_is_refused():
    async with api_client() as (c, maker, main):
        user = await add_user(maker)
        ghost, _ = create_access_token(user.id, False, store_id=main.id, channel="site", family=uuid.uuid4())
        assert (await c.get(f"{ME}/stores", headers=_h(ghost))).status_code == 401


async def test_changing_the_password_signs_every_other_login_out_but_not_the_one_changing_it():
    async with api_client() as (c, maker, _):
        await add_user(maker)
        here, elsewhere = await _login(c), await _login(c)
        r = await c.post(f"{ME}/password", json={"password": NEW_PASSWORD, "current_password": PASSWORD}, headers=_h(here["access_token"]))
        assert r.status_code == 200, r.text
        assert await _alive(c, here)  # this device carries on ...
        assert (await c.post(f"{API}/refresh", json={"refresh_token": here["refresh_token"]})).status_code == 200
        assert not await _alive(c, elsewhere)  # ... the stolen/forgotten one does not, neither by access token
        assert (await c.post(f"{API}/refresh", json={"refresh_token": elsewhere["refresh_token"]})).status_code == 401  # nor by refresh
        relog = await c.post(f"{API}/password/login", json={"email": "user@example.com", "password": NEW_PASSWORD})
        assert relog.status_code == 200


async def test_the_admin_password_change_signs_the_other_panel_logins_out():
    async with api_client() as (c, maker, _):
        await add_user(maker, email="root@example.com", admin=True, totp=True)
        panel_a = await c.post(f"{API}/password/login", json={"email": "root@example.com", "password": PASSWORD, "totp_code": totp_now()})
        panel_b = await c.post(f"{API}/password/login", json={"email": "root@example.com", "password": PASSWORD, "totp_code": totp_now(1)})
        assert panel_a.status_code == 200 and panel_b.status_code == 200, (panel_a.text, panel_b.text)
        a, b = panel_a.json(), panel_b.json()
        assert a["is_admin"] and b["is_admin"] and await _alive(c, a) and await _alive(c, b)
        r = await c.post(
            f"{API}/admin/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}, headers=_h(a["access_token"])
        )
        assert r.status_code == 200, r.text
        assert await _alive(c, a)
        assert not await _alive(c, b)


async def test_signing_an_admin_out_everywhere_ends_their_access_tokens_at_once():
    async with api_client() as (c, maker, _):
        owner = await add_user(maker, email="owner@example.com", admin=True, totp=True)
        target = await add_user(maker, email="second@example.com", admin=True, totp=True)
        panel = await c.post(f"{API}/password/login", json={"email": "second@example.com", "password": PASSWORD, "totp_code": totp_now()})
        assert panel.status_code == 200, panel.text
        pair = panel.json()
        assert await _alive(c, pair)
        owner_token, _ = create_access_token(owner.id, True)
        r = await c.post(f"/api/v1/admin/admins/{target.id}/revoke-sessions", headers=_h(owner_token))
        assert r.status_code == 200, r.text
        assert not await _alive(c, pair)  # before: "an access token lives at most a few minutes"
        assert (await c.post(f"{API}/refresh", json={"refresh_token": pair["refresh_token"]})).status_code == 401


async def test_unlinking_a_login_method_ends_the_other_logins_but_not_the_one_that_proved_it_was_the_owner():
    async with api_client() as (c, maker, _):
        user = await add_user(maker)
        async with maker() as s:  # two Google logins, so that one of them may be unlinked
            u = await s.merge(user)
            await linking.attach_identity(s, u, "google", "g-one", evidence=Evidence.OAUTH_GOOGLE)
            await linking.attach_identity(s, u, "google", "g-two", evidence=Evidence.OAUTH_GOOGLE)
            await s.commit()
            target = (await s.scalars(select(Identity).where(Identity.person_id == u.person_id, Identity.subject == "g-one"))).one()
        here, elsewhere = await _login(c), await _login(c)
        r = await c.post(
            "/api/v1/identity/unlink",
            json={"identity_id": str(target.id), "current_password": PASSWORD},
            headers=_h(here["access_token"]),
        )
        assert r.status_code == 200 and r.json()["status"] == "revoked", r.text
        assert await _alive(c, here)  # the owner who just proved themselves is not thrown out ...
        assert not await _alive(c, elsewhere)  # ... a session that may have come in through the removed method is
