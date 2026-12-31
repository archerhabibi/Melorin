"""``domain.store_branding``: what is accepted, what is stored and what is public."""

import pytest

from melorin.domain.store_branding import LIMITS, clean_field, merge_branding, public_branding


@pytest.mark.parametrize(
    "raw, want",
    [
        ("@My_Shop", "https://t.me/My_Shop"),
        ("https://t.me/my_shop", "https://t.me/my_shop"),
        ("tg://resolve?domain=my_shop", "tg://resolve?domain=my_shop"),
        ("  ", ""),
    ],
)
def test_support_links(raw, want):
    assert clean_field("support_url", raw) == want


@pytest.mark.parametrize("raw", ["t.me/my_shop", "@ab", "ftp://x.example", "https://", "https://a b.example", "tg:", "https://[bad"])
def test_refused_support_links(raw):
    with pytest.raises(ValueError):
        clean_field("support_url", raw)


@pytest.mark.parametrize("key", [k for k in LIMITS if k not in ("primary_color", "support_url")])
def test_every_text_has_its_limit(key):
    assert clean_field(key, "ا" * LIMITS[key]) == "ا" * LIMITS[key]
    with pytest.raises(ValueError):
        clean_field(key, "ا" * (LIMITS[key] + 1))


def test_persian_half_space_survives():
    assert clean_field("headline", "می\u200cخواهم") == "می\u200cخواهم"


def test_a_tab_in_the_introduction_is_a_space():
    assert clean_field("intro", "a\tb\r\nc") == "a b\nc"


def test_public_view_ignores_what_is_not_a_valid_setting():
    stored = {"primary_color": "nope", "contact": "  0912  ", "logo": "x", "sub": {}, "sub_applied": {}, "intro": 5}
    assert public_branding(stored) == {"contact": "0912"}
    assert public_branding(None) is None and public_branding({"sub": {"a": 1}}) is None and public_branding(["x"]) is None


def test_merge_keeps_unsent_settings_and_internal_records():
    stored = {"contact": "0912", "headline": "h", "sub_applied": {"p": 1}, "title": "legacy"}
    assert merge_branding(stored, {"headline": None}) == {"contact": "0912", "sub_applied": {"p": 1}}
    assert merge_branding({"contact": "0912"}, {"contact": ""}) is None
