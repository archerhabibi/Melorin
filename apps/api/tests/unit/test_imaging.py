"""Product picture processing: what is accepted, what is refused, and what survives into the stored renditions."""

import io

import pytest
from PIL import Image, ImageCms

from melorin.core import imaging
from melorin.core.errors import AppError


def _encode(size=(1000, 700), fmt="PNG", mode="RGB", color=(200, 30, 30), **save):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format=fmt, **save)
    return buf.getvalue()


def _decode(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


@pytest.mark.parametrize("fmt, name", [("PNG", "PNG"), ("JPEG", "JPEG"), ("WEBP", "WEBP")])
def test_accepts_the_three_formats_and_outputs_webp(fmt, name):
    out = imaging.process_image(_encode(fmt=fmt))
    assert out.source_format == name
    assert set(out.variants) == {"card", "full"}
    for data in out.variants.values():
        assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"  # always re-encoded, never the upload itself


def test_never_enlarges_and_keeps_the_aspect_ratio():
    out = imaging.process_image(_encode(size=(1000, 700)))
    card, full = _decode(out.variants["card"]), _decode(out.variants["full"])
    assert full.size == (1000, 700)  # below the 1600 limit: untouched size
    assert card.size == (800, 560)  # longest side 800
    assert (out.width, out.height) == (1000, 700)


def test_large_pictures_are_shrunk_to_the_variant_limits():
    out = imaging.process_image(_encode(size=(3200, 1600)))
    assert _decode(out.variants["full"]).size == (1600, 800)
    assert _decode(out.variants["card"]).size == (800, 400)


def test_exif_orientation_is_applied_then_all_metadata_is_dropped():
    src = Image.new("RGB", (600, 300), (10, 120, 200))
    exif = Image.Exif()
    exif[0x0112] = 6  # "rotate 90 degrees clockwise to display"
    exif[0x010F] = "SecretCameraMaker"
    buf = io.BytesIO()
    src.save(buf, format="JPEG", exif=exif)
    assert b"SecretCameraMaker" in buf.getvalue()
    out = imaging.process_image(buf.getvalue())
    full = _decode(out.variants["full"])
    assert full.size == (300, 600)  # orientation baked into the pixels
    assert not full.getexif()
    assert all(b"SecretCameraMaker" not in data and b"EXIF" not in data for data in out.variants.values())


def test_transparency_survives_and_opaque_pictures_stay_rgb():
    assert _decode(imaging.process_image(_encode(mode="RGBA", color=(1, 2, 3, 0))).variants["full"]).mode == "RGBA"
    assert _decode(imaging.process_image(_encode(mode="RGB")).variants["full"]).mode == "RGB"


def test_palette_and_cmyk_inputs_are_normalised():
    palette = Image.new("P", (400, 400))
    buf = io.BytesIO()
    palette.save(buf, format="PNG")
    assert _decode(imaging.process_image(buf.getvalue()).variants["full"]).mode == "RGB"
    cmyk = io.BytesIO()
    Image.new("CMYK", (400, 400), (0, 0, 0, 0)).save(cmyk, format="JPEG")
    assert _decode(imaging.process_image(cmyk.getvalue()).variants["full"]).mode == "RGB"


def test_animated_input_uses_the_first_frame():
    frames = [Image.new("RGB", (400, 300), c) for c in ((255, 0, 0), (0, 255, 0))]
    buf = io.BytesIO()
    frames[0].save(buf, format="WEBP", save_all=True, append_images=frames[1:], duration=100, lossless=True)
    full = _decode(imaging.process_image(buf.getvalue()).variants["full"]).convert("RGB")
    r, g, b = full.getpixel((10, 10))
    assert r > 200 and g < 60 and b < 60


def test_version_changes_with_the_picture_and_is_stable_for_the_same_one():
    a, b = _encode(color=(200, 30, 30)), _encode(color=(30, 30, 200))
    assert imaging.process_image(a).version == imaging.process_image(a).version
    assert imaging.process_image(a).version != imaging.process_image(b).version
    assert len(imaging.process_image(a).version) == 16


@pytest.mark.parametrize(
    "data, code, status",
    [
        (b"", "EMPTY_FILE", 422),
        (b"this is not a picture at all", "IMAGE_UNREADABLE", 422),
        (b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n", "IMAGE_UNREADABLE", 422),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "IMAGE_UNREADABLE", 422),  # right signature, no picture behind it
    ],
)
def test_refuses_what_is_not_a_picture(data, code, status):
    with pytest.raises(AppError) as err:
        imaging.process_image(data)
    assert (err.value.code, err.value.status) == (code, status)


def test_refuses_a_truncated_file_that_only_starts_like_a_picture():
    whole = _encode(size=(900, 900), fmt="PNG")
    with pytest.raises(AppError) as err:
        imaging.process_image(whole[: len(whole) // 2])
    assert err.value.code == "IMAGE_UNREADABLE"


@pytest.mark.parametrize("fmt", ["GIF", "BMP", "TIFF"])
def test_refuses_other_picture_formats(fmt):
    with pytest.raises(AppError) as err:
        imaging.process_image(_encode(fmt=fmt, size=(300, 300)))
    assert (err.value.code, err.value.status) == ("IMAGE_FORMAT", 415)


def test_refuses_pictures_that_are_too_small():
    with pytest.raises(AppError) as err:
        imaging.process_image(_encode(size=(199, 600)))
    assert err.value.code == "IMAGE_TOO_SMALL"
    imaging.process_image(_encode(size=(200, 200)))  # exactly the minimum is fine


def test_refuses_pixel_bombs_before_decoding(monkeypatch):
    monkeypatch.setattr(imaging, "MAX_PIXELS", 250_000)
    with pytest.raises(AppError) as err:
        imaging.process_image(_encode(size=(600, 600)))  # 360 000 px > 250 000
    assert (err.value.code, err.value.status) == ("IMAGE_TOO_BIG", 413)


# ---- colour profiles ---------------------------------------------------------------------------------------------------
# Pillow cannot build a Display-P3 profile, so these tests hand the pipeline a valid profile whose description is not sRGB and
# watch what it does with it; lcms itself is Pillow's.


def _profile_bytes() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _p3_stub(monkeypatch):
    """Pretend the embedded profile is not sRGB and make the 'conversion' visible: it swaps red and blue."""
    calls = []
    monkeypatch.setattr(imaging.ImageCms, "getProfileDescription", lambda _profile: "Display P3")

    def convert(im, _src, _dst, outputMode):  # noqa: N803 - Pillow's keyword
        calls.append((im.mode, outputMode))
        r, g, b = im.split()
        return Image.merge("RGB", (b, g, r))

    monkeypatch.setattr(imaging.ImageCms, "profileToProfile", convert)
    return calls


def test_a_non_srgb_profile_is_converted_to_srgb_before_it_is_dropped(monkeypatch):
    calls = _p3_stub(monkeypatch)
    buf = io.BytesIO()
    Image.new("RGB", (600, 400), (200, 30, 30)).save(buf, format="JPEG", icc_profile=_profile_bytes())
    out = imaging.process_image(buf.getvalue())
    assert calls == [("RGB", "RGB")]
    full = _decode(out.variants["full"])
    assert "icc_profile" not in full.info
    r, g, b = full.getpixel((10, 10))
    assert b > 150 and r < 80  # the converted pixels are what is stored


def test_the_conversion_keeps_transparency(monkeypatch):
    calls = _p3_stub(monkeypatch)
    buf = io.BytesIO()
    Image.new("RGBA", (500, 500), (200, 30, 30, 0)).save(buf, format="PNG", icc_profile=_profile_bytes())
    full = _decode(imaging.process_image(buf.getvalue()).variants["full"])
    assert calls == [("RGB", "RGB")]  # only the colour bands go through lcms
    assert full.mode == "RGBA" and full.getpixel((10, 10))[3] == 0


def test_a_picture_that_is_already_srgb_is_not_converted(monkeypatch):
    calls = []
    monkeypatch.setattr(imaging.ImageCms, "profileToProfile", lambda *a, **k: calls.append(a))
    buf = io.BytesIO()
    Image.new("RGB", (600, 400), (200, 30, 30)).save(buf, format="JPEG", icc_profile=_profile_bytes())
    imaging.process_image(buf.getvalue())
    assert calls == []  # createProfile("sRGB") describes itself as sRGB


def test_an_unusable_profile_never_rejects_the_picture():
    buf = io.BytesIO()
    Image.new("RGB", (600, 400), (200, 30, 30)).save(buf, format="JPEG", icc_profile=b"definitely not an icc profile")
    out = imaging.process_image(buf.getvalue())
    assert _decode(out.variants["full"]).size == (600, 400)


# ---- size and memory ---------------------------------------------------------------------------------------------------


def test_a_big_jpeg_is_decoded_small_but_still_reported_with_its_real_size():
    out = imaging.process_image(_encode(size=(6000, 4000), fmt="JPEG"))
    assert (out.width, out.height) == (6000, 4000)  # the upload's size, not the reduced decode's
    assert _decode(out.variants["full"]).size == (1600, 1067)


def test_the_reported_size_follows_the_camera_orientation():
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 8
    Image.new("RGB", (900, 500), (10, 120, 200)).save(buf, format="JPEG", exif=exif)
    out = imaging.process_image(buf.getvalue())
    assert (out.width, out.height) == (500, 900)


def test_png_and_webp_have_a_tighter_pixel_limit_than_jpeg_because_they_cannot_be_decoded_small():
    over = (4100, 4100)  # 16.8 MP: above the 16 MP full-decode limit, far below the 40 MP JPEG one
    for fmt in ("PNG", "WEBP"):
        with pytest.raises(AppError) as err:
            imaging.process_image(_encode(size=over, fmt=fmt, mode="L", color=90))
        assert (err.value.code, err.value.status) == ("IMAGE_TOO_BIG", 413), fmt
    assert imaging.process_image(_encode(size=over, fmt="JPEG", mode="L", color=90)).width == 4100


def test_a_cmyk_jpeg_cannot_be_decoded_small_so_it_gets_the_tighter_limit_too():
    buf = io.BytesIO()
    Image.new("CMYK", (4100, 4100), (0, 0, 0, 0)).save(buf, format="JPEG")
    with pytest.raises(AppError) as err:
        imaging.process_image(buf.getvalue())
    assert err.value.code == "IMAGE_TOO_BIG"
