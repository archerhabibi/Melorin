"""Live HTTP end-to-end smoke test (API + worker + PostgreSQL + Redis, mock VPN panel).

Usage: python scripts/e2e_smoke.py [base_url]   (env: E2E_ADMIN_EMAIL, E2E_ADMIN_PASSWORD)
Exit code 0 only when the whole wallet -> order -> provisioning flow completes.
"""

import os
import struct
import sys
import time
import uuid
import zlib

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
A = f"{BASE}/api/v1"
fails: list[str] = []


def check(name, cond, extra=""):
    print(
        ("PASS " if cond else "FAIL ")
        + name
        + (f"  {extra}" if extra and not cond else "")
    )
    if not cond:
        fails.append(name)
    return cond


def idem():
    return {"Idempotency-Key": uuid.uuid4().hex}


c = httpx.Client(timeout=30)
H = lambda t, **k: {"Authorization": f"Bearer {t}", **k}  # noqa: E731

for p in ("/health/live", "/health/ready"):
    check(f"GET {p}", c.get(BASE + p).status_code == 200)


def _admin_totp() -> str | None:
    """Current RFC 6238 code when E2E_ADMIN_TOTP_SECRET is set (super admins require a second factor)."""
    secret = os.getenv("E2E_ADMIN_TOTP_SECRET") or os.getenv(
        "MELORIN_BOOTSTRAP_ADMIN_TOTP_SECRET"
    )
    if not secret:
        return None
    import base64
    import hashlib
    import hmac
    import struct

    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(
        key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1
    ).digest()
    offset = digest[-1] & 0x0F
    return f"{(struct.unpack('>I', digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


_login = {
    "email": os.getenv("E2E_ADMIN_EMAIL", "admin@example.com"),
    "password": os.getenv("E2E_ADMIN_PASSWORD", "Strong-admin-password-123456"),
}
if _admin_totp():
    _login["totp_code"] = _admin_totp()
r = c.post(f"{A}/auth/password/login", json=_login)
if not check("admin login", r.status_code == 200, r.text):
    sys.exit("RESULT: FAILED - cannot continue without an admin session")
adm = H(r.json()["access_token"])
store = c.get(f"{A}/stores/main").json()
sid = store["id"]
check("main store exists", bool(sid))

tag = uuid.uuid4().hex[:6]
r = c.post(
    f"{A}/admin/panels",
    headers=adm,
    json={
        "name": f"mock-{tag}",
        "kind": "mock",
        "base_url": "https://mock.example.com",
        "credentials": {},
    },
)
check("create mock panel", r.status_code in (200, 201), r.text)
pid = r.json()["id"]
r = c.post(
    f"{A}/admin/destinations",
    headers=adm,
    json={"name": f"dst-{tag}", "panel_id": pid, "capacity": 100},
)
check("create destination", r.status_code in (200, 201), r.text)
did = r.json()["id"]
r = c.post(
    f"{A}/admin/products",
    headers=adm,
    json={
        "code": f"P{tag}",
        "name": "Plan 30d",
        "duration_days": 30,
        "traffic_gb": 50,
        "main_price": 100000,
        "reseller_price": 70000,
        "currency": "IRT",
    },
)
check("create product", r.status_code in (200, 201), r.text)
prod = r.json()["id"]
r = c.post(
    f"{A}/admin/bundles",
    headers=adm,
    json={"name": f"bundle-{tag}", "destination_ids": [did]},
)
check("create sales bundle", r.status_code in (200, 201), r.text)
gid = r.json()["id"]
r = c.put(f"{A}/admin/bundles/{gid}/products/{prod}", headers=adm, json={})
check("add package to bundle", r.status_code in (200, 201), r.text)
r = c.post(
    f"{A}/admin/products/{prod}/availability",
    headers=adm,
    json={"store_id": sid, "enabled": True},
)
check("enable product for main store", r.status_code in (200, 201), r.text)
# Main store payment destination is a per-store row (alembic 0056); the global card.info setting is gone and rejected with 400.
r = c.put(
    f"{A}/admin/payment-destinations/manual_card",
    headers=adm,
    json={
        "is_enabled": True,
        "public_config": {"card_number": "6037991234567893", "holder": "Test"},
    },
)
check("configure main store manual_card destination", r.status_code == 200, r.text)
r = c.post(f"{A}/admin/panels/{pid}/health", headers=adm)
check("panel health-check", r.status_code == 200 and r.json().get("healthy"), r.text)

