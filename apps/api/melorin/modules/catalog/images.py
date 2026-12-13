"""Product pictures: one picture per product (``product_images``), its WebP renditions in ``file_objects``.

The admin uploads one image; ``core.imaging`` validates it and produces a ``card`` rendition (store grid, lists) and a
``full`` one (high-density screens). Only the renditions are stored - never the upload itself. They are public marketing
content (the storefront shows them to anonymous visitors), so unlike receipts and ticket images they are served without a
login, from a URL that carries the picture's version and can therefore be cached for a year.

Every change locks the product row first, writes new files before the rows point at them, and deletes replaced files only
after the commit: a failure at any step leaves the product with a complete picture and no stray file.
"""

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Iterable
from typing import cast

from fastapi import UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from melorin.core import audit, imaging
from melorin.core.config import get_settings
from melorin.core.errors import AppError, NotFound
from melorin.core.storage import get_storage
from melorin.kernel.models.catalog import Product, ProductImage
from melorin.kernel.models.system import FileObject
from melorin.modules.catalog.schemas import ImageFit, ProductImageFraming, ProductImageOut

log = logging.getLogger("melorin.catalog.images")

PURPOSE = "product_image"
IMMUTABLE = "public, max-age=31536000, immutable"  # the URL contains the version: a new picture is a new URL
REVALIDATE = "public, max-age=300"  # a request without (or with an outdated) version


def image_url(product_id: uuid.UUID, version: str, variant: str = "card") -> str:
    """Public path of one rendition of a product's picture."""
    return f"/api/v1/products/{product_id}/image/{variant}?v={version}"


def image_out(img: ProductImage) -> ProductImageOut:
    return ProductImageOut(
        version=img.version,
        url=image_url(img.product_id, img.version, "card"),
        full_url=image_url(img.product_id, img.version, "full"),
        url_width=img.card_width,
        width=img.width,
        height=img.height,
        fit=cast(ImageFit, img.fit),  # the table's CHECK constraint allows nothing else
        focus_x=img.focus_x,
        focus_y=img.focus_y,
    )


async def images_for(session: AsyncSession, product_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, ProductImageOut]:
    """The pictures of any number of products in one query; products without one are absent from the result."""
    ids = set(product_ids)
    if not ids:
        return {}
    rows = await session.scalars(select(ProductImage).where(ProductImage.product_id.in_(ids)))
    return {r.product_id: image_out(r) for r in rows}


async def read_upload(file: UploadFile) -> bytes:
    """Read at most ``max_upload_bytes``; a bigger body is refused without buffering the rest of it."""
    limit = get_settings().max_upload_bytes
    buf = bytearray()
    while chunk := await file.read(1024 * 1024):
        buf.extend(chunk)
        if len(buf) > limit:
            raise AppError("FILE_TOO_LARGE", f"حجم تصویر زیاد است (حداکثر {limit // (1024 * 1024)} مگابایت).", 413)
    return bytes(buf)


async def _locked(session: AsyncSession, product_id: uuid.UUID) -> Product:
    """The product row, locked for the rest of the transaction so two admins cannot change its picture at once."""
    q = select(Product).where(Product.id == product_id).with_for_update().execution_options(populate_existing=True)
    p = await session.scalar(q)
    if p is None:
        raise NotFound("محصول")
    return p


async def _current(session: AsyncSession, product_id: uuid.UUID) -> ProductImage | None:
    q = select(ProductImage).where(ProductImage.product_id == product_id).execution_options(populate_existing=True)
    return await session.scalar(q)


async def detach(session: AsyncSession, product_id: uuid.UUID) -> list[str]:
    """Delete a product's picture rows inside the caller's transaction.

    Returns the storage keys of the dropped renditions (empty when there was no picture): the caller deletes them with
    ``delete_keys`` once the transaction has committed, so a rollback never leaves a product pointing at a deleted file.
    """
    img = await _current(session, product_id)
    if img is None:
        return []
    ids = [img.card_file_id, img.full_file_id]
    await session.delete(img)
    await session.flush()  # the picture row goes before the file rows it points at
    rows = (await session.scalars(select(FileObject).where(FileObject.id.in_(ids)))).all()
    keys = [fo.storage_key for fo in rows]
    for fo in rows:
        await session.delete(fo)
    await session.flush()
    return keys


async def delete_keys(keys: list[str]) -> None:
    """Remove stored files after the database commit. A failure leaves an unreferenced file, never a broken product."""
    storage = get_storage()
    for key in keys:
        try:
            await storage.delete(key)
        except Exception:  # noqa: BLE001 - best effort: the row is already gone
            log.warning("product image file %s could not be deleted", key, exc_info=True)


