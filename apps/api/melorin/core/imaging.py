"""Picture processing for product images (Pillow): decode, validate, strip metadata, resize, re-encode to WebP.

Bytes in, bytes out - no database, no storage, no request objects. Everything a customer's browser will ever receive is
produced here, never the uploaded file itself: the upload is fully decoded (a file that only *starts* like a PNG is
refused), EXIF/ICC/XMP and any trailing bytes are dropped by re-encoding, the orientation flag is applied before it is
dropped, an embedded colour profile (phones shoot Display-P3) is converted to sRGB before it is dropped, and the pixel
count is bounded so a tiny file that decodes to gigabytes cannot exhaust memory.

Memory matters here: the API container is capped at 768 MiB for two workers, and a 5 MB upload may describe tens of
millions of pixels. A JPEG is therefore decoded at a reduced scale (``Image.draft``) and every picture is shrunk to the
largest rendition *before* the orientation and colour steps, so those never touch more than a few megapixels. PNG and WebP
cannot be decoded at a reduced scale, so they get a tighter pixel limit.

``process_image`` is CPU-bound; async callers run it with ``asyncio.to_thread``.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

from melorin.core.errors import AppError

# Formats a store admin may upload (what a phone or a design tool exports). Pillow's detected format decides, not the
# file name or the declared content type.
ACCEPTED_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})

# width * height of the *upload*. A JPEG in RGB/grayscale is decoded at 1/2, 1/4 or 1/8 scale, so a 50 MP phone photo costs
# little; everything else is decoded in full (4 bytes a pixel), so it is bounded to what a worker can hold with headroom.
MAX_PIXELS = 40_000_000  # a 6000x6000 photo is 36 MP
MAX_PIXELS_FULL_DECODE = 16_000_000  # PNG, WebP, CMYK JPEG: 4000x4000, about 64 MiB decoded
MIN_SIDE = 200  # px; smaller than this looks blurry on a store card

# Output renditions: name -> longest side in px. Images are only ever shrunk, never enlarged.
VARIANTS: dict[str, int] = {"card": 800, "full": 1600}
OUTPUT_TYPE = "image/webp"
WEBP_QUALITY = 82
WEBP_METHOD = 4  # 0 fast .. 6 slow/small; 4 is the library default trade-off

_ORIENTATION = 0x0112  # EXIF tag; values 5-8 swap width and height
_SRGB = ImageCms.createProfile("sRGB")


@dataclass(frozen=True)
class ProcessedImage:
    variants: dict[str, bytes]  # rendition name -> WebP bytes
    sizes: dict[str, tuple[int, int]]  # rendition name -> real (width, height) in px
    width: int  # of the oriented source, before shrinking
    height: int
    source_format: str  # JPEG | PNG | WEBP
    version: str  # first 16 hex chars of the sha256 of the "full" rendition: changes whenever the picture changes


def _reject(code: str, message: str, status: int = 422) -> AppError:
    return AppError(code, message, status)


def _unreadable() -> AppError:
    return _reject("IMAGE_UNREADABLE", "فایل، تصویر معتبری نیست یا خراب است.")


def _decodes_at_reduced_scale(im: Image.Image) -> bool:
    return im.format == "JPEG" and im.mode in ("RGB", "L")


def _open(data: bytes) -> Image.Image:
    """Open without decoding pixels yet and refuse everything that is not an accepted, bounded picture."""
    try:
        im = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as exc:
        raise _reject("IMAGE_TOO_BIG", "ابعاد تصویر بیش از حد بزرگ است.", 413) from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise _unreadable() from exc
    if im.format not in ACCEPTED_FORMATS:
        raise _reject("IMAGE_FORMAT", "فقط تصویر JPG، PNG یا WebP مجاز است.", 415)
    limit = MAX_PIXELS if _decodes_at_reduced_scale(im) else min(MAX_PIXELS, MAX_PIXELS_FULL_DECODE)
    width, height = im.size
    if width * height > limit:
        raise _reject("IMAGE_TOO_BIG", f"ابعاد تصویر بیش از حد بزرگ است (حداکثر {limit // 1_000_000} مگاپیکسل).", 413)
    return im


def _to_srgb(im: Image.Image) -> Image.Image:
    """Convert the embedded ICC profile (if any) to sRGB, the colour space a browser assumes for an untagged picture.

    Dropping the profile without converting turns a Display-P3 photo (every recent phone) visibly dull. A broken or
    unusable profile never rejects a good picture: the pixel values are kept as they are.
    """
    icc = im.info.get("icc_profile")
    if not icc or im.mode not in ("RGB", "RGBA", "CMYK"):
        return im
    try:
        profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        if im.mode != "CMYK" and "srgb" in ImageCms.getProfileDescription(profile).lower():
            return im  # already sRGB: nothing to convert
        alpha = im.getchannel("A") if im.mode == "RGBA" else None
        base = im.convert("RGB") if alpha is not None else im
        converted = ImageCms.profileToProfile(base, profile, _SRGB, outputMode="RGB")
        if converted is None:
            return im
        if alpha is not None:
            converted.putalpha(alpha)
        return converted
    except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
        return im


def _decode(im: Image.Image) -> Image.Image:
    """Decode the first frame (a truncated or corrupt file fails here) and return it at most ``max(VARIANTS.values())`` px.

    The shrink comes first, so the orientation and colour steps below only ever see a small picture.
    """
    longest = max(VARIANTS.values())
    try:
        if _decodes_at_reduced_scale(im):
            im.draft("RGB" if im.mode == "RGB" else "L", (longest, longest))  # decoder scale 1/1, 1/2, 1/4 or 1/8, never below the size
        im.seek(0)  # animated PNG/WebP: the first frame is the picture
        im.load()
        has_alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
        if im.mode in ("P", "PA", "1"):  # the resampler would use nearest-neighbour on a palette
            im = im.convert("RGBA" if has_alpha else "RGB")
        im.thumbnail((longest, longest), Image.Resampling.LANCZOS)  # in place; shrinks only, keeps the aspect ratio
        im = ImageOps.exif_transpose(im)  # a phone photo stores "rotate me" in EXIF; bake it in before EXIF is dropped
        im = _to_srgb(im)
        return im.convert("RGBA" if has_alpha else "RGB")
    except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError) as exc:
        raise _unreadable() from exc


def _encode(im: Image.Image, longest_side: int) -> tuple[bytes, tuple[int, int]]:
    out = im.copy()
    out.thumbnail((longest_side, longest_side), Image.Resampling.LANCZOS)  # shrinks only, keeps the aspect ratio
    buf = io.BytesIO()
    # No exif / icc_profile / xmp arguments: nothing from the upload (GPS position, camera serial...) survives.
    out.save(buf, format="WEBP", quality=WEBP_QUALITY, method=WEBP_METHOD)
    return buf.getvalue(), out.size


def process_image(data: bytes) -> ProcessedImage:
    """Validate an uploaded picture and build its WebP renditions. Raises ``AppError`` with a Persian message for any rejection."""
    if not data:
        raise _reject("EMPTY_FILE", "فایل خالی است.")
    im = _open(data)
    source_format = str(im.format)
    width, height = im.size  # of the upload: a reduced-scale JPEG decode must not make a big photo look small
    if min(width, height) < MIN_SIDE:
        raise _reject("IMAGE_TOO_SMALL", f"تصویر خیلی کوچک است؛ هر ضلع باید دست‌کم {MIN_SIDE} پیکسل باشد.")
    try:
        if im.getexif().get(_ORIENTATION, 1) in (5, 6, 7, 8):
            width, height = height, width
    except (OSError, ValueError, SyntaxError, TypeError):
        pass  # unreadable metadata is dropped anyway; the decode below decides whether the picture itself is usable
    decoded = _decode(im)
    encoded = {name: _encode(decoded, side) for name, side in VARIANTS.items()}
    variants = {name: blob for name, (blob, _) in encoded.items()}
    sizes = {name: size for name, (_, size) in encoded.items()}
    version = hashlib.sha256(variants["full"]).hexdigest()[:16]
    return ProcessedImage(variants=variants, sizes=sizes, width=width, height=height, source_format=source_format, version=version)
