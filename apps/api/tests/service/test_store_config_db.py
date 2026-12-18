"""The main store's payment destination lives in StorePaymentConfiguration like every other store's (no global fallback)."""

from __future__ import annotations

import json
import uuid

import pytest

from _db import make_store, open_session
from melorin.core.crypto import decrypt
from melorin.core.errors import AppError
from melorin.modules.payments import service as pay
from melorin.modules.payments import store_config

ACTOR = uuid.uuid4()
CARD = "6037991234567893"  # a Luhn-valid test number


def test_legacy_rows_convert_only_complete_destinations():
    rows = store_config.legacy_rows(
        {
            "card.info": {"card_number": "6037", "holder": "Ali", "bank": "melli"},
            "gateway.zarinpal": {"merchant_id": "m-1", "sandbox": True, "access_token": "t"},
        }
    )
    assert rows == [
        ("manual_card", {"card_number": "6037", "holder": "Ali", "bank": "melli"}, {}),
        ("zarinpal", {"sandbox": True}, {"merchant_id": "m-1", "access_token": "t"}),
    ]
    assert store_config.legacy_rows({"card.info": {"card_number": "", "holder": ""}, "gateway.zarinpal": {}}) == []


def test_legacy_keys_are_reserved():
    for key in ("card.info", "gateway.zarinpal", "destination.crypto"):
        assert store_config.is_legacy_key(key)
    assert not store_config.is_legacy_key("referral.commission_bp")


async def test_main_store_without_a_configuration_is_disabled_not_falling_back():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        for provider in ("manual_card", "zarinpal"):
            with pytest.raises(AppError) as ei:
                await pay.store_payment_settings(s, main, provider)
            assert ei.value.code == "PAYMENT_METHOD_DISABLED"


async def test_main_store_uses_its_own_configuration():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        await store_config.upsert(
            s,
            store_id=main.id,
            provider="manual_card",
            is_enabled=True,
            public_config={"card_number": CARD, "holder": "Ali"},
            secret=None,
            actor_id=ACTOR,
            actor_type="admin",
        )
        await s.flush()
        got = await pay.store_payment_settings(s, main, "manual_card")
        assert got["card.info"]["card_number"] == CARD


async def test_store_payment_settings_carry_the_stores_own_name_for_adapters():
    """ADR-R3: adapters put the STORE's name where a customer reads it (the gateway page); the name is public, never a secret."""
    async with open_session() as s:
        main = await make_store(s, kind="main")
        main.name = "Paris VPN"
        await store_config.upsert(
            s,
            store_id=main.id,
            provider="zarinpal",
            is_enabled=True,
            public_config={"sandbox": False},
            secret={"merchant_id": "m-1", "access_token": "S3CR3T-VALUE"},
            actor_id=ACTOR,
            actor_type="admin",
        )
        await s.flush()
        got = await pay.store_payment_settings(s, main, "zarinpal")
        assert got["store"] == {"name": "Paris VPN"}
        assert "S3CR3T-VALUE" not in str(got["store"]) and "S3CR3T-VALUE" not in str(got["destination.zarinpal"])


async def test_zarinpal_edit_keeps_the_stored_access_token_and_view_hides_secrets():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(
            store_id=main.id, provider="zarinpal", is_enabled=True, public_config={"sandbox": False}, actor_id=ACTOR, actor_type="admin"
        )
        await store_config.upsert(s, secret={"merchant_id": "m-1", "access_token": "S3CR3T-VALUE"}, **kw)
        row = await store_config.upsert(s, secret={"merchant_id": "m-2"}, **kw)
        await s.flush()
        assert json.loads(decrypt(row.secret_enc)) == {"access_token": "S3CR3T-VALUE", "merchant_id": "m-2"}
        view = store_config.admin_view(row)
        assert view["has_merchant_id"] is True and view["merchant_id_hint"] == "••••" and view["has_secret"] is True
        assert "merchant_id" not in view  # the merchant id is a credential too: only a masked hint leaves the server
        assert view["has_access_token"] is True
        assert "S3CR3T-VALUE" not in json.dumps(view) and "m-2" not in json.dumps(view)
        # secret=None keeps whatever is stored
        row = await store_config.upsert(s, secret=None, **kw)
        assert json.loads(decrypt(row.secret_enc))["access_token"] == "S3CR3T-VALUE"


