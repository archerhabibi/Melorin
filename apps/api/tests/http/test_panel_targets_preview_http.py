"""POST /admin/panels/targets-preview: names of a panel's groups before saving it, without ever misusing a stored secret."""

import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select

from _http import PASSWORD, add_user, api_client, totp_now
from melorin.core.crypto import encrypt
from melorin.kernel.models.vpn import Panel
from melorin.modules.panel_integrations.adapters import registry
from melorin.modules.panelops import panel_preview

URL = "/api/v1/admin/panels/targets-preview"
BASE = "https://panel.example.com:8000"


async def _admin(c, maker):
    await add_user(maker, email="root@example.com", admin=True, totp=True)
    body = {"email": "root@example.com", "password": PASSWORD, "totp_code": totp_now()}
    r = await c.post("/api/v1/auth/password/login", json=body)
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


class Upstream:
    """A scripted PasarGuard behind the real ``build_adapter``."""

    def __init__(self, monkeypatch, *, groups=(200, None), exc: Exception | None = None):
        self.requests: list[httpx.Request] = []
        self.groups, self.exc = groups, exc
        build = registry.build_adapter

        def wired(panel, server=None, *, credentials=None):
            adapter = build(panel, server, credentials=credentials)
            adapter.transport = httpx.MockTransport(self.handle)
            return adapter

        monkeypatch.setattr(panel_preview, "build_adapter", wired)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.exc:
            raise self.exc
        path = request.url.path
        if path == "/api/groups":
            status, body = self.groups
            row = {"id": 3, "name": "germany", "is_disabled": False, "total_users": 5, "inbound_tags": ["vless"]}
            return httpx.Response(status, json=body or {"groups": [row], "total": 1})
        if path == "/api/user_templates":
            return httpx.Response(200, json=[{"id": 2, "name": "gold", "group_ids": [3]}])
        if path == "/api/system":
            return httpx.Response(200, json={"version": "5.6.0"})
        return httpx.Response(404, json={"detail": "Not Found"})


async def _stored_panel(maker) -> str:
    async with maker() as s:
        p = Panel(
            name="pg",
            kind="pasarguard",
            base_url=BASE,
            credentials_enc=encrypt(json.dumps({"api_key": "stored-secret"})),
            config={"group_ids": [3]},
        )
        s.add(p)
        await s.commit()
        return str(p.id)


async def test_lists_groups_by_name_and_saves_nothing(monkeypatch):
    upstream = Upstream(monkeypatch)
    async with api_client() as (c, maker, _):
        h = await _admin(c, maker)
        r = await c.post(URL, json={"base_url": BASE + "/", "credentials": {"api_key": "typed"}}, headers=h)

        assert r.status_code == 200, r.text
        assert r.json()["groups"] == [{"id": 3, "name": "germany", "disabled": False, "total_users": 5, "inbound_tags": ["vless"]}]
        assert r.json()["templates"][0]["name"] == "gold" and r.json()["panel_version"] == "5.6.0"
        assert upstream.requests[0].headers["x-api-key"] == "typed"
        async with maker() as s:
            assert await s.scalar(select(func.count()).select_from(Panel)) == 0


async def test_only_an_admin_may_ask():
    async with api_client() as (c, maker, _):
        assert (await c.post(URL, json={"base_url": BASE, "credentials": {"api_key": "k"}})).status_code == 401


async def test_the_stored_credential_is_used_for_its_own_address_only(monkeypatch):
    upstream = Upstream(monkeypatch)
    async with api_client() as (c, maker, _):
        h = await _admin(c, maker)
        panel_id = await _stored_panel(maker)

        same = await c.post(URL, json={"base_url": BASE, "panel_id": panel_id}, headers=h)
        assert same.status_code == 200, same.text
        assert upstream.requests[0].headers["x-api-key"] == "stored-secret"

        upstream.requests.clear()
        for changed in ({"base_url": "https://evil.example.net"}, {"base_url": BASE, "verify_tls": False}):
            r = await c.post(URL, json={**changed, "panel_id": panel_id}, headers=h)
            assert r.status_code == 422 and r.json()["error"]["code"] == "PANEL_CREDENTIALS_REQUIRED", r.text
        assert upstream.requests == []  # nothing left the server


@pytest.mark.parametrize(
    ("kwargs", "status", "code"),
    [
        ({"groups": (401, {"detail": "SECRET-BODY"})}, 422, "PANEL_AUTH_FAILED"),
        ({"groups": (500, {"detail": "SECRET-BODY"})}, 502, "PANEL_ERROR"),
        ({"exc": httpx.ConnectError("refused")}, 502, "PANEL_UNREACHABLE"),
        ({"exc": httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]")}, 502, "PANEL_TLS_FAILED"),
        ({"exc": httpx.ReadTimeout("slow")}, 502, "PANEL_UNREACHABLE"),
    ],
)
async def test_every_failure_has_its_own_message_and_never_echoes_the_panel(monkeypatch, kwargs, status, code):
    Upstream(monkeypatch, **kwargs)
    async with api_client() as (c, maker, _):
        h = await _admin(c, maker)
        r = await c.post(URL, json={"base_url": BASE, "credentials": {"api_key": "typed-secret"}}, headers=h)

        assert (r.status_code, r.json()["error"]["code"]) == (status, code), r.text
        assert "SECRET-BODY" not in r.text and "typed-secret" not in r.text


async def test_production_refuses_an_insecure_address(monkeypatch):
    monkeypatch.setattr(registry, "get_settings", lambda: SimpleNamespace(env="production", allow_mock_providers=False))
    async with api_client() as (c, maker, _):
        h = await _admin(c, maker)
        r = await c.post(URL, json={"base_url": "http://panel.example.com", "credentials": {"api_key": "k"}}, headers=h)

        assert (r.status_code, r.json()["error"]["code"]) == (422, "PANEL_URL_REFUSED"), r.text