cat = c.get(f"{A}/stores/{sid}/catalog").json()
items = cat if isinstance(cat, list) else cat.get("items", [])
check("catalog lists product", any(str(x.get("product_id")) == prod for x in items))

email = f"cust-{tag}@example.com"
r = c.post(f"{A}/auth/email/request-code", json={"email": email})
check("request code", r.status_code in (200, 202), r.text)
code = r.json().get("code") or r.json().get("dev_code")
r = c.post(
    f"{A}/auth/email/verify-code",
    json={"email": email, "code": code, "accept_terms_version": "1"},
)
check("customer login", r.status_code == 200, r.text)
cust = H(r.json()["access_token"])

# --- Product picture (real Pillow + real storage): the admin sets it, the public catalog and the picture URL serve it,
# a replacement / re-framing / removal show up at once, and nothing but a real picture is ever accepted.
def _png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    rows = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def _put_picture(headers, blob, name="shop.png", mime="image/png", **form):
    return c.put(
        f"{A}/admin/products/{prod}/image",
        headers=headers,
        files={"file": (name, blob, mime)},
        data={k: str(v) for k, v in form.items()},
    )


def _catalog_image(packages_of_bundle=False):
    url = f"{A}/stores/{sid}/bundles/{gid}/packages" if packages_of_bundle else f"{A}/stores/{sid}/catalog"
    rows = c.get(url).json()
    return next((x.get("image") for x in rows if str(x.get("product_id")) == prod), "missing")


check("catalog: a product without a picture has image = null", _catalog_image() is None)
check(
    "picture upload: customer -> 403",
    _put_picture(cust, _png(600, 450, (200, 40, 40))).status_code == 403,
)
check("picture upload: no token -> 401", _put_picture({}, _png(600, 450, (200, 40, 40))).status_code == 401)
r = _put_picture(adm, b"this is not a picture", name="shop.png", mime="image/png")
check("picture upload: text pretending to be a PNG -> 4xx", r.status_code in (415, 422), f"{r.status_code} {r.text}")
r = _put_picture(
    adm,
    b'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400"><script>alert(1)</script></svg>',
    name="shop.svg",
    mime="image/svg+xml",
)
check("picture upload: SVG is refused", r.status_code in (415, 422), f"{r.status_code} {r.text}")
r = _put_picture(adm, _png(100, 100, (0, 0, 0)))
check("picture upload: too small -> 422", r.status_code == 422, f"{r.status_code} {r.text}")
check("a refused upload leaves the product without a picture", _catalog_image() is None)