async def set_image(
    session: AsyncSession, product_id: uuid.UUID, *, admin_id: uuid.UUID, file: UploadFile, fit: ImageFit, focus_x: int, focus_y: int
) -> Product:
    """Set or replace a product's picture. The upload is fully validated before anything is stored.

    The framing belongs to the picture: a replacement takes the framing sent with it, never the previous picture's.
    """
    data = await read_upload(file)
    processed = await asyncio.to_thread(imaging.process_image, data)  # CPU-bound: keep the event loop free
    storage = get_storage()
    new_keys: list[str] = []
    try:
        p = await _locked(session, product_id)
        rows: dict[str, FileObject] = {}
        for variant, blob in processed.variants.items():
            key = await storage.put(blob, imaging.OUTPUT_TYPE)
            new_keys.append(key)
            rows[variant] = FileObject(
                owner_user_id=admin_id,
                store_id=None,
                purpose=PURPOSE,
                storage_key=key,
                content_type=imaging.OUTPUT_TYPE,
                size=len(blob),
                sha256=hashlib.sha256(blob).hexdigest(),
            )
        old_keys = await detach(session, product_id)
        session.add_all(rows.values())
        await session.flush()
        session.add(
            ProductImage(
                product_id=p.id,
                card_file_id=rows["card"].id,
                full_file_id=rows["full"].id,
                version=processed.version,
                card_width=processed.sizes["card"][0],
                width=processed.sizes["full"][0],
                height=processed.sizes["full"][1],
                fit=fit,
                focus_x=focus_x,
                focus_y=focus_y,
            )
        )
        audit.record(
            session,
            "product.image_replaced" if old_keys else "product.image_set",
            actor_id=admin_id,
            actor_type="admin",
            entity_type="product",
            entity_id=p.id,
            data={
                "version": processed.version,
                "source_format": processed.source_format,
                "width": processed.width,
                "height": processed.height,
                "fit": fit,
                "focus": [focus_x, focus_y],
            },
        )
        await session.commit()
    except Exception:
        await session.rollback()
        await delete_keys(new_keys)  # nothing references them
        raise
    await delete_keys(old_keys)
    return p


async def set_framing(session: AsyncSession, product_id: uuid.UUID, *, admin_id: uuid.UUID, framing: ProductImageFraming) -> Product:
    """Change how the store shows the current picture, without uploading it again. 404 when the product has none."""
    p = await _locked(session, product_id)
    img = await _current(session, product_id)
    if img is None:
        raise NotFound("تصویر")
    changes = {k: v for k, v in framing.model_dump(exclude_none=True).items() if getattr(img, k) != v}
    if changes:
        before = {k: getattr(img, k) for k in changes}
        for k, v in changes.items():
            setattr(img, k, v)
        audit.record(
            session,
            "product.image_framed",
            actor_id=admin_id,
            actor_type="admin",
            entity_type="product",
            entity_id=p.id,
            data={"before": before, "after": changes},
        )
    await session.commit()  # also releases the row lock when nothing changed
    return p


async def clear_image(session: AsyncSession, product_id: uuid.UUID, *, admin_id: uuid.UUID) -> Product:
    """Remove a product's picture. A product without one is not an error: the call is idempotent."""
    p = await _locked(session, product_id)
    old_keys = await detach(session, product_id)
    if old_keys:
        audit.record(session, "product.image_removed", actor_id=admin_id, actor_type="admin", entity_type="product", entity_id=p.id)
    await session.commit()
    await delete_keys(old_keys)
    return p


async def image_response(
    session: AsyncSession, product_id: uuid.UUID, variant: str, *, version: str | None, if_none_match: str | None
) -> Response:
    """Serve one rendition. 404 for an unknown product, a product without a picture or an unknown rendition."""
    img = await session.scalar(select(ProductImage).where(ProductImage.product_id == product_id))
    file_id = {"card": img.card_file_id, "full": img.full_file_id}.get(variant) if img else None
    fo = await session.get(FileObject, file_id) if file_id else None
    if img is None or fo is None:
        raise NotFound("تصویر")
    etag = f'"{img.version}-{variant}"'
    headers = {
        "ETag": etag,
        "Cache-Control": IMMUTABLE if version == img.version else REVALIDATE,
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
    }
    if if_none_match and etag in {t.strip().removeprefix("W/") for t in if_none_match.split(",")}:
        return Response(status_code=304, headers=headers)
    try:
        data = await get_storage().get(fo.storage_key)
    except FileNotFoundError as exc:  # the row exists but the file is gone (lost volume): same as no picture
        log.error("product image file %s is missing for product %s", fo.storage_key, product_id)
        raise NotFound("تصویر") from exc
    return Response(content=data, media_type=fo.content_type, headers=headers)
