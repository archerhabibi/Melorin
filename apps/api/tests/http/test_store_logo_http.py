"""Store logos over HTTP: the platform admin manages the main store's logo, each reseller manages their own, nobody reaches another's.

Everything runs through the real app. Stored files go to a throw-away directory so the tests can prove what is on disk: five PNG
renditions per logo, none left behind by a replacement, a removal or a refused upload, and never the upload itself.
"""

from __future__ import annotations

import io
import types

import pytest
from PIL import Image
from sqlalchemy import func, select

from _db import make_store
from _http import PASSWORD, add_user, api_client, totp_now
from melorin.core import storage
from melorin.kernel.models.stores import ResellerProfile, Store, StoreLogo
from melorin.kernel.models.system import AuditEvent, FileObject

AUTH = "/api/v1/auth"
V1 = "/api/v1"
ADMIN = "/api/v1/admin"
SIZES = (32, 64, 128, 180, 512)


def _err(r):
    body = r.json()
    return body.get("error", body).get("code") if isinstance(body, dict) else None


def _png(size=(600, 300), color=(220, 40, 40, 255), fmt="PNG") -> bytes:
    buf = io.BytesIO()
    mode = "RGBA" if fmt == "PNG" else "RGB"
    Image.new(mode, size, color if mode == "RGBA" else color[:3]).save(buf, format=fmt)
    return buf.getvalue()


def _upload(data: bytes, name="logo.png", ctype="image/png"):
    return {"file": (name, data, ctype)}


def _files(root) -> list:
    return [p for p in root.rglob("*") if p.is_file()]


async def _audit(maker, action) -> int:
    async with maker() as s:
        return len((await s.scalars(select(AuditEvent).where(AuditEvent.action == action))).all())


async def _logo_rows(maker) -> int:
    async with maker() as s:
        return await s.scalar(select(func.count()).select_from(StoreLogo))


@pytest.fixture
def disk(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "_storage", storage.LocalStorage(str(tmp_path)))
    return tmp_path


async def _admin(c, maker, *, email="root@example.com"):
    await add_user(maker, email=email, admin=True, totp=True)
    r = await c.post(f"{AUTH}/password/login", json={"email": email, "password": PASSWORD, "totp_code": totp_now()})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _world(c, maker):
    """Owner A + reseller store A, owner B + reseller store B, one stranger; each with a main-store hub session (like the real panel)."""
    owner_a = await add_user(maker, email="a@example.com")
    owner_b = await add_user(maker, email="b@example.com")
    await add_user(maker, email="stranger@example.com")
    async with maker() as s:
        store_a = await make_store(s, kind="reseller", owner=owner_a, slug="shop-a")
        store_b = await make_store(s, kind="reseller", owner=owner_b, slug="shop-b")
        store_a.name, store_a.domain = "Alpha", "alpha.example.com"
        store_b.name, store_b.domain = "Beta", "beta.example.com"
        for st, owner in ((store_a, owner_a), (store_b, owner_b)):
            s.add(ResellerProfile(store_id=st.id, user_id=owner.id, debt_limit=5000, api_enabled=False, sales_enabled=True))
        await s.commit()
    headers = {}
    for who in ("a", "b", "stranger"):
        r = await c.post(f"{AUTH}/password/login", json={"email": f"{who}@example.com", "password": PASSWORD})
        assert r.status_code == 200, r.text
        headers[who] = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return types.SimpleNamespace(a=store_a, b=store_b, h=headers)


def _panel(store) -> str:
    return f"{V1}/stores/{store.id}/reseller/logo"


# --- the platform admin: main store ---------------------------------------------------------------------------------------


