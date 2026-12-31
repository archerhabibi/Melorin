"""A store's public branding: the settings its website and its bots share. Pure: no database, no HTTP.

One place validates them and one place decides what is public. They live in ``stores.branding`` (JSON). The same column also
holds bookkeeping that is not for visitors: ``sub`` (the subscription-page fields, read through their own owner / admin
endpoints) and ``sub_applied`` (which panel was written, when, with what digest). The store's title is ``stores.name`` and its
texts (welcome / support / rules) are ``stores.bot_messages``; neither is duplicated here.

Every setting is optional: unset means the default of whoever shows it.
"""

import re
import unicodedata
from urllib.parse import urlsplit

INTERNAL_KEYS = ("sub", "sub_applied")
# field -> longest accepted value
LIMITS = {"primary_color": 7, "support_url": 200, "contact": 200, "headline": 80, "intro": 600}
LABELS = {
    "primary_color": "رنگ اصلی",
    "support_url": "لینک پشتیبانی",
    "contact": "راه تماس",
    "headline": "تیتر صفحهٔ اصلی",
    "intro": "معرفی فروشگاه",
}

_COLOR = re.compile(r"#[0-9a-f]{6}")
_TELEGRAM_NAME = re.compile(r"@[A-Za-z][A-Za-z0-9_]{3,31}")
_URL_UNSAFE = re.compile(r"[\s<>\"'`\\{}]")


def _link(text: str) -> str:
    if _TELEGRAM_NAME.fullmatch(text):
        return "https://t.me/" + text[1:]
    refused = ValueError("لینک پشتیبانی باید آدرس https:// یا tg:// یا نام کاربری تلگرام (@name) باشد.")
    if _URL_UNSAFE.search(text):
        raise refused
    try:
        parts = urlsplit(text)
        host, credentials = parts.hostname, parts.username or parts.password
    except ValueError as exc:
        raise refused from exc
    if parts.scheme == "https" and host and not credentials:
        return text
    if parts.scheme == "tg" and (parts.netloc or parts.path):
        return text
    raise refused


def clean_field(key: str, value: str) -> str:
    """The stored form of one setting; ``""`` means "not set". ``ValueError`` (with a Persian reason) when it is not acceptable."""
    if key not in LIMITS:
        raise ValueError(f"تنظیم ناشناخته است: {key}")
    # only the introduction may span lines
    if key == "intro":
        text = value.replace("\r\n", "\n").replace("\t", " ").strip()
    else:
        text = " ".join(value.split())
    if not text:
        return ""
    allowed = "\n" if key == "intro" else ""
    if any(unicodedata.category(ch) == "Cc" and ch not in allowed for ch in text):
        raise ValueError(f"«{LABELS[key]}» نباید نویسهٔ کنترلی داشته باشد.")
    if key == "primary_color":
        text = text.lower()
        if not _COLOR.fullmatch(text):
            raise ValueError("رنگ اصلی باید به شکل #rrggbb باشد.")
    elif key == "support_url":
        text = _link(text)
    if len(text) > LIMITS[key]:
        raise ValueError(f"«{LABELS[key]}» بیش از {LIMITS[key]} نویسه است.")
    return text


def public_branding(stored: dict | None) -> dict[str, str] | None:
    """What a public store answer may carry: the known settings whose stored value is still valid. ``None`` when there is none.

    Older rows may hold other keys or values written before this validation; they are ignored, never passed on.
    """
    if not isinstance(stored, dict):
        return None
    out = {}
    for key in LIMITS:
        value = stored.get(key)
        if not isinstance(value, str):
            continue
        try:
            cleaned = clean_field(key, value)
        except ValueError:
            continue
        if cleaned:
            out[key] = cleaned
    return out or None


def merge_branding(stored: dict | None, changes: dict[str, str | None]) -> dict | None:
    """``changes`` over ``stored``: a setting that is not sent is kept, ``None`` or an empty text removes it.

    The internal records are carried over untouched; anything else unknown in an older row is dropped.
    """
    merged: dict = dict(public_branding(stored) or {})
    for key, value in changes.items():
        merged[key] = clean_field(key, value or "")
    merged = {key: value for key, value in merged.items() if value}
    if isinstance(stored, dict):
        merged.update({key: stored[key] for key in INTERNAL_KEYS if key in stored})
    return merged or None