r = _put_picture(adm, _png(1000, 750, (200, 40, 40)), fit="cover", focus_x=30, focus_y=70)
check("admin sets a product picture", r.status_code == 200, r.text)
img = (r.json().get("image") if r.status_code == 200 else None) or {}
check(
    "the picture reports its framing and real size",
    (img.get("fit"), img.get("focus_x"), img.get("focus_y"), img.get("width"), img.get("height"), img.get("url_width"))
    == ("cover", 30, 70, 1000, 750, 800),
    str(img),
)
v1 = img.get("version", "")
cat_img = _catalog_image()
check("public catalog carries the picture (anonymous visitor)", isinstance(cat_img, dict) and cat_img.get("version") == v1, str(cat_img))
bundle_img = _catalog_image(packages_of_bundle=True)
check("the bundle's package list carries it too", isinstance(bundle_img, dict) and bundle_img.get("version") == v1, str(bundle_img))
r = c.get(BASE + img.get("url", "/missing"))
check(
    "card rendition: 200, WebP, cached for a year (versioned URL)",
    r.status_code == 200
    and r.headers.get("content-type") == "image/webp"
    and r.content[:4] == b"RIFF"
    and r.content[8:12] == b"WEBP"
    and "immutable" in r.headers.get("cache-control", ""),
    f"{r.status_code} {r.headers}",
)
etag = r.headers.get("etag", "")
r304 = c.get(BASE + img.get("url", "/missing"), headers={"If-None-Match": etag})
check("card rendition: If-None-Match -> 304 with no body", r304.status_code == 304 and not r304.content, str(r304.status_code))
r = c.get(BASE + img.get("full_url", "/missing"))
check("full rendition is served too", r.status_code == 200 and r.content[8:12] == b"WEBP", str(r.status_code))
r = c.get(f"{A}/products/{prod}/image/card?v=0000000000000000")
check("an outdated ?v= still gets the current picture, but is not cached as immutable", r.status_code == 200 and "immutable" not in r.headers.get("cache-control", ""))
check("unknown rendition -> 404", c.get(f"{A}/products/{prod}/image/huge").status_code == 404)
check("unknown product -> 404", c.get(f"{A}/products/{uuid.uuid4()}/image/card").status_code == 404)

r = c.patch(f"{A}/admin/products/{prod}/image", headers=adm, json={"fit": "contain"})
check("re-framing changes the framing only (same version, focus kept)", r.status_code == 200 and (r.json()["image"]["fit"], r.json()["image"]["focus_x"], r.json()["image"]["version"]) == ("contain", 30, v1), r.text)
check("customer cannot re-frame -> 403", c.patch(f"{A}/admin/products/{prod}/image", headers=cust, json={"fit": "cover"}).status_code == 403)

r = _put_picture(adm, _png(900, 900, (30, 90, 200)))
v2 = (r.json().get("image") or {}).get("version") if r.status_code == 200 else None
check("replacing the picture gives a new version and the default framing", r.status_code == 200 and v2 and v2 != v1 and r.json()["image"]["fit"] == "cover", r.text)
check("the catalog switches to the new version at once", (_catalog_image() or {}).get("version") == v2)

r = c.delete(f"{A}/admin/products/{prod}/image", headers=adm)
check("admin removes the picture", r.status_code == 200 and r.json().get("image") is None, r.text)
check("after removal the catalog has no picture and the URL is gone", _catalog_image() is None and c.get(f"{A}/products/{prod}/image/card").status_code == 404)
check("removing a picture twice is not an error", c.delete(f"{A}/admin/products/{prod}/image", headers=adm).status_code == 200)
# The product keeps a picture for the rest of the run: the purchase below must work with one present.
check("admin sets the picture again", _put_picture(adm, _png(800, 600, (20, 140, 90))).status_code == 200)

r = c.post(
    f"{A}/stores/{sid}/orders",
    headers={**cust, **idem()},
    json={"product_id": prod, "bundle_id": gid},
)
check("order with 0 balance -> 402", r.status_code == 402, f"{r.status_code} {r.text}")
r = c.post(f"{A}/stores/{sid}/orders", json={"product_id": prod, "bundle_id": gid})
check("order without auth -> 401", r.status_code == 401)
r = c.post(
    f"{A}/stores/{sid}/wallet/topups",
    headers={**cust, **idem()},
    json={"amount": 150000, "provider": "manual_card"},
)
check("top-up request", r.status_code in (200, 201), r.text)
pay = r.json().get("id") or r.json().get("payment", {}).get("id")
check("top-up payment id returned", bool(pay), r.text)
r = c.post(f"{A}/admin/payments/{pay}/review", headers=adm, json={"approve": True})
check("admin approves top-up", r.status_code == 200, r.text)
w = c.get(f"{A}/stores/{sid}/wallet", headers=cust).json()
check("wallet = 150000", w.get("balance") == 150000, str(w))
r = c.post(
    f"{A}/stores/{sid}/orders",
    headers={**cust, **idem()},
    json={"product_id": prod, "bundle_id": gid},
)
check("order created", r.status_code in (200, 201), r.text)
oid = r.json()["id"]
w = c.get(f"{A}/stores/{sid}/wallet", headers=cust).json()
check("wallet = 50000 after purchase", w.get("balance") == 50000, str(w))