async def test_zarinpal_access_token_can_be_added_replaced_and_explicitly_cleared():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(
            store_id=main.id, provider="zarinpal", is_enabled=True, public_config={"sandbox": True}, actor_id=ACTOR, actor_type="admin"
        )
        row = await store_config.upsert(s, secret={"merchant_id": "merchant-1"}, **kw)
        assert json.loads(decrypt(row.secret_enc)) == {"merchant_id": "merchant-1"}

        row = await store_config.upsert(s, secret={"merchant_id": "merchant-1", "access_token": " token-one "}, **kw)
        assert json.loads(decrypt(row.secret_enc)) == {"merchant_id": "merchant-1", "access_token": "token-one"}

        # Omitting the password field preserves the existing token.
        row = await store_config.upsert(s, secret={"merchant_id": "merchant-2"}, **kw)
        assert json.loads(decrypt(row.secret_enc)) == {"merchant_id": "merchant-2", "access_token": "token-one"}

        # An empty password field is not an implicit deletion.
        row = await store_config.upsert(s, secret={"merchant_id": "merchant-2", "access_token": ""}, **kw)
        assert json.loads(decrypt(row.secret_enc))["access_token"] == "token-one"

        row = await store_config.upsert(s, secret={"merchant_id": "merchant-2", "access_token": "token-two"}, **kw)
        assert json.loads(decrypt(row.secret_enc))["access_token"] == "token-two"
        assert store_config.admin_view(row)["has_access_token"] is True

        row = await store_config.upsert(s, secret={"merchant_id": "merchant-2", "clear_access_token": True}, **kw)
        assert json.loads(decrypt(row.secret_enc)) == {"merchant_id": "merchant-2"}
        assert store_config.admin_view(row)["has_access_token"] is False


async def test_zarinpal_secret_update_rejects_ambiguous_or_unknown_fields():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(store_id=main.id, provider="zarinpal", is_enabled=True, public_config={}, actor_id=ACTOR, actor_type="admin")
        for secret in (
            {"merchant_id": "m", "access_token": "token", "clear_access_token": True},
            {"merchant_id": "m", "unexpected": "value"},
            {"merchant_id": "m", "access_token": 123},
            {"merchant_id": "m", "clear_access_token": "yes"},
            {"merchant_id": "", "access_token": "token"},
            {"merchant_id": "   "},
            {"access_token": "token"},
            {},
        ):
            with pytest.raises(AppError) as exc:
                await store_config.upsert(s, secret=secret, **kw)
            assert exc.value.code == "PAYMENT_CONFIG_INVALID"
        # a refused request leaves nothing behind: no row was created, nothing half-applied
        assert await store_config.list_configs(s, main.id) == []


async def test_refused_zarinpal_update_keeps_the_existing_row_untouched():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(store_id=main.id, provider="zarinpal", actor_id=ACTOR, actor_type="admin")
        await store_config.upsert(
            s, is_enabled=True, public_config={"sandbox": True}, secret={"merchant_id": "m", "access_token": "t"}, **kw
        )
        await s.flush()
        with pytest.raises(AppError):
            await store_config.upsert(
                s, is_enabled=False, public_config={"sandbox": False}, secret={"access_token": "t2", "clear_access_token": True}, **kw
            )
        row = (await store_config.list_configs(s, main.id))[0]
        assert row.is_enabled is True and row.public_config == {"sandbox": True, "sort_order": 0}
        assert json.loads(decrypt(row.secret_enc)) == {"merchant_id": "m", "access_token": "t"}


def test_only_card_and_zarinpal_are_editable_for_the_main_store():
    store_config.require_main_store_provider("manual_card")
    with pytest.raises(AppError):
        store_config.require_main_store_provider("crypto")


# ----------------------------------------------------------------------------------------------- editing: validation / patch / secrets
from sqlalchemy import select  # noqa: E402

from melorin.kernel.models.system import AuditEvent  # noqa: E402

CARD_KW = dict(provider="manual_card", is_enabled=True, secret=None, actor_id=ACTOR, actor_type="admin")


async def test_card_destination_is_validated_and_normalised():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        row = await store_config.upsert(
            s,
            store_id=main.id,
            public_config={
                "card_number": "۶۰۳۷ 9912-3456 7893",  # Persian digits, spaces and dashes are accepted ...
                "holder": "  علی رضایی ",
                "bank": "ملی",
                "min_amount": 10000,
                "max_amount": 500000,
                "sort_order": 2,
            },
            **CARD_KW,
        )
        assert row.public_config == {  # ... and stored as 16 ASCII digits, trimmed
            "card_number": CARD,
            "holder": "علی رضایی",
            "bank": "ملی",
            "min_amount": 10000,
            "max_amount": 500000,
            "sort_order": 2,
        }


