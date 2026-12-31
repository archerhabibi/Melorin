"""The bot texts a reseller store can customise (``Store.bot_messages``): one rule for the admin and for the owner."""

from melorin.core.errors import AppError

# Unknown keys are rejected so typos do not silently vanish.
BOT_TEXT_KEYS = {"welcome": 1000, "support": 500, "rules": 3000}


def clean_bot_texts(raw: dict) -> dict[str, str]:
    """Stripped, non-empty texts; 422 for an unknown key, a value that is not text or one that is too long."""
    bad = sorted(set(raw) - set(BOT_TEXT_KEYS))
    if bad:
        raise AppError("INVALID_BOT_TEXT", f"کلید متن ربات نامعتبر است: {', '.join(bad)}", 422)
    out = {}
    for key, value in raw.items():
        if not isinstance(value, str):
            raise AppError("INVALID_BOT_TEXT", f"متن «{key}» باید نوشته باشد.", 422)
        value = value.strip()
        if len(value) > BOT_TEXT_KEYS[key]:
            raise AppError("BOT_TEXT_TOO_LONG", f"متن «{key}» بیش از {BOT_TEXT_KEYS[key]} نویسه است.", 422)
        if value:
            out[key] = value
    return out


def merge_bot_texts(current: dict | None, changes: dict) -> dict[str, str] | None:
    """``changes`` over ``current``: a key that is not sent is kept, an empty text removes it. ``None`` when none is left."""
    cleaned = clean_bot_texts(changes)
    kept = {key: value for key, value in (current or {}).items() if key not in changes}
    return {**kept, **cleaned} or None
