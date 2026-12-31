"""Several reseller accounts per store: who is one, what each may do, and that removal ends it at once."""

import pytest
from sqlalchemy import select

from _http import PASSWORD, add_user, api_client
from melorin.kernel.models.identity import Identity, User
from melorin.kernel.models.stores import StoreMembership
from test_admin_analytics import _admin
from test_reseller_routes_http import AUTH, OWNER_GETS, V1, _customer, _err, _panel, _payment, _wallet, _world, public_dns  # noqa: F401


async def _login(c, email):
    r = await c.post(f"{AUTH}/password/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _team_world(c, maker, main):
    """Store A with its primary account and one additional account ``m@example.com``."""
    w = await _world(c, maker, main)
    w.manager = await add_user(maker, email="m@example.com")
    r = await c.post(_panel(w.a, "/team"), headers=w.h["a"], json={"account": " M@Example.com "})
    assert r.status_code == 201, r.text
    w.h["m"] = await _login(c, "m@example.com")
    return w


async def _role(maker, store, user):
    async with maker() as s:
        return await s.scalar(select(StoreMembership.role).where(StoreMembership.store_id == store.id, StoreMembership.user_id == user.id))


async def test_an_additional_account_runs_the_store_like_the_primary_one():
    async with api_client() as (c, maker, main):
        w = await _team_world(c, maker, main)
        for path in OWNER_GETS:
            assert (await c.get(_panel(w.a, path), headers=w.h["m"])).status_code == 200, path
        profile = (await c.get(_panel(w.a, "/profile"), headers=w.h["m"])).json()
        assert profile["is_primary"] is False
        stores = (await c.get(f"{V1}/me/stores", headers=w.h["m"])).json()
        assert {(s["id"], s["role"]) for s in stores} >= {(str(w.a.id), "manager")}
        mine = (await c.get(_panel(w.a, "/team"), headers=w.h["m"])).json()
        assert [(i["email"], i["primary"]) for i in mine["items"]] == [("a@example.com", True), ("m@example.com", False)]
        assert mine["can_manage"] is False
        other = await c.get(_panel(w.b, "/profile"), headers=w.h["m"])  # his own store only
        assert other.status_code == 403
        customer = await _customer(maker, w.a, email="cust@example.com")
        payment = await _payment(maker, w.a, customer)
        ok = await c.post(_panel(w.a, f"/payments/{payment.id}/review"), headers=w.h["m"], json={"approve": True})
        assert ok.status_code == 200 and ok.json()["status"] == "succeeded", ok.text
        assert (await _wallet(maker, customer.id, w.a.id)).balance == 4000


PRIMARY_ONLY = [
    ("post", "/team", {"account": "stranger@example.com"}),
    ("delete", "/team/00000000-0000-0000-0000-000000000001", None),
    ("post", "/api-credentials", {"name": "k", "scopes": ["orders:read"]}),
    ("post", "/webhooks", {"url": "https://hooks.example.com/x", "events": ["order.completed"]}),
    ("put", "/payment-config/manual_card", {"enabled": True, "settings": {}}),
    ("post", "/bank-sms/token", None),
    ("delete", "/event-center", None),
]


@pytest.mark.parametrize("method,path,body", PRIMARY_ONLY)
async def test_what_outlives_an_account_stays_with_the_primary_one(method, path, body):
    async with api_client() as (c, maker, main):
        w = await _team_world(c, maker, main)
        kwargs = {"headers": w.h["m"]} | ({"json": body} if body is not None else {})
        r = await getattr(c, method)(_panel(w.a, path), **kwargs)
        assert r.status_code == 403 and _err(r) == "STORE_PRIMARY_ONLY", r.text


async def test_removal_ends_the_access_with_the_same_session():
    async with api_client() as (c, maker, main):
        w = await _team_world(c, maker, main)
        assert (await c.get(_panel(w.a, "/customers"), headers=w.h["m"])).status_code == 200
        r = await c.delete(_panel(w.a, f"/team/{w.manager.id}"), headers=w.h["a"])
        assert r.status_code == 200 and [i["email"] for i in r.json()["items"]] == ["a@example.com"], r.text
        assert (await c.get(_panel(w.a, "/customers"), headers=w.h["m"])).status_code == 403
        assert await _role(maker, w.a, w.manager) == "customer"
        again = await c.delete(_panel(w.a, f"/team/{w.manager.id}"), headers=w.h["a"])
        assert again.status_code == 404
        primary = await c.delete(_panel(w.a, f"/team/{w.owner_a.id}"), headers=w.h["a"])
        assert primary.status_code == 409 and _err(primary) == "TEAM_PRIMARY"


async def test_who_can_be_added():
    async with api_client() as (c, maker, main):
        w = await _team_world(c, maker, main)
        await add_user(maker, email="root@example.com", admin=True, totp=True)
        await _customer(maker, w.a, email="blocked@example.com", status="blocked")

        async def add(account):
            return await c.post(_panel(w.a, "/team"), headers=w.h["a"], json={"account": account})

        for account, status, code in (
            ("nobody@example.com", 404, "TEAM_ACCOUNT_NOT_FOUND"),
            ("m@example.com", 409, "TEAM_ACCOUNT_EXISTS"),
            ("a@example.com", 409, "TEAM_ACCOUNT_EXISTS"),
            ("root@example.com", 409, "TEAM_ACCOUNT_ADMIN"),
            ("blocked@example.com", 409, "TEAM_ACCOUNT_BLOCKED"),
        ):
            r = await add(account)
            assert (r.status_code, _err(r)) == (status, code), account


async def test_an_account_is_found_by_telegram_id_or_username():
    async with api_client() as (c, maker, main):
        w = await _world(c, maker, main)
        by_id, by_name = await add_user(maker, email="one@example.com"), await add_user(maker, email="two@example.com")
        async with maker() as s:
            s.add(Identity(user_id=by_id.id, provider="telegram", subject="5550001", data={"username": "first_one"}))
            s.add(Identity(user_id=by_name.id, provider="telegram", subject="5550002", data={"username": "Second_One"}))
            await s.commit()
        for account in ("۵۵۵۰۰۰۱", "@second_one"):
            r = await c.post(_panel(w.a, "/team"), headers=w.h["a"], json={"account": account})
            assert r.status_code == 201, r.text
        items = r.json()["items"]
        assert [i["telegram_username"] for i in items[1:]] == ["first_one", "Second_One"]


async def test_a_suspended_store_still_opens_for_all_its_reseller_accounts():
    async with api_client() as (c, maker, main):
        w = await _team_world(c, maker, main)
        async with maker() as s:
            store = await s.get(type(w.a), w.a.id)
            store.status = "suspended"
            await s.commit()
        assert (await c.get(_panel(w.a, "/profile"), headers=w.h["m"])).status_code == 200


async def test_the_admin_manages_a_stores_reseller_accounts_without_becoming_its_customer():
    async with api_client() as (c, maker, main):
        w = await _world(c, maker, main)
        added = await add_user(maker, email="m@example.com")
        h = await _admin(c, maker)
        async with maker() as s:
            root = await s.scalar(select(User).where(User.email == "root@example.com"))
        url = f"{V1}/admin/resellers/{w.a.id}/accounts"
        r = await c.post(url, headers=h, json={"account": "m@example.com"})
        assert r.status_code == 201, r.text
        assert [(i["email"], i["primary"]) for i in r.json()["items"]] == [("a@example.com", True), ("m@example.com", False)]
        assert (await c.get(url, headers=h)).json() == r.json()
        r = await c.delete(f"{url}/{added.id}", headers=h)
        assert r.status_code == 200 and len(r.json()["items"]) == 1, r.text
        assert await _role(maker, w.a, root) is None
        assert (await c.get(url, headers=w.h["a"])).status_code in (401, 403)  # the panel session is not an admin session
        assert (await c.get(f"{V1}/admin/resellers/{main.id}/accounts", headers=h)).status_code == 404