async def test_admin_sets_the_main_store_logo_and_it_is_served_publicly_as_png(disk):
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        assert (await c.get(f"{ADMIN}/stores/main/logo", headers=h)).json() == {"logo": None}
        r = await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png()), headers=h)
        assert r.status_code == 200, r.text
        logo = r.json()["logo"]
        assert len(logo["version"]) == 16 and logo["fit"] == "contain" and logo["has_alpha"] is True
        assert (logo["width"], logo["height"], logo["source_format"]) == (600, 300, "PNG")
        v = logo["version"]
        assert logo["favicon_url"] == f"/api/v1/stores/{main.id}/logo/32?v={v}"
        assert logo["large_url"] == f"/api/v1/stores/{main.id}/logo/512?v={v}"
        assert len(_files(disk)) == 5  # five renditions; the upload itself is never kept
        for edge in SIZES:
            g = await c.get(f"{V1}/stores/{main.id}/logo/{edge}?v={v}")  # anonymous
            assert g.status_code == 200 and g.headers["content-type"] == "image/png"
            assert "immutable" in g.headers["cache-control"] and g.headers["x-content-type-options"] == "nosniff"
            assert Image.open(io.BytesIO(g.content)).size == (edge, edge)
        # the public store answer carries the logo, so the site needs no second request to know it
        public = (await c.get(f"{V1}/stores/main")).json()
        assert public["logo"]["version"] == v and public["logo"]["url"] == f"/api/v1/stores/{main.id}/logo/64?v={v}"
        assert await _audit(maker, "store.logo_set") == 1


async def test_a_wrong_or_missing_version_is_revalidated_and_an_etag_gives_304(disk):
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        v = (await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png()), headers=h)).json()["logo"]["version"]
        stale = await c.get(f"{V1}/stores/{main.id}/logo/64?v=0000000000000000")
        assert stale.status_code == 200 and "immutable" not in stale.headers["cache-control"]
        again = await c.get(f"{V1}/stores/{main.id}/logo/64?v={v}", headers={"If-None-Match": stale.headers["etag"]})
        assert again.status_code == 304 and not again.content


async def test_replacing_and_removing_leave_no_stray_file_and_remove_the_public_logo(disk):
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        first = (await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png(color=(10, 200, 10, 255))), headers=h)).json()["logo"]
        second = (
            await c.put(
                f"{ADMIN}/stores/main/logo",
                files=_upload(
                    _png(color=(10, 10, 200, 255)),
                ),
                headers=h,
            )
        ).json()["logo"]
        assert first["version"] != second["version"]
        assert len(_files(disk)) == 5 and await _logo_rows(maker) == 1  # the replaced renditions are gone
        assert (await c.get(f"{V1}/stores/{main.id}/logo/64?v={first['version']}")).headers["etag"].startswith(f'"{second["version"]}')
        assert await _audit(maker, "store.logo_replaced") == 1

        gone = await c.delete(f"{ADMIN}/stores/main/logo", headers=h)
        assert gone.status_code == 200 and gone.json() == {"logo": None}
        assert _files(disk) == [] and await _logo_rows(maker) == 0
        assert (await c.get(f"{V1}/stores/{main.id}/logo/64")).status_code == 404
        assert (await c.get(f"{V1}/stores/main")).json()["logo"] is None
        assert (await c.delete(f"{ADMIN}/stores/main/logo", headers=h)).status_code == 200  # idempotent
        assert await _audit(maker, "store.logo_removed") == 1  # ... and only the real removal is audited
        async with maker() as s:
            assert (await s.get(Store, main.id)).logo_version is None
            assert await s.scalar(select(func.count()).select_from(FileObject).where(FileObject.purpose == "store_logo")) == 0


