"""Admin panel «Payments > Gateways»: every destination of the main store can be edited over HTTP.

PUT replaces a destination, PATCH changes some of its fields; both validate the public part per provider (422 names the fields),
treat secrets as write-only (a blank field keeps the stored value, nothing secret is ever returned or audited) and are closed to
anyone who is not a signed-in admin."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from _http import PASSWORD, add_user, api_client, totp_now
from melorin.kernel.models.system import AuditEvent

AUTH = "/api/v1/auth"
URL = "/api/v1/admin/payment-destinations"
CARD = "6037991234567893"  # a Luhn-valid test number
MERCHANT = "merchant-abcdef-1234"
TOKEN = "TOPSECRET-TOKEN"


def _err(r):
    body = r.json()
    return body.get("error", body).get("code") if isinstance(body, dict) else None


def _fields(r) -> dict:
    return r.json()["error"]["details"]["fields"]


async def _admin(c, maker, email="root@example.com"):
    await add_user(maker, email=email, admin=True, totp=True)
    r = await c.post(f"{AUTH}/password/login", json={"email": email, "password": PASSWORD, "totp_code": totp_now()})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _card(**over) -> dict:
    return {"card_number": CARD, "holder": "Ali Rezaei", "bank": "Melli", **over}


async def _put_card(c, h, **over):
    return await c.put(f"{URL}/manual_card", headers=h, json={"is_enabled": True, "public_config": _card(**over)})


async def _put_zarinpal(c, h, **over):
    body = {"is_enabled": True, "public_config": {"sandbox": True}, "secret": {"merchant_id": MERCHANT, "access_token": TOKEN}}
    return await c.put(f"{URL}/zarinpal", headers=h, json={**body, **over})


async def test_the_destination_api_is_closed_to_anonymous_callers():
    async with api_client() as (c, maker, main):
        calls = [
            await c.get(URL),
            await c.put(f"{URL}/manual_card", json={"is_enabled": True, "public_config": _card()}),
            await c.patch(f"{URL}/manual_card", json={"is_enabled": False}),
        ]
        assert [r.status_code for r in calls] == [401, 401, 401]
        assert (await c.get(URL, headers=await _admin(c, maker))).json() == []  # and nothing was created by those calls


async def test_a_card_destination_can_be_created_edited_disabled_and_reordered():
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        created = await _put_card(c, h, card_number="6037 9912 3456 7893", min_amount=10000, max_amount=5000000, sort_order=2)
        assert created.status_code == 200, created.text
        assert created.json() == {
            "provider": "manual_card",
            "is_enabled": True,
            "public_config": _card(min_amount=10000, max_amount=5000000, sort_order=2),  # the number is stored as 16 plain digits
            "has_secret": False,
            "secret_fields": [],
        }
        off = await c.patch(f"{URL}/manual_card", headers=h, json={"is_enabled": False})
        assert off.status_code == 200 and off.json()["is_enabled"] is False
        assert off.json()["public_config"] == created.json()["public_config"]  # only what was sent changed
        edit = await c.patch(f"{URL}/manual_card", headers=h, json={"public_config": {"holder": "Sara Ahmadi", "max_amount": 900000}})
        pc = edit.json()["public_config"]
        assert (pc["holder"], pc["max_amount"], pc["card_number"], pc["min_amount"], pc["bank"]) == (
            "Sara Ahmadi",
            900000,
            CARD,
            10000,
            "Melli",
        )
        assert edit.json()["is_enabled"] is False  # editing details does not re-enable a disabled destination
        listing = (await c.get(URL, headers=h)).json()
        assert [r["provider"] for r in listing] == ["manual_card"]


@pytest.mark.parametrize(
    ("public", "field"),
    [
        (_card(card_number="1234"), "card_number"),
        (_card(card_number="6037991234567890"), "card_number"),  # right length, wrong check digit
        (_card(holder=" "), "holder"),
        (_card(min_amount=10, max_amount=5), "max_amount"),
        (_card(min_amount=-1), "min_amount"),
        (_card(sort_order="first"), "sort_order"),
        (_card(bogus=1), "bogus"),
    ],
)
async def test_an_invalid_card_configuration_is_a_422_that_names_the_field_and_stores_nothing(public, field):
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        r = await c.put(f"{URL}/manual_card", headers=h, json={"is_enabled": True, "public_config": public})
        assert (r.status_code, _err(r)) == (422, "PAYMENT_CONFIG_INVALID")
        assert field in _fields(r)
        assert (await c.get(URL, headers=h)).json() == []


async def test_patch_validates_the_merged_configuration_and_leaves_the_row_untouched_when_refused():
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        await _put_card(c, h, min_amount=1000, max_amount=2000)
        bad = await c.patch(f"{URL}/manual_card", headers=h, json={"is_enabled": False, "public_config": {"min_amount": 5000}})
        assert (bad.status_code, _err(bad)) == (422, "PAYMENT_CONFIG_INVALID") and "max_amount" in _fields(bad)
        row = (await c.get(URL, headers=h)).json()[0]
        assert row["is_enabled"] is True and row["public_config"]["min_amount"] == 1000  # nothing half-applied


async def test_unconfigured_unsupported_and_empty_edits_are_refused_with_a_clear_error():
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        missing = await c.patch(f"{URL}/manual_card", headers=h, json={"is_enabled": False})
        assert (missing.status_code, _err(missing)) == (404, "PAYMENT_DESTINATION_NOT_FOUND")
        for call in (
            c.patch(f"{URL}/stripe", headers=h, json={"is_enabled": False}),
            c.put(f"{URL}/stripe", headers=h, json={"is_enabled": True, "public_config": {}}),
        ):
            r = await call
            assert (r.status_code, _err(r)) == (400, "PAYMENT_PROVIDER_UNSUPPORTED")
        await _put_card(c, h)
        assert (await c.patch(f"{URL}/manual_card", headers=h, json={})).status_code == 422  # nothing to change


async def test_secrets_are_write_only_and_a_blank_field_keeps_the_stored_value():
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        put = await _put_zarinpal(c, h)
        assert put.status_code == 200, put.text
        assert TOKEN not in put.text and MERCHANT not in put.text
        view = put.json()
        assert (view["has_merchant_id"], view["merchant_id_hint"], view["has_access_token"]) == (True, "••••1234", True)
        assert view["secret_fields"] == ["access_token", "merchant_id"] and view["public_config"] == {"sandbox": True, "sort_order": 0}

        blank = await c.patch(f"{URL}/zarinpal", headers=h, json={"secret": {"merchant_id": "", "access_token": "  "}})
        assert blank.status_code == 200 and blank.json()["merchant_id_hint"] == "••••1234" and blank.json()["has_access_token"] is True

        new_mid = await c.patch(f"{URL}/zarinpal", headers=h, json={"secret": {"merchant_id": "merchant-new-99999"}})
        assert new_mid.json()["merchant_id_hint"] == "••••9999" and new_mid.json()["has_access_token"] is True  # the token survives

        sandbox_off = await c.patch(f"{URL}/zarinpal", headers=h, json={"public_config": {"sandbox": False}})
        assert sandbox_off.json()["public_config"]["sandbox"] is False and sandbox_off.json()["has_access_token"] is True

        both = await c.patch(f"{URL}/zarinpal", headers=h, json={"secret": {"access_token": "x", "clear_access_token": True}})
        assert (both.status_code, _err(both)) == (422, "PAYMENT_CONFIG_INVALID")  # replace + delete in one request is ambiguous

        cleared = await c.patch(f"{URL}/zarinpal", headers=h, json={"secret": {"clear_access_token": True}})
        assert cleared.json()["has_access_token"] is False and cleared.json()["merchant_id_hint"] == "••••9999"

        listing = await c.get(URL, headers=h)
        assert all(s not in listing.text for s in (TOKEN, MERCHANT, "merchant-new-99999"))


async def test_zarinpal_cannot_be_enabled_without_a_merchant_id_but_a_disabled_draft_can_be_saved():
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        refused = await c.put(f"{URL}/zarinpal", headers=h, json={"is_enabled": True, "public_config": {}})
        assert (refused.status_code, _err(refused)) == (422, "PAYMENT_CONFIG_INVALID")
        draft = await c.put(f"{URL}/zarinpal", headers=h, json={"is_enabled": False, "public_config": {}})
        assert draft.status_code == 200 and draft.json()["has_merchant_id"] is False
        enable = await c.patch(f"{URL}/zarinpal", headers=h, json={"is_enabled": True})
        assert enable.status_code == 422  # still no merchant id
        ok = await c.patch(f"{URL}/zarinpal", headers=h, json={"is_enabled": True, "secret": {"merchant_id": MERCHANT}})
        assert ok.status_code == 200 and ok.json()["is_enabled"] is True


async def test_destinations_are_listed_in_display_order():
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        await _put_zarinpal(c, h, public_config={"sandbox": False, "sort_order": 5})
        await _put_card(c, h, sort_order=9)
        assert [r["provider"] for r in (await c.get(URL, headers=h)).json()] == ["zarinpal", "manual_card"]
        await c.patch(f"{URL}/manual_card", headers=h, json={"public_config": {"sort_order": 1}})
        assert [r["provider"] for r in (await c.get(URL, headers=h)).json()] == ["manual_card", "zarinpal"]


async def test_every_edit_is_audited_with_the_changed_fields_and_never_a_secret_or_a_full_card_number():
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        await _put_zarinpal(c, h)
        await _put_card(c, h, min_amount=1000)
        await c.patch(f"{URL}/manual_card", headers=h, json={"is_enabled": False, "public_config": {"min_amount": 2000}})
        await c.patch(f"{URL}/zarinpal", headers=h, json={"secret": {"access_token": "ROTATED-TOKEN"}})
        async with maker() as s:
            events = (
                await s.scalars(
                    select(AuditEvent).where(AuditEvent.action == "store.payment_config_updated").order_by(AuditEvent.created_at)
                )
            ).all()
        assert len(events) == 4 and {e.actor_type for e in events} == {"admin"}
        dumped = json.dumps([e.data for e in events], ensure_ascii=False)
        assert all(s not in dumped for s in (TOKEN, "ROTATED-TOKEN", MERCHANT, CARD))
        card_edit = next(
            e.data
            for e in events
            if e.data["provider"] == "manual_card" and e.data.get("was_enabled") is True and e.data["enabled"] is False
        )
        assert card_edit["changed_fields"] == ["min_amount"] and card_edit["min_amount"] == [1000, 2000]
        rotate = events[-1].data
        assert rotate["provider"] == "zarinpal" and rotate["secret_changed"] is True and rotate["access_token_changed"] is True
