"""The one way a store's public branding settings are changed."""

from melorin.core.errors import AppError
from melorin.domain.store_branding import merge_branding
from melorin.modules.catalog.schemas import BrandingChanges


def merged_branding(stored: dict | None, changes: BrandingChanges) -> dict | None:
    """``stores.branding`` after ``changes`` (only the settings that were sent); 422 with the reason when one is not acceptable."""
    try:
        return merge_branding(stored, changes.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise AppError("INVALID_BRANDING", str(exc), 422) from exc