@pytest.mark.parametrize(
    ("public", "field"),
    [
        ({"card_number": "6037991234567890", "holder": "Ali"}, "card_number"),  # fails the check digit: a typo
        ({"card_number": "1234", "holder": "Ali"}, "card_number"),
        ({"card_number": CARD, "holder": ""}, "holder"),
        ({"card_number": CARD}, "holder"),
        ({"holder": "Ali"}, "card_number"),
        ({"card_number": CARD, "holder": "Ali", "min_amount": 5000, "max_amount": 1000}, "max_amount"),
        ({"card_number": CARD, "holder": "Ali", "min_amount": -1}, "min_amount"),
        ({"card_number": CARD, "holder": "Ali", "min_amount": "1000"}, "min_amount"),
        ({"card_number": CARD, "holder": "Ali", "max_amount": True}, "max_amount"),
        ({"card_number": CARD, "holder": "Ali", "sort_order": 100000}, "sort_order"),
        ({"card_number": CARD, "holder": "Ali", "surprise": 1}, "surprise"),
    ],
)
async def test_invalid_card_configuration_is_refused_with_the_field_named(public, field):
    async with open_session() as s:
        main = await make_store(s, kind="main")
        with pytest.raises(AppError) as exc:
            await store_config.upsert(s, store_id=main.id, public_config=public, **CARD_KW)
        assert (exc.value.status, exc.value.code) == (422, "PAYMENT_CONFIG_INVALID")
        assert field in exc.value.details["fields"]
        assert await store_config.list_configs(s, main.id) == []  # nothing was created


async def test_generic_destination_keeps_plain_details_but_refuses_credentials_in_the_public_part():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(store_id=main.id, provider="crypto", is_enabled=True, secret=None, actor_id=ACTOR, actor_type="admin")
        row = await store_config.upsert(s, public_config={"address": "TXyz", "network": "TRC20", "min_amount": 5}, **kw)
        assert row.public_config == {"address": "TXyz", "network": "TRC20", "min_amount": 5, "sort_order": 0}
        for bad in ({"api_key": "k"}, {"webhook_secret": "k"}, {"nested": {"a": 1}}, {"min_amount": 9, "max_amount": 1}):
            with pytest.raises(AppError) as exc:
                await store_config.upsert(s, public_config=bad, **kw)
            assert exc.value.code == "PAYMENT_CONFIG_INVALID"


async def test_blank_secret_fields_keep_the_stored_values_for_every_provider():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(store_id=main.id, provider="crypto", is_enabled=True, public_config={"address": "A"}, actor_id=ACTOR, actor_type="admin")
        await store_config.upsert(s, secret={"api_key": "KEY-1", "pin": "1111"}, **kw)
        row = await store_config.upsert(s, secret={"api_key": "", "pin": "2222", "note": "   "}, **kw)  # blank = keep, set = replace
        assert json.loads(decrypt(row.secret_enc)) == {"api_key": "KEY-1", "pin": "2222"}
        view = store_config.admin_view(row)
        assert view["secret_fields"] == ["api_key", "pin"] and view["has_secret"] is True
        assert "KEY-1" not in json.dumps(view) and "2222" not in json.dumps(view)


async def test_zarinpal_merchant_id_may_be_left_blank_on_edit_and_only_a_hint_is_shown():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(
            store_id=main.id, provider="zarinpal", is_enabled=True, public_config={"sandbox": False}, actor_id=ACTOR, actor_type="admin"
        )
        await store_config.upsert(s, secret={"merchant_id": "merchant-id-0001", "access_token": "TOK"}, **kw)
        row = await store_config.upsert(s, secret={"merchant_id": "", "access_token": ""}, **kw)
        assert json.loads(decrypt(row.secret_enc)) == {"merchant_id": "merchant-id-0001", "access_token": "TOK"}
        view = store_config.admin_view(row)
        assert view["merchant_id_hint"] == "••••0001" and "merchant-id-0001" not in json.dumps(view)