@pytest.mark.parametrize(
    ("data", "name", "ctype", "status", "code"),
    [
        (
            b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            "a.svg",
            "image/svg+xml",
            415,
            "LOGO_SVG_UNSUPPORTED",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"/>',
            "a.png",
            "image/png",
            415,
            "LOGO_SVG_UNSUPPORTED",
        ),  # the name and type do not decide
        (b"", "a.png", "image/png", None, "EMPTY_FILE"),
        (b"\x89PNG\r\n\x1a\nthis is not really a picture", "a.png", "image/png", None, "IMAGE_UNREADABLE"),
        (b"<html><script>alert(1)</script></html>", "a.png", "image/png", None, "IMAGE_UNREADABLE"),
        (b"\x00" * (5 * 1024 * 1024 + 1), "a.png", "image/png", 413, "FILE_TOO_LARGE"),
        (_png((64, 64)), "tiny.png", "image/png", None, "IMAGE_TOO_SMALL"),
    ],
)
async def test_a_bad_upload_is_refused_and_nothing_is_stored(disk, data, name, ctype, status, code):
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        r = await c.put(f"{ADMIN}/stores/main/logo", files=_upload(data, name, ctype), headers=h)
        assert r.status_code == (status or r.status_code) and r.status_code >= 400, r.text
        assert _err(r) == code
        assert _files(disk) == [] and await _logo_rows(maker) == 0
        assert (await c.get(f"{V1}/stores/main")).json()["logo"] is None


async def test_a_refused_replacement_keeps_the_current_logo(disk):
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        v = (await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png()), headers=h)).json()["logo"]["version"]
        bad = await c.put(f"{ADMIN}/stores/main/logo", files=_upload(b"<svg/>", "x.svg", "image/svg+xml"), headers=h)
        assert bad.status_code == 415
        assert (await c.get(f"{ADMIN}/stores/main/logo", headers=h)).json()["logo"]["version"] == v
        assert len(_files(disk)) == 5


async def test_the_fit_is_validated_and_cover_fills_the_square(disk):
    async with api_client() as (c, maker, main):
        h = await _admin(c, maker)
        bad = await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png()), data={"fit": "stretch"}, headers=h)
        assert bad.status_code == 422 and _files(disk) == []
        r = await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png((800, 400), (0, 0, 255, 255))), data={"fit": "cover"}, headers=h)
        assert r.json()["logo"]["fit"] == "cover" and r.json()["logo"]["has_alpha"] is False  # cropped, no transparent bars
        im = Image.open(io.BytesIO((await c.get(f"{V1}/stores/{main.id}/logo/512")).content)).convert("RGBA")
        assert im.getpixel((0, 256))[3] == 255 and im.getpixel((511, 256))[3] == 255
        r = await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png((800, 400), (0, 0, 255, 255))), data={"fit": "contain"}, headers=h)
        assert r.json()["logo"]["has_alpha"] is True  # letter-boxed on a transparent square


async def test_the_admin_logo_routes_are_closed_to_anonymous_and_customers(disk):
    async with api_client() as (c, maker, main):
        w = await _world(c, maker)
        for method in ("GET", "PUT", "DELETE"):
            kwargs = {"files": _upload(_png())} if method == "PUT" else {}
            assert (await c.request(method, f"{ADMIN}/stores/main/logo", **kwargs)).status_code == 401
            for who in ("a", "stranger"):
                r = await c.request(method, f"{ADMIN}/stores/main/logo", headers=w.h[who], **kwargs)
                assert r.status_code == 403, (method, who, r.status_code)
        assert _files(disk) == []


# --- resellers: own logo only ---------------------------------------------------------------------------------------------


