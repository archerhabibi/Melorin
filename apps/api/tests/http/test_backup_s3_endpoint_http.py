"""R-10: Settings -> Backup cannot aim the server at an internal address, when saving, when testing and when a backup runs."""

from __future__ import annotations

import pytest

from _http import add_user, api_client
from melorin.core import integrations
from melorin.core.security import create_access_token
from melorin.modules.admin.integrations import backup_s3

pytestmark = pytest.mark.asyncio

S3 = "/api/v1/admin/integrations/backup-s3"
GOOD = {
    "enabled": True,
    "endpoint": "https://s3.example.com",
    "region": "",
    "bucket": "b",
    "prefix": "melorin",
    "access_key": "AK",
    "secret_key": "SK",
}


def _code(r) -> str:
    return r.json().get("error", {}).get("code", "")


@pytest.fixture
def dns(monkeypatch):
    """Names resolve to whatever the test says; nothing leaves the process."""
    table: dict[str, list[str]] = {"s3.example.com": ["8.8.8.8"]}

    async def resolve(host: str) -> list[str]:
        return table.get(host, [])

    monkeypatch.setattr(integrations, "_resolve_host", resolve)
    return table


@pytest.fixture
def no_rclone(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("rclone must not be started for a refused endpoint")

    monkeypatch.setattr(backup_s3.asyncio, "create_subprocess_exec", boom)


async def _admin_headers(maker):
    admin = await add_user(maker, email="root@example.com", admin=True, totp=True)
    token, _ = create_access_token(admin.id, True)
    return {"Authorization": f"Bearer {token}"}


async def test_a_public_https_endpoint_is_saved(dns):
    async with api_client() as (c, maker, _):
        h = await _admin_headers(maker)
        r = await c.put(S3, json=GOOD, headers=h)
        assert r.status_code == 200 and r.json()["endpoint"] == "https://s3.example.com", r.text


@pytest.mark.parametrize(
    "endpoint",
    ["http://s3.example.com", "https://169.254.169.254", "https://127.0.0.1:9000", "https://minio", "https://user:p@s3.example.com"],
)
async def test_an_internal_or_plain_endpoint_is_refused_and_nothing_is_stored(dns, endpoint):
    async with api_client() as (c, maker, _):
        h = await _admin_headers(maker)
        for enabled in (True, False):  # also when it is only being saved, not switched on
            r = await c.put(S3, json={**GOOD, "enabled": enabled, "endpoint": endpoint}, headers=h)
            assert r.status_code == 400 and _code(r) == "S3_ENDPOINT_FORBIDDEN", (enabled, r.text)
        shown = (await c.get("/api/v1/admin/integrations", headers=h)).json()["backup"]["s3"]
        assert shown["endpoint"] == "" and shown["enabled"] is False  # the refused value never reached the settings


async def test_a_name_that_points_inside_is_refused_when_enabling_and_a_dead_name_cannot_be_enabled(dns):
    async with api_client() as (c, maker, _):
        h = await _admin_headers(maker)
        dns["rebind.example.com"] = ["10.0.0.5"]
        r = await c.put(S3, json={**GOOD, "endpoint": "https://rebind.example.com"}, headers=h)
        assert r.status_code == 400 and _code(r) == "S3_ENDPOINT_FORBIDDEN", r.text
        r = await c.put(S3, json={**GOOD, "endpoint": "https://nowhere.example.com"}, headers=h)
        assert r.status_code == 400 and _code(r) == "S3_ENDPOINT_FORBIDDEN", r.text
        # switched off, a name that does not resolve yet may be saved (static rules only)
        r = await c.put(S3, json={**GOOD, "enabled": False, "endpoint": "https://later.example.com"}, headers=h)
        assert r.status_code == 200, r.text


async def test_the_connection_test_refuses_a_name_that_was_re_pointed_inside_after_saving(dns, no_rclone):
    async with api_client() as (c, maker, _):
        h = await _admin_headers(maker)
        assert (await c.put(S3, json=GOOD, headers=h)).status_code == 200
        dns["s3.example.com"] = ["169.254.169.254"]  # the DNS answer changes later
        r = await c.post(f"{S3}/test", headers=h)
        assert r.status_code == 200 and r.json()["ok"] is False and "Endpoint" in r.json()["error"], r.text


async def test_the_operator_switch_lets_a_private_minio_through(dns, monkeypatch):
    async with api_client() as (c, maker, _):
        h = await _admin_headers(maker)
        s = integrations.get_settings().model_copy(update={"backup_s3_allow_private_endpoint": True})
        monkeypatch.setattr(integrations, "get_settings", lambda: s)
        r = await c.put(S3, json={**GOOD, "endpoint": "http://minio:9000"}, headers=h)
        assert r.status_code == 200, r.text