async def test_enabling_zarinpal_without_any_merchant_id_is_refused_but_a_disabled_draft_is_fine():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(store_id=main.id, provider="zarinpal", public_config={}, secret=None, actor_id=ACTOR, actor_type="admin")
        with pytest.raises(AppError) as exc:
            await store_config.upsert(s, is_enabled=True, **kw)
        assert (exc.value.status, exc.value.code) == (422, "PAYMENT_CONFIG_INVALID")
        row = await store_config.upsert(s, is_enabled=False, **kw)
        assert row.is_enabled is False


async def test_patch_changes_only_what_is_sent():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        await store_config.upsert(
            s,
            store_id=main.id,
            public_config={"card_number": CARD, "holder": "Ali", "bank": "ملی", "sort_order": 3},
            **CARD_KW,
        )
        kw = dict(store_id=main.id, provider="manual_card", secret=None, actor_id=ACTOR, actor_type="admin")
        row = await store_config.patch(s, is_enabled=False, public_config=None, **kw)  # a toggle touches nothing else
        assert row.is_enabled is False and row.public_config["holder"] == "Ali" and row.public_config["sort_order"] == 3
        row = await store_config.patch(s, is_enabled=None, public_config={"min_amount": 20000, "holder": "Reza"}, **kw)  # merged
        assert row.is_enabled is False
        assert row.public_config == {**row.public_config, "card_number": CARD, "holder": "Reza", "bank": "ملی", "min_amount": 20000}
        with pytest.raises(AppError) as exc:  # the merged result is validated as a whole
            await store_config.patch(s, is_enabled=None, public_config={"max_amount": 100}, **kw)
        assert exc.value.code == "PAYMENT_CONFIG_INVALID" and "max_amount" in exc.value.details["fields"]
        assert row.public_config["min_amount"] == 20000 and "max_amount" not in row.public_config


async def test_patch_of_a_destination_that_was_never_configured_is_a_404():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        with pytest.raises(AppError) as exc:
            await store_config.patch(
                s,
                store_id=main.id,
                provider="zarinpal",
                is_enabled=True,
                public_config=None,
                secret=None,
                actor_id=ACTOR,
                actor_type="admin",
            )
        assert (exc.value.status, exc.value.code) == (404, "PAYMENT_DESTINATION_NOT_FOUND")


async def test_destinations_are_listed_in_display_order():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        await store_config.upsert(
            s,
            store_id=main.id,
            public_config={"sandbox": False, "sort_order": 5},
            **{**CARD_KW, "provider": "zarinpal", "secret": {"merchant_id": "m"}},
        )
        await store_config.upsert(s, store_id=main.id, public_config={"card_number": CARD, "holder": "Ali", "sort_order": 9}, **CARD_KW)
        await s.flush()
        assert [r.provider for r in await store_config.list_configs(s, main.id)] == ["zarinpal", "manual_card"]
        await store_config.patch(
            s,
            store_id=main.id,
            provider="manual_card",
            is_enabled=None,
            public_config={"sort_order": 1},
            secret=None,
            actor_id=ACTOR,
            actor_type="admin",
        )
        await s.flush()
        assert [r.provider for r in await store_config.list_configs(s, main.id)] == ["manual_card", "zarinpal"]


async def test_every_edit_is_audited_with_the_changed_fields_and_never_a_secret_value():
    async with open_session() as s:
        main = await make_store(s, kind="main")
        kw = dict(store_id=main.id, provider="zarinpal", actor_id=ACTOR, actor_type="admin")
        await store_config.upsert(
            s, is_enabled=True, public_config={"sandbox": False}, secret={"merchant_id": "MID-SECRET", "access_token": "TOK-SECRET"}, **kw
        )
        await store_config.patch(s, is_enabled=False, public_config={"sandbox": True, "min_amount": 1000}, secret=None, **kw)
        await s.flush()
        events = (
            await s.scalars(select(AuditEvent).where(AuditEvent.action == "store.payment_config_updated").order_by(AuditEvent.created_at))
        ).all()
        assert len(events) == 2
        created, changed = events[0].data, events[1].data
        assert created["created"] is True and created["secret_changed"] is True and created["access_token_changed"] is True
        assert changed["created"] is False and changed["was_enabled"] is True and changed["enabled"] is False
        assert changed["changed_fields"] == ["min_amount", "sandbox"] and changed["min_amount"] == [None, 1000]
        assert changed["secret_changed"] is False
        assert "SECRET" not in json.dumps([e.data for e in events])