async def test_a_reseller_manages_only_their_own_logo_and_the_other_store_never_sees_it(disk):
    async with api_client() as (c, maker, main):
        w = await _world(c, maker)
        assert (await c.get(_panel(w.a), headers=w.h["a"])).json() == {"logo": None}
        r = await c.put(_panel(w.a), files=_upload(_png()), headers=w.h["a"])
        assert r.status_code == 200, r.text
        v = r.json()["logo"]["version"]
        assert r.json()["logo"]["favicon_url"] == f"/api/v1/stores/{w.a.id}/logo/32?v={v}"
        assert len(_files(disk)) == 5

        # store A's public answer has it; store B and the main store do not
        assert (await c.get(f"{V1}/stores/by-slug/shop-a")).json()["logo"]["version"] == v
        assert (await c.get(f"{V1}/stores/by-slug/shop-b")).json()["logo"] is None
        assert (await c.get(f"{V1}/stores/main")).json()["logo"] is None
        assert (await c.get(f"{V1}/stores/{w.b.id}/logo/64")).status_code == 404
        assert (await c.get(f"{V1}/stores/{w.a.id}/logo/64?v={v}")).status_code == 200
        assert (await c.get(_panel(w.b), headers=w.h["b"])).json() == {"logo": None}
        async with maker() as s:  # the rows and the files belong to store A and nobody else
            row = await s.scalar(select(StoreLogo))
            assert row.store_id == w.a.id
            owners = set((await s.scalars(select(FileObject.store_id).where(FileObject.purpose == "store_logo"))).all())
            assert owners == {w.a.id}
        assert await _audit(maker, "store.logo_set") == 1


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
async def test_another_owner_a_stranger_and_anonymous_cannot_touch_a_stores_logo(disk, method):
    async with api_client() as (c, maker, main):
        w = await _world(c, maker)
        mine = (await c.put(_panel(w.a), files=_upload(_png()), headers=w.h["a"])).json()["logo"]["version"]
        kwargs = {"files": _upload(_png(color=(1, 2, 3, 255)))} if method == "PUT" else {}
        assert (await c.request(method, _panel(w.a), **kwargs)).status_code == 401
        for who in ("b", "stranger"):
            r = await c.request(method, _panel(w.a), headers=w.h[who], **kwargs)
            assert r.status_code == 403 and _err(r) == "CHANNEL_MISMATCH", (method, who, r.text)
        # nothing changed
        assert (await c.get(_panel(w.a), headers=w.h["a"])).json()["logo"]["version"] == mine
        assert len(_files(disk)) == 5 and await _logo_rows(maker) == 1


async def test_the_reseller_logo_route_does_not_exist_for_the_main_store(disk):
    async with api_client() as (c, maker, main):
        w = await _world(c, maker)
        r = await c.put(f"{V1}/stores/{main.id}/reseller/logo", files=_upload(_png()), headers=w.h["a"])
        assert r.status_code == 403
        assert _files(disk) == [] and await _logo_rows(maker) == 0


async def test_the_two_stores_logos_are_independent(disk):
    async with api_client() as (c, maker, main):
        w = await _world(c, maker)
        h = await _admin(c, maker)
        await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png(color=(255, 0, 0, 255))), headers=h)
        await c.put(_panel(w.a), files=_upload(_png(color=(0, 255, 0, 255))), headers=w.h["a"])
        await c.put(_panel(w.b), files=_upload(_png(color=(0, 0, 255, 255))), headers=w.h["b"])
        assert len(_files(disk)) == 15 and await _logo_rows(maker) == 3
        pixels = {}
        for name, sid in (("main", main.id), ("a", w.a.id), ("b", w.b.id)):
            im = Image.open(io.BytesIO((await c.get(f"{V1}/stores/{sid}/logo/512")).content)).convert("RGBA")
            pixels[name] = im.getpixel((256, 256))[:3]
        assert pixels == {"main": (255, 0, 0), "a": (0, 255, 0), "b": (0, 0, 255)}
        await c.delete(_panel(w.a), headers=w.h["a"])  # removing A's logo changes nothing for B or the main store
        assert (await c.get(f"{V1}/stores/{w.b.id}/logo/64")).status_code == 200
        assert (await c.get(f"{V1}/stores/{main.id}/logo/64")).status_code == 200
        assert (await c.get(f"{V1}/stores/{w.a.id}/logo/64")).status_code == 404
        assert len(_files(disk)) == 10


async def test_the_generic_branding_patch_can_neither_set_nor_wipe_the_logo(disk):
    async with api_client() as (c, maker, main):
        w = await _world(c, maker)
        v = (await c.put(_panel(w.a), files=_upload(_png()), headers=w.h["a"])).json()["logo"]["version"]
        url = f"{V1}/stores/{w.a.id}/reseller/branding"
        r = await c.patch(url, json={"branding": {"logo": "evil", "logo_version": "x"}}, headers=w.h["a"])
        assert r.status_code == 422, r.text  # the patch knows only its own settings
        r = await c.patch(url, json={"branding": {"primary_color": "#ffffff"}}, headers=w.h["a"])
        assert r.status_code == 200, r.text
        assert (await c.get(_panel(w.a), headers=w.h["a"])).json()["logo"]["version"] == v
        assert (await c.get(f"{V1}/stores/by-slug/shop-a")).json()["logo"]["version"] == v


