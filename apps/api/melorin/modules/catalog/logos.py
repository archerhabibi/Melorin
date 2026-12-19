"""Store logos: one logo per store (``store_logos``), its square PNG renditions in ``file_objects``.

The owner of a store - the platform admin for the main store, the reseller for their own store - uploads one picture;
``core.imaging.process_logo`` validates it and produces the renditions (favicon, header, apple-touch icon, login card). Only the
renditions are stored, never the upload. A logo is public branding (every visitor of the storefront sees it, and the browser asks for
the favicon before any login), so it is served without authentication from a URL that carries the logo's version and can therefore be
cached for a year.

Isolation is structural: every function here takes the ``Store`` it works on, the routes obtain that store from the caller's own
context (``OwnerCtx`` / the main store for an admin), and the rendition files carry ``store_id`` too. There is no path in which one
store's identifier selects another store's logo for writing.

Every change locks the store row first, writes new files before the rows point at them, and deletes replaced files only after the
commit: a failure at any step leaves the store with its previous complete logo (or none) and no stray file.
"""

import asyncio
import hashlib
import html
import logging
import uuid
from typing import cast

from fastapi import UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import audit, imaging
from melorin.core.errors import NotFound
from melorin.core.storage import get_storage
from melorin.kernel.models.stores import Store, StoreLogo
from melorin.kernel.models.system import FileObject
from melorin.modules.catalog import images
from melorin.modules.catalog.schemas import LogoFit, StoreLogoManageOut, StoreLogoOut, StoreLogoState

log = logging.getLogger("melorin.catalog.logos")

PURPOSE = "store_logo"
IMMUTABLE = images.IMMUTABLE  # the URL contains the version: a new logo is a new URL
REVALIDATE = "public, max-age=300"  # a request without (or with an outdated) version
SIZES: tuple[int, ...] = imaging.LOGO_SIZES


def logo_url(store_id: uuid.UUID, version: str, size: int) -> str:
    """Public path of one rendition of a store's logo."""
    return f"/api/v1/stores/{store_id}/logo/{size}?v={version}"


def logo_out(store_id: uuid.UUID, version: str) -> StoreLogoOut:
    """The public view: just URLs and the version (built from ``stores.logo_version``, no query of its own)."""
    return StoreLogoOut(
        version=version,
        favicon_url=logo_url(store_id, version, 32),
        url=logo_url(store_id, version, 64),
        url_2x=logo_url(store_id, version, 128),
        apple_touch_url=logo_url(store_id, version, 180),
        large_url=logo_url(store_id, version, 512),
    )


def _manage_out(store_id: uuid.UUID, row: StoreLogo) -> StoreLogoManageOut:
    return StoreLogoManageOut(
        **logo_out(store_id, row.version).model_dump(),
        fit=cast(LogoFit, row.fit),  # the table's CHECK constraint allows nothing else
        has_alpha=row.has_alpha,
        width=row.width,
        height=row.height,
        source_format=row.source_format,
        updated_at=row.updated_at,
    )


async def _locked(session: AsyncSession, store_id: uuid.UUID) -> Store:
    """The store row, locked for the rest of the transaction so two people cannot change its logo at once."""
    q = select(Store).where(Store.id == store_id).with_for_update().execution_options(populate_existing=True)
    s = await session.scalar(q)
    if s is None:
        raise NotFound("فروشگاه")
    return s


async def _current(session: AsyncSession, store_id: uuid.UUID) -> StoreLogo | None:
    q = select(StoreLogo).where(StoreLogo.store_id == store_id).execution_options(populate_existing=True)
    return await session.scalar(q)


async def state(session: AsyncSession, store: Store) -> StoreLogoState:
    """What the management screens show: the current logo (with how it was fitted) or ``None``."""
    row = await _current(session, store.id)
    return StoreLogoState(logo=_manage_out(store.id, row) if row else None)


async def detach(session: AsyncSession, store: Store) -> list[str]:
    """Delete a store's logo rows inside the caller's transaction; return the storage keys to delete after the commit."""
    row = await _current(session, store.id)
    store.logo_version = None
    if row is None:
        return []
    ids = [uuid.UUID(v) for v in row.files.values()]
    await session.delete(row)
    await session.flush()  # the logo row goes before the file rows it points at
    # store_id is part of the filter: a logo row can only ever point at this store's own files
    rows = (await session.scalars(select(FileObject).where(FileObject.id.in_(ids), FileObject.store_id == store.id))).all()
    keys = [fo.storage_key for fo in rows]
    for fo in rows:
        await session.delete(fo)
    await session.flush()
    return keys


