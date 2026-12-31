"""What a store's ``branding`` column holds and what of it is public. Pure: no database, no HTTP.

``stores.branding`` also carries bookkeeping that is not for visitors: ``sub`` (the subscription-page fields, read through
their own owner / admin endpoints) and ``sub_applied`` (which panel was written, when, with what digest).
"""

INTERNAL_KEYS = ("sub", "sub_applied")


def public_branding(stored: dict | None) -> dict | None:
    """The part of ``stored`` that a public store answer may carry; ``None`` when nothing is left."""
    return {key: value for key, value in (stored or {}).items() if key not in INTERNAL_KEYS} or None