status = None
for _ in range(40):
    status = c.get(f"{A}/stores/{sid}/orders/{oid}", headers=cust).json().get("status")
    if status in ("completed", "manual_review", "failed"):
        break
    time.sleep(1)
if status == "manual_review":
    c.post(f"{A}/admin/orders/{oid}/retry", headers=adm)
    for _ in range(40):
        status = (
            c.get(f"{A}/stores/{sid}/orders/{oid}", headers=cust).json().get("status")
        )
        if status in ("completed", "failed"):
            break
        time.sleep(1)
check("order completed via worker", status == "completed", str(status))
accts = c.get(f"{A}/stores/{sid}/vpn-accounts", headers=cust).json()
accts = accts if isinstance(accts, list) else accts.get("items", [])
check("exactly one VPN account for the order", len(accts) == 1, str(len(accts)))
check(
    "customer -> admin endpoint 403",
    c.get(f"{A}/admin/users", headers=cust).status_code == 403,
)
check("no token -> admin 401", c.get(f"{A}/admin/users").status_code == 401)
# Channel binding: the customer's session belongs to the main store only; an admin account never gets a store session.
r = c.get(f"{A}/stores/{uuid.uuid4()}/wallet", headers=cust)
check(
    "customer token on another store -> 403 CHANNEL_MISMATCH",
    r.status_code == 403 and r.json()["error"]["code"] == "CHANNEL_MISMATCH",
    r.text,
)
r = c.get(f"{A}/me/stores", headers=cust)
check(
    "customer sees only the store of his session",
    r.status_code == 200 and [x["id"] for x in r.json()] == [sid],
    r.text,
)
admin_email = _login["email"]
r = c.post(f"{A}/auth/email/request-code", json={"email": admin_email})
admin_code = r.json().get("code") or r.json().get("dev_code")
r = c.post(
    f"{A}/auth/email/verify-code",
    json={"email": admin_email, "code": admin_code, "accept_terms_version": "1"},
)
check(
    "admin via email code -> a customer session of the main store, never an admin one",
    r.status_code == 200 and r.json()["is_admin"] is False and r.json()["channel"] == "site",
    r.text,
)
_admin_cust = {"Authorization": f"Bearer {r.json()['access_token']}"} if r.status_code == 200 else {}
r = c.post(f"{A}/me/password", json={"password": "Another-Passw0rd!"}, headers=_admin_cust)
check(
    "that customer session of the admin cannot re-key the account (ADMIN_USE_PANEL)",
    r.status_code == 403 and r.json()["error"]["code"] == "ADMIN_USE_PANEL",
    r.text,
)
time.sleep(5)
r = c.get(BASE + "/health/ready").json()
check("outbox drains (pending == 0)", r.get("outbox_pending") == 0, str(r))
check("worker heartbeat ok", r.get("worker") == "ok", str(r))
# V-017: the hard per-e-mail ceiling is 100 attempts / 15 min across every IP (the per-(e-mail, IP) limit of 10 cannot trip while the
# source address rotates), so the probe must outlast it; 130 rotating-XFF attempts reach the 429.
for i in range(130):
    r = c.post(
        f"{A}/auth/password/login",
        headers={"X-Forwarded-For": f"9.9.{i}.1"},
        json={"email": "nobody@example.com", "password": "wrong-password-1"},
    )
    if r.status_code == 429:
        break
check(
    "login brute force throttled despite rotating XFF",
    r.status_code == 429,
    str(r.status_code),
)
print("\nRESULT:", "FAILED: " + ", ".join(fails) if fails else "ALL PASSED")
sys.exit(1 if fails else 0)