async def set_logo(
    session: AsyncSession, store_id: uuid.UUID, *, actor_id: uuid.UUID, actor_type: str, file: UploadFile, fit: LogoFit
) -> Store:
    """Set or replace a store's logo. The upload is fully validated (and decoded) before anything is stored."""
    data = await images.read_upload(file)
    processed = await asyncio.to_thread(imaging.process_logo, data, fit)  # CPU-bound: keep the event loop free
    storage = get_storage()
    new_keys: list[str] = []
    committed = False
    try:
        store = await _locked(session, store_id)
        rows: dict[int, FileObject] = {}
        for edge, blob in processed.variants.items():
            key = await storage.put(blob, imaging.LOGO_OUTPUT_TYPE)
            new_keys.append(key)
            rows[edge] = FileObject(
                owner_user_id=actor_id,
                store_id=store.id,
                purpose=PURPOSE,
                storage_key=key,
                content_type=imaging.LOGO_OUTPUT_TYPE,
                size=len(blob),
                sha256=hashlib.sha256(blob).hexdigest(),
            )
        old_keys = await detach(session, store)
        session.add_all(rows.values())
        await session.flush()
        session.add(
            StoreLogo(
                store_id=store.id,
                version=processed.version,
                files={str(edge): str(fo.id) for edge, fo in rows.items()},
                fit=processed.fit,
                has_alpha=processed.has_alpha,
                width=processed.width,
                height=processed.height,
                source_format=processed.source_format,
                updated_by=actor_id,
            )
        )
        store.logo_version = processed.version
        audit.record(
            session,
            "store.logo_replaced" if old_keys else "store.logo_set",
            actor_id=actor_id,
            actor_type=actor_type,
            entity_type="store",
            entity_id=store.id,
            store_id=store.id,
            data={
                "version": processed.version,
                "source_format": processed.source_format,
                "width": processed.width,
                "height": processed.height,
                "fit": processed.fit,
                "has_alpha": processed.has_alpha,
            },
        )
        await session.commit()
        committed = True
    finally:
        if not committed:  # any failure or a cancelled request: nothing references the new files, so they must not stay
            await session.rollback()
            await images.delete_keys(new_keys)
    await images.delete_keys(old_keys)
    return store


async def clear_logo(session: AsyncSession, store_id: uuid.UUID, *, actor_id: uuid.UUID, actor_type: str) -> Store:
    """Remove a store's logo (the site goes back to the monogram). A store without one is not an error: the call is idempotent."""
    store = await _locked(session, store_id)
    old_keys = await detach(session, store)
    if old_keys:
        audit.record(
            session,
            "store.logo_removed",
            actor_id=actor_id,
            actor_type=actor_type,
            entity_type="store",
            entity_id=store.id,
            store_id=store.id,
        )
    await session.commit()
    await images.delete_keys(old_keys)
    return store


async def logo_response(
    session: AsyncSession, store: Store, size: int, *, version: str | None, if_none_match: str | None, download_name: str | None = None
) -> Response:
    """Serve one rendition. 404 for a store without a logo or an unknown size."""
    row = await session.scalar(select(StoreLogo).where(StoreLogo.store_id == store.id))
    file_id = uuid.UUID(row.files[str(size)]) if row and str(size) in row.files else None
    fo = await session.scalar(select(FileObject).where(FileObject.id == file_id, FileObject.store_id == store.id)) if file_id else None
    if row is None or fo is None:
        raise NotFound("لوگو")
    etag = f'"{row.version}-{size}"'
    headers = {
        "ETag": etag,
        "Cache-Control": IMMUTABLE if version == row.version else REVALIDATE,
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
    }
    if if_none_match and etag in {t.strip().removeprefix("W/") for t in if_none_match.split(",")}:
        return Response(status_code=304, headers=headers)
    try:
        data = await get_storage().get(fo.storage_key)
    except FileNotFoundError as exc:  # the row exists but the file is gone (lost volume): same as no logo
        log.error("store logo file %s is missing for store %s", fo.storage_key, store.id)
        raise NotFound("لوگو") from exc
    return Response(content=data, media_type=fo.content_type, headers=headers)


# ----------------------------------------------------------------------------------------------------------- monogram fallback
_MONOGRAM_PALETTE = ("#f5c451", "#10233f")  # background, glyph: the storefront's own accent on its navy


def monogram_svg(name: str) -> str:
    """A tiny SVG with the first letter of the store's name: the favicon of a store that has no logo (what the header badge shows).

    The only variable part is one character, XML-escaped; the document has no script, link or external reference.
    """
    letter = html.escape((name.strip()[:1] or "•").upper(), quote=True)
    bg, fg = _MONOGRAM_PALETTE
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        f'<rect width="64" height="64" rx="16" fill="{bg}"/>'
        f'<text x="32" y="44" font-family="system-ui,sans-serif" font-size="34" font-weight="700" text-anchor="middle" fill="{fg}">{letter}</text>'
        "</svg>"
    )


def monogram_response(name: str) -> Response:
    return Response(
        content=monogram_svg(name),
        media_type="image/svg+xml",
        headers={
            "Cache-Control": REVALIDATE,
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )
