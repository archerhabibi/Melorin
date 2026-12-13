"""Phase 4: /me (account hub) and /auth/admin/password end to end over HTTP.

Pins the account-management behaviour: profile read/update, which stores a SESSION may see (channel scoping), the Telegram
link code, the bot -> website handoff (single use, own store only, never for admins), e-mail attachment, password setting and
the TOTP enable flow, plus the admin password change guards."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from _db import make_store
from _http import PASSWORD, add_user, api_client, totp_now
from melorin.core import security
from melorin.core.security import _totp, create_access_token
from melorin.kernel.models.identity import User
from melorin.kernel.models.stores import StoreMembership
from melorin.modules.identity.routes import account

AUTH = "/api/v1/auth"
ME = "/api/v1/me"


def _err(r):
    body = r.json()
    return body.get("error", body).get("code") if isinstance(body, dict) else None


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _site_login(c, maker, *, email="user@example.com", **kw) -> dict:
    user = await add_user(maker, email=email, **kw)
    r = await c.post(f"{AUTH}/password/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"user": user, "headers": _bearer(r.json()["access_token"]), "pair": r.json()}


async def _member(maker, store, user, role="customer"):
    async with maker() as s:
        s.add(StoreMembership(store_id=store.id, user_id=user.id, role=role))
        await s.commit()


# --- profile ---------------------------------------------------------------------------------------------------------


async def test_me_requires_a_session():
    async with api_client() as (c, _, _):
        assert (await c.get(ME)).status_code == 401
        assert (await c.patch(ME, json={"display_name": "x"})).status_code == 401


async def test_me_returns_the_profile_and_patch_updates_only_the_fields_sent():
    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        me = (await c.get(ME, headers=a["headers"])).json()
        assert me["email"] == "user@example.com" and me["is_admin"] is False and me["totp_enabled"] is False
        assert me["identities"] == [] or all({"provider", "subject", "verified"} <= set(i) for i in me["identities"])
        r = await c.patch(ME, json={"display_name": "Nima"}, headers=a["headers"])
        assert r.status_code == 200 and r.json()["display_name"] == "Nima"
        async with maker() as s:
            row = await s.get(User, a["user"].id)
            assert (row.display_name, row.locale) == ("Nima", "fa")  # locale untouched: exclude_none semantics
        r = await c.patch(ME, json={"locale": "en"}, headers=a["headers"])
        assert r.status_code == 200
        async with maker() as s:
            row = await s.get(User, a["user"].id)
            assert (row.display_name, row.locale) == ("Nima", "en")


# --- visible stores (channel scoping) ------------------------------------------------------------------------------


async def test_my_stores_is_scoped_to_the_session_channel():
    async with api_client() as (c, maker, main):
        a = await _site_login(c, maker)
        async with maker() as s:
            owned = await make_store(s, kind="reseller", owner=a["user"], slug="owned")
            other = await make_store(s, kind="reseller", slug="other")
            await s.commit()
        await _member(maker, main, a["user"])
        await _member(maker, owned, a["user"], role="owner")
        await _member(maker, other, a["user"])

        # main-store (account hub) session: the main store plus the stores the user OWNS, never a mere membership
        hub = (await c.get(f"{ME}/stores", headers=a["headers"])).json()
        assert {s["slug"] for s in hub} == {main.slug, "owned"}
        assert {s["slug"]: s["role"] for s in hub}["owned"] == "owner"

        # a bot session opened for the other store sees only that store
        tok, _ = create_access_token(a["user"].id, False, store_id=other.id, channel="bot")
        only = (await c.get(f"{ME}/stores", headers=_bearer(tok))).json()
        assert [s["slug"] for s in only] == ["other"]


# --- telegram link code ---------------------------------------------------------------------------------------------


async def test_telegram_link_code_is_returned_with_a_deeplink_only_when_the_main_bot_is_known():
    async with api_client() as (c, maker, main):
        a = await _site_login(c, maker)
        r = await c.post(f"{ME}/link-codes/telegram", headers=a["headers"])
        assert r.status_code == 200
        body = r.json()
        assert body["expires_in"] == 600 and len(body["code"]) >= 9 and body["telegram_deeplink"] is None
        async with maker() as s:
            store = await s.get(type(main), main.id)
            store.bot_username = "melorin_bot"
            await s.commit()
        body = (await c.post(f"{ME}/link-codes/telegram", headers=a["headers"])).json()
        assert body["telegram_deeplink"] == f"https://t.me/melorin_bot?start=link_{body['code']}"


# --- bot -> website handoff -------------------------------------------------------------------------------------------


async def test_web_handoff_is_only_for_bot_sessions_of_their_own_store():
    async with api_client() as (c, maker, main):
        a = await _site_login(c, maker)
        async with maker() as s:
            other = await make_store(s, kind="reseller", slug="other")
            await s.commit()
        # a website session cannot ask for a handoff (it already is one)
        site = await c.post(f"{ME}/web-handoff", json={}, headers=a["headers"])
        assert site.status_code == 403 and _err(site) == "ADMIN_USE_PANEL"

        bot, _ = create_access_token(a["user"].id, False, store_id=main.id, channel="bot")
        # ... and a bot session can only hand off to ITS store
        wrong = await c.post(f"{ME}/web-handoff", json={"store_id": str(other.id)}, headers=_bearer(bot))
        assert wrong.status_code == 403 and _err(wrong) == "CHANNEL_MISMATCH"


async def test_web_handoff_url_uses_the_store_domain_and_the_token_is_single_use():
    async with api_client() as (c, maker, main):
        a = await _site_login(c, maker)
        async with maker() as s:
            store = await s.get(type(main), main.id)
            store.domain = "Shop.Example.com."
            await s.commit()
        bot, _ = create_access_token(a["user"].id, False, store_id=main.id, channel="bot")
        r = await c.post(f"{ME}/web-handoff", json={"store_id": str(main.id)}, headers=_bearer(bot))
        assert r.status_code == 200, r.text
        url = r.json()["url"]
        assert url.startswith("https://shop.example.com/#/auth/handoff?t=") and r.json()["google_linked"] is False
        token = url.split("t=")[1]

        ok = await c.post(f"{AUTH}/web-handoff/redeem", json={"token": token})
        assert ok.status_code == 200, ok.text
        assert (ok.json()["channel"], ok.json()["store_id"]) == ("site", str(main.id))
        again = await c.post(f"{AUTH}/web-handoff/redeem", json={"token": token})
        assert again.status_code >= 400  # redeemed once: replaying the URL gets nothing


async def test_web_handoff_has_one_destination_and_ignores_a_client_chosen_one():
    """The old ``next`` (dashboard | linking | google) is gone: the single account button always goes the same way, so nothing a client
    sends can end up in the URL the bot hands to the user."""
    async with api_client() as (c, maker, main):
        a = await _site_login(c, maker)
        bot, _ = create_access_token(a["user"].id, False, store_id=main.id, channel="bot")
        for body in ({}, {"next": "linking"}, {"next": "/admin"}, {"next": "https://evil.example"}):
            r = await c.post(f"{ME}/web-handoff", json=body, headers=_bearer(bot))
            assert r.status_code == 200, r.text
            url = r.json()["url"]
            assert "&n=" not in url and "evil" not in url and "/admin" not in url
            assert "/#/auth/handoff?t=" in url  # Google's redirect flow is not configured in this test: the direct hand-off
        token = url.split("t=")[1]
        assert (await c.post(f"{AUTH}/web-handoff/redeem", json={"token": token})).status_code == 200


# --- the account pop-up (Telegram Mini App) ---------------------------------------------------------------------------


async def test_web_handoff_falls_back_to_the_configured_store_web_url_and_is_rate_limited():
    async with api_client() as (c, maker, main):
        a = await _site_login(c, maker)
        bot, _ = create_access_token(a["user"].id, False, store_id=main.id, channel="bot")
        first = await c.post(f"{ME}/web-handoff", json={}, headers=_bearer(bot))
        assert first.status_code == 200 and first.json()["url"].startswith("http://localhost:3000/#/auth/handoff?t=")
        for _ in range(9):
            assert (await c.post(f"{ME}/web-handoff", json={}, headers=_bearer(bot))).status_code == 200
        limited = await c.post(f"{ME}/web-handoff", json={}, headers=_bearer(bot))
        assert limited.status_code == 429 and _err(limited) == "RATE_LIMITED"


async def test_web_handoff_works_for_an_admin_accounts_bot_session_but_not_for_its_admin_session():
    async with api_client() as (c, maker, main):
        root = await add_user(maker, email="root@example.com", admin=True, totp=True)
        bot, _ = create_access_token(root.id, False, store_id=main.id, channel="bot")
        r = await c.post(f"{ME}/web-handoff", json={}, headers=_bearer(bot))
        assert r.status_code == 200, r.text  # the admin is an ordinary customer in the bot, so the account button works too
        panel, _ = create_access_token(root.id, True)
        r = await c.post(f"{ME}/web-handoff", json={}, headers=_bearer(panel))
        assert r.status_code == 403 and _err(r) == "ADMIN_USE_PANEL"  # an admin-panel session is not a bot session


# --- e-mail identity --------------------------------------------------------------------------------------------------


async def test_attach_email_needs_a_valid_code_for_that_address():
    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker, email="first@example.com")
        code = (await c.post(f"{AUTH}/email/request-code", json={"email": "second@example.com"})).json()["dev_code"]
        bad = await c.post(
            f"{ME}/identities/email",
            json={"email": "second@example.com", "code": "0" * 6 if code != "0" * 6 else "1" * 6},
            headers=a["headers"],
        )
        assert bad.status_code == 400
        ok = await c.post(f"{ME}/identities/email", json={"email": "second@example.com", "code": code}, headers=a["headers"])
        assert ok.status_code == 200 and ok.json() == {"ok": True}
        me = (await c.get(ME, headers=a["headers"])).json()
        assert any(i["provider"] == "email" and i["subject"] == "second@example.com" and i["verified"] for i in me["identities"])


# --- password ---------------------------------------------------------------------------------------------------------


async def test_set_password_needs_an_email_and_replaces_the_credential():
    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        short = await c.post(f"{ME}/password", json={"password": "short", "current_password": PASSWORD}, headers=a["headers"])
        assert short.status_code == 422
        ok = await c.post(f"{ME}/password", json={"password": "a-brand-new-password-1", "current_password": PASSWORD}, headers=a["headers"])
        assert ok.status_code == 200
        old = await c.post(f"{AUTH}/password/login", json={"email": "user@example.com", "password": PASSWORD})
        new = await c.post(f"{AUTH}/password/login", json={"email": "user@example.com", "password": "a-brand-new-password-1"})
        assert old.status_code == 401 and new.status_code == 200

        # an account with no e-mail (e.g. Telegram-only) must attach one first
        async with maker() as s:
            tg = User(display_name="tg", email=None)
            s.add(tg)
            await s.commit()
        tok, _ = create_access_token(tg.id, False, store_id=(await _main_id(maker)), channel="site")
        r = await c.post(f"{ME}/password", json={"password": "a-brand-new-password-1"}, headers=_bearer(tok))
        assert r.status_code == 400 and _err(r) == "EMAIL_REQUIRED"


async def test_a_token_alone_cannot_change_an_existing_password():
    """R-13: the current password is the proof; a missing or wrong one changes nothing."""
    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        new = {"password": "a-brand-new-password-1"}
        for extra in ({}, {"current_password": "not-the-password"}, {"reauth_code": "123456"}):
            r = await c.post(f"{ME}/password", json={**new, **extra}, headers=a["headers"])
            assert r.status_code == 401 and _err(r) == "REAUTH_REQUIRED", (extra, r.text)
        assert (await c.post(f"{AUTH}/password/login", json={"email": "user@example.com", "password": PASSWORD})).status_code == 200
        same = await c.post(f"{ME}/password", json={"password": PASSWORD, "current_password": PASSWORD}, headers=a["headers"])
        assert same.status_code == 400 and _err(same) == "PASSWORD_UNCHANGED"


async def test_guessing_the_current_password_to_change_it_is_throttled():
    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        body = {"password": "a-brand-new-password-1", "current_password": "wrong-guess-123"}
        seen = [(await c.post(f"{ME}/password", json=body, headers=a["headers"])).status_code for _ in range(7)]
        assert seen[:5] == [401] * 5 and seen[5:] == [429, 429]
        # even the right password is refused while the account is throttled
        right = await c.post(
            f"{ME}/password", json={"password": "a-brand-new-password-1", "current_password": PASSWORD}, headers=a["headers"]
        )
        assert right.status_code == 429


async def test_the_first_password_of_a_google_or_telegram_account_needs_an_emailed_code_used_once():
    """An account with no password yet proves the mailbox it already owns (the same proof as unlinking a login)."""
    async with api_client() as (c, maker, main):
        user = await add_user(maker, email="nopw@example.com", password=None)
        tok, _ = create_access_token(user.id, False, store_id=main.id, channel="site")
        h = _bearer(tok)
        new = {"password": "a-brand-new-password-1"}
        r = await c.post(f"{ME}/password", json=new, headers=h)
        assert r.status_code == 401 and _err(r) == "REAUTH_REQUIRED"
        assert _err(await c.post(f"{ME}/password", json={**new, "reauth_code": "000000"}, headers=h)) == "REAUTH_REQUIRED"
        started = await c.post("/api/v1/identity/reauth/email/start", headers=h)
        assert started.status_code == 200, started.text
        code = started.json()["dev_code"]
        ok = await c.post(f"{ME}/password", json={**new, "reauth_code": code}, headers=h)
        assert ok.status_code == 200, ok.text
        login = await c.post(f"{AUTH}/password/login", json={"email": "nopw@example.com", "password": "a-brand-new-password-1"})
        assert login.status_code == 200
        # the code is single use, and the account now has a password, so the next change needs that instead
        again = await c.post(f"{ME}/password", json={"password": "another-new-password-2", "reauth_code": code}, headers=h)
        assert again.status_code == 401 and _err(again) == "REAUTH_REQUIRED"


async def _main_id(maker):
    from melorin.kernel.models.stores import Store

    async with maker() as s:
        return (await s.scalar(select(Store).where(Store.kind == "main"))).id


# --- TOTP -------------------------------------------------------------------------------------------------------------


async def test_totp_setup_then_enable_requires_a_real_code_and_arms_the_second_factor():
    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        setup = await c.post(f"{ME}/2fa/setup", headers=a["headers"])
        assert setup.status_code == 200
        secret = setup.json()["secret"]
        # The authenticator app shows the store the customer signed in to, never the product name (ADR-R3).
        url = setup.json()["otpauth_url"]
        assert url.startswith("otpauth://totp/main%20store:user@example.com?secret=" + secret)
        assert url.endswith("&issuer=main%20store") and "Melorin" not in url
        async with maker() as s:
            assert (await s.get(User, a["user"].id)).totp_enabled is False  # set-up alone enables nothing

        import time

        bad = await c.post(f"{ME}/2fa/enable", json={"code": "000000"}, headers=a["headers"])
        assert bad.status_code == 400 and _err(bad) == "TOTP_INVALID"
        counter = int(time.time()) // 30
        code = _totp(secret, counter)
        ok = await c.post(f"{ME}/2fa/enable", json={"code": code}, headers=a["headers"])
        assert ok.status_code == 200 and ok.json() == {"ok": True}
        async with maker() as s:
            row = await s.get(User, a["user"].id)
            # the server accepts a code within ±1 TOTP window of its own clock, so
            # the recorded counter may differ from ours when the 30 s boundary is
            # crossed mid-test; asserting an exact fresh time() read is flaky.
            assert row.totp_enabled is True and abs(row.totp_last_counter - counter) <= 1

        # from now on the password alone is not enough
        c.cookies.clear()
        assert (await c.post(f"{AUTH}/password/login", json={"email": "user@example.com", "password": PASSWORD})).status_code == 401


async def test_totp_enable_without_a_prior_setup_is_rejected():
    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        r = await c.post(f"{ME}/2fa/enable", json={"code": "123456"}, headers=a["headers"])
        assert r.status_code == 400 and _err(r) == "TOTP_INVALID"


async def test_replacing_an_armed_second_factor_needs_a_fresh_current_code():
    """R-13: a bearer token alone must not swap the authenticator (that would make a stolen token a lasting takeover)."""
    import time

    from melorin.core.crypto import decrypt

    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        secret = (await c.post(f"{ME}/2fa/setup", headers=a["headers"])).json()["secret"]  # first enrolment: nothing to prove yet
        step = int(time.time()) // 30
        assert (await c.post(f"{ME}/2fa/enable", json={"code": _totp(secret, step)}, headers=a["headers"])).status_code == 200

        # no code, a wrong code, and the code that was just used (replay) are all refused and change nothing
        for payload in (None, {"code": "000000"}, {"code": _totp(secret, step)}):
            r = await c.post(f"{ME}/2fa/setup", json=payload, headers=a["headers"])
            assert r.status_code == 401 and _err(r) == "REAUTH_REQUIRED", (payload, r.text)
            async with maker() as s:
                row = await s.get(User, a["user"].id)
                assert row.totp_enabled is True and decrypt(row.totp_secret_enc) == secret

        # the holder of the authenticator can replace it: the next code is accepted, the new seed is armed only by /2fa/enable
        ok = await c.post(f"{ME}/2fa/setup", json={"code": _totp(secret, step + 1)}, headers=a["headers"])
        assert ok.status_code == 200 and ok.json()["secret"] != secret
        async with maker() as s:
            row = await s.get(User, a["user"].id)
            assert row.totp_enabled is False and decrypt(row.totp_secret_enc) == ok.json()["secret"]


async def test_guessing_the_current_code_to_replace_the_second_factor_is_throttled():
    import time

    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        secret = (await c.post(f"{ME}/2fa/setup", headers=a["headers"])).json()["secret"]
        assert (
            await c.post(f"{ME}/2fa/enable", json={"code": _totp(secret, int(time.time()) // 30)}, headers=a["headers"])
        ).status_code == 200
        seen = [(await c.post(f"{ME}/2fa/setup", json={"code": "000000"}, headers=a["headers"])).status_code for _ in range(7)]
        assert seen[:5] == [401] * 5 and seen[5:] == [429, 429]


# --- admin password -----------------------------------------------------------------------------------------------------


async def _admin_login(c, maker):
    await add_user(maker, email="root@example.com", admin=True, totp=True)
    r = await c.post(f"{AUTH}/password/login", json={"email": "root@example.com", "password": PASSWORD, "totp_code": totp_now()})
    assert r.status_code == 200, r.text
    return _bearer(r.json()["access_token"])


async def test_admin_password_change_guards_and_effect():
    async with api_client() as (c, maker, _):
        h = await _admin_login(c, maker)
        path = f"{AUTH}/admin/password"
        wrong = await c.post(path, json={"current_password": "not-the-password-1", "new_password": "another-strong-pass-1"}, headers=h)
        assert wrong.status_code == 401 and _err(wrong) == "INVALID_CURRENT_PASSWORD"
        same = await c.post(path, json={"current_password": PASSWORD, "new_password": PASSWORD}, headers=h)
        assert same.status_code == 400 and _err(same) == "PASSWORD_UNCHANGED"
        weak = await c.post(path, json={"current_password": PASSWORD, "new_password": "short1A!"}, headers=h)
        assert weak.status_code == 422 and _err(weak) == "PASSWORD_TOO_SHORT"
        ok = await c.post(path, json={"current_password": PASSWORD, "new_password": "another-strong-pass-1"}, headers=h)
        assert ok.status_code == 200 and ok.json() == {"ok": True}
        c.cookies.clear()
        old = await c.post(f"{AUTH}/password/login", json={"email": "root@example.com", "password": PASSWORD, "totp_code": totp_now(1)})
        assert old.status_code == 401


@pytest.mark.parametrize("change", ["password", "inactive", "demoted", "totp_disabled"])
async def test_admin_password_change_rechecks_account_after_verification(monkeypatch, change):
    async with api_client() as (client, maker, _):
        headers = await _admin_login(client, maker)
        async with maker() as session:
            admin = await session.scalar(select(User).where(User.email == "root@example.com"))
            admin_id, original_hash = admin.id, admin.password_hash
        replacement_hash = await security.hash_password("owner-rotated-pass-2")
        verify = account.verify_password

        async def verify_then_change_account(password, stored):
            valid = await verify(password, stored)
            async with maker() as session:
                row = await session.get(User, admin_id)
                if change == "password":
                    row.password_hash = replacement_hash
                elif change == "inactive":
                    row.is_active = False
                elif change == "demoted":
                    row.is_super_admin = False
                else:
                    row.totp_enabled = False
                await session.commit()
            return valid

        monkeypatch.setattr(account, "verify_password", verify_then_change_account)
        response = await client.post(
            f"{AUTH}/admin/password",
            json={"current_password": PASSWORD, "new_password": "another-strong-pass-1"},
            headers=headers,
        )
        async with maker() as session:
            row = await session.get(User, admin_id)
            assert row.password_hash == (replacement_hash if change == "password" else original_hash)
        assert response.status_code == 401
        assert _err(response) == ("INVALID_CURRENT_PASSWORD" if change == "password" else "UNAUTHORIZED")


async def test_admin_password_change_is_not_available_to_customers():
    async with api_client() as (c, maker, _):
        a = await _site_login(c, maker)
        r = await c.post(
            f"{AUTH}/admin/password",
            json={"current_password": PASSWORD, "new_password": "another-strong-pass-1"},
            headers=a["headers"],
        )
        assert r.status_code in (401, 403)