async def test_a_suspended_or_site_off_reseller_store_does_not_serve_its_logo_publicly(disk):
    async with api_client() as (c, maker, main):
        w = await _world(c, maker)
        await c.put(_panel(w.a), files=_upload(_png()), headers=w.h["a"])
        async with maker() as s:
            (await s.get(Store, w.a.id)).site_enabled = False
            await s.commit()
        assert (await c.get(f"{V1}/stores/{w.a.id}/logo/64")).status_code == 404
        async with maker() as s:
            st = await s.get(Store, w.a.id)
            st.site_enabled, st.status = True, "suspended"
            await s.commit()
        assert (await c.get(f"{V1}/stores/{w.a.id}/logo/64")).status_code == 404


# --- the tab icon (by Host) -----------------------------------------------------------------------------------------------


async def test_the_site_icon_follows_the_host_and_falls_back_to_the_monogram(disk):
    async with api_client() as (c, maker, main):
        w = await _world(c, maker)
        h = await _admin(c, maker)
        # nobody has a logo: a monogram of the store's own name, as SVG
        r = await c.get(f"{V1}/site/icon", headers={"host": "alpha.example.com"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml") and ">A<" in r.text
        assert ">B<" in (await c.get(f"{V1}/site/icon", headers={"host": "beta.example.com:443"})).text
        assert (
            ">M<" in (await c.get(f"{V1}/site/icon", headers={"host": "unknown.example.org"})).text
        )  # "main store": the main store's name

        await c.put(_panel(w.a), files=_upload(_png(color=(0, 255, 0, 255))), headers=w.h["a"])
        await c.put(f"{ADMIN}/stores/main/logo", files=_upload(_png(color=(255, 0, 0, 255))), headers=h)

        def px(resp):
            assert resp.status_code == 200 and resp.headers["content-type"] == "image/png", resp.text
            return Image.open(io.BytesIO(resp.content)).convert("RGBA").getpixel((16, 16))[:3]

        assert px(await c.get(f"{V1}/site/icon", headers={"host": "alpha.example.com"})) == (0, 255, 0)  # store A's own logo
        assert px(await c.get(f"{V1}/site/icon", headers={"x-forwarded-host": "alpha.example.com", "host": "api"})) == (0, 255, 0)
        assert px(await c.get(f"{V1}/site/icon", headers={"host": "unknown.example.org"})) == (255, 0, 0)  # the main store's
        assert ">B<" in (await c.get(f"{V1}/site/icon", headers={"host": "beta.example.com"})).text  # B still has none
        r = await c.get(f"{V1}/site/icon?size=180", headers={"host": "alpha.example.com"})
        assert Image.open(io.BytesIO(r.content)).size == (180, 180)
        r = await c.get(f"{V1}/site/icon?size=200", headers={"host": "alpha.example.com"})
        assert Image.open(io.BytesIO(r.content)).size == (512, 512)  # the smallest rendition that is not smaller than asked
        assert (await c.get(f"{V1}/site/icon?size=0")).status_code == 422


async def test_the_monogram_is_a_safe_document_whatever_the_store_is_called(disk):
    from melorin.modules.catalog import logos

    for name in ("<script>alert(1)</script>", '"><img src=x onerror=alert(1)>', "&amp;", "", "   ", "فروشگاه"):
        svg = logos.monogram_svg(name)
        assert "<script" not in svg and "<img" not in svg and "onerror" not in svg and "&amp;amp" not in svg
        assert svg.count("<text") == 1 and svg.count("<") == svg.count(">")  # one escaped character between the tags
