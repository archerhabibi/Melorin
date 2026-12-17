"""The backup screen's API: owner only, queue a run, policy, checksum, pin, password-gated delete and one-time download."""

from __future__ import annotations

import datetime as dt
import hashlib
import json

import pytest
from sqlalchemy import select

from _http import PASSWORD, add_user, api_client, totp_now
from melorin.backup.manifest import FORMAT
from melorin.core.config import get_settings
from melorin.domain import admin_access
from melorin.kernel.models.system import AuditEvent, BackupRun, SecurityEvent

ADMIN = "/api/v1/admin"
NAME = "melorin-20261201T020000Z.mbk.age"
DATA = b"encrypted-bundle-bytes"


class _TicketRedis:
    """In-memory stand-in for the single-use ticket store (``SET key 1 NX EX``), so the suite needs no Redis server."""

    def __init__(self) -> None:
        self.keys: set[str] = set()

    async def set(self, key, _value, *, nx=False, ex=None):
        if nx and key in self.keys:
            return None
        self.keys.add(key)
        return True


@pytest.fixture
def folder(monkeypatch, tmp_path):
    from melorin.modules.admin import backups

    monkeypatch.setattr(backups, "get_redis", lambda: _TicketRedis())
    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path))
    (tmp_path / NAME).write_bytes(DATA)
    sha = hashlib.sha256(DATA).hexdigest()
    (tmp_path / f"{NAME}.sha256").write_text(f"{sha}  {NAME}\n")
    meta = {
        "format": FORMAT,
        "created_at": dt.datetime(2026, 12, 1, 2, tzinfo=dt.timezone.utc).isoformat(),
        "kind": "scheduled",
        "bundle_sha256": sha,
        "bundle_size": len(DATA),
        "alembic_revision": "0001_initial_baseline",
        "rows_total": 12,
    }
    (tmp_path / f"{NAME}.meta.json").write_text(json.dumps(meta))
    return tmp_path


async def _owner(c, maker):
    await add_user(maker, email="root@example.com", admin=True, totp=True)
    r = await c.post("/api/v1/auth/password/login", json={"email": "root@example.com", "password": PASSWORD, "totp_code": totp_now()})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _code(r):
    body = r.json()
    return body.get("error", body).get("code")


def test_only_the_owner_reaches_backups():
    assert admin_access.area_for("/api/v1/admin/backups", "GET")[0] == "system"
    for role in ("manager", "finance", "support", "viewer"):
        assert not admin_access.allows([role], "system")


async def test_anonymous_callers_are_refused(folder):
    async with api_client() as (c, _, _):
        assert (await c.get(f"{ADMIN}/backups")).status_code == 401
        assert (await c.post(f"{ADMIN}/backups/run", json={})).status_code == 401


async def test_overview_lists_files_policy_and_service_state(folder):
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        body = (await c.get(f"{ADMIN}/backups", headers=h)).json()
        assert [i["name"] for i in body["items"]] == [NAME] and body["items"][0]["present"]
        assert body["policy"] == {"enabled": True, "times": ["02:00"], "retention_days": 30, "keep_min": 7}
        assert body["service_alive"] is False and body["restore_pending"] is False and body["used_bytes"] == len(DATA)
        (folder / ".scheduler-heartbeat").touch()
        (folder / ".restore-state.json").write_text("{}")
        body = (await c.get(f"{ADMIN}/backups", headers=h)).json()
        assert body["service_alive"] is True and body["restore_pending"] is True


async def test_run_now_queues_one_request_at_a_time(folder):
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        r = await c.post(f"{ADMIN}/backups/run", headers=h, json={"note": "  before the change "})
        assert r.status_code == 202 and r.json()["status"] == "queued" and r.json()["note"] == "before the change"
        again = await c.post(f"{ADMIN}/backups/run", headers=h, json={})
        assert again.status_code == 409 and _code(again) == "BACKUP_ALREADY_PENDING"
        async with maker() as s:
            (run,) = (await s.scalars(select(BackupRun))).all()
        assert run.requested_by is not None and run.kind == "manual"


async def test_policy_is_validated_saved_and_mirrored(folder):
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        good = {"enabled": True, "times": ["14:00", "02:00"], "retention_days": 10, "keep_min": 3, "password": PASSWORD}
        assert (await c.put(f"{ADMIN}/backups/policy", headers=h, json=good)).json()["times"] == ["02:00", "14:00"]
        assert (await c.get(f"{ADMIN}/backups", headers=h)).json()["policy"]["retention_days"] == 10
        assert json.loads((folder / ".policy.json").read_text()) == {"retention_days": 10, "keep_min": 3}
        # the «بکاپ محلی» line of the settings screen shows the live policy, not the environment default
        local = (await c.get(f"{ADMIN}/integrations", headers=h)).json()["backup"]["local"]
        assert local["retention_days"] == 10
        for bad in ({**good, "times": ["25:00"]}, {**good, "times": []}, {**good, "keep_min": 0}):
            assert (await c.put(f"{ADMIN}/backups/policy", headers=h, json=bad)).status_code == 422
        # the generic settings editor neither shows nor overwrites it
        assert "backup.policy" not in (await c.get(f"{ADMIN}/settings", headers=h)).json()
        assert (await c.put(f"{ADMIN}/settings/backup.policy", headers=h, json={"value": 1})).status_code == 400


async def test_verify_pin_and_password_gated_delete(folder):
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        assert (await c.post(f"{ADMIN}/backups/{NAME}/verify", headers=h)).json() == {"ok": True, "error": None}
        (folder / NAME).write_bytes(b"tampered")
        assert (await c.post(f"{ADMIN}/backups/{NAME}/verify", headers=h)).json() == {"ok": False, "error": "checksum_mismatch"}
        assert (await c.post(f"{ADMIN}/backups/{NAME}/pin", headers=h, json={"pinned": True})).json()["pinned"] is True
        wrong = await c.post(f"{ADMIN}/backups/{NAME}/delete", headers=h, json={"password": "nope"})
        assert wrong.status_code == 403 and _code(wrong) == "INVALID_CURRENT_PASSWORD"
        pinned = await c.post(f"{ADMIN}/backups/{NAME}/delete", headers=h, json={"password": PASSWORD})
        assert _code(pinned) == "BACKUP_PINNED" and (folder / NAME).exists()
        for body in ({"pinned": False}, {"pinned": False, "password": "nope"}):
            assert (await c.post(f"{ADMIN}/backups/{NAME}/pin", headers=h, json=body)).status_code == 403
        assert json.loads((folder / f"{NAME}.meta.json").read_text())["pinned"] is True
        assert (await c.post(f"{ADMIN}/backups/{NAME}/pin", headers=h, json={"pinned": False, "password": PASSWORD})).status_code == 200
        assert (await c.post(f"{ADMIN}/backups/{NAME}/delete", headers=h, json={"password": PASSWORD})).status_code == 204
        assert not list(folder.glob("melorin-*"))
        async with maker() as s:
            actions = set((await s.scalars(select(AuditEvent.action))).all())
            refused = (await s.scalars(select(SecurityEvent.kind))).all()
        assert {"backup.verified", "backup.pinned", "backup.unpinned", "backup.deleted"} <= actions
        assert "admin.backup_reauth_failed" in refused


_DEFAULTS = {"enabled": True, "times": ["02:00"], "retention_days": 30, "keep_min": 7}


@pytest.mark.parametrize("change", [{"retention_days": 1}, {"keep_min": 1}, {"enabled": False}])
async def test_keeping_less_needs_the_password(folder, change):
    """Review finding: ``retention_days=1`` + ``keep_min=1`` destroyed old backups with nothing but a session."""
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        bare = await c.put(f"{ADMIN}/backups/policy", headers=h, json={**_DEFAULTS, **change})
        assert bare.status_code == 403 and _code(bare) == "BACKUP_PASSWORD_REQUIRED"
        wrong = await c.put(f"{ADMIN}/backups/policy", headers=h, json={**_DEFAULTS, **change, "password": "nope"})
        assert wrong.status_code == 403 and _code(wrong) == "INVALID_CURRENT_PASSWORD"
        assert (await c.get(f"{ADMIN}/backups", headers=h)).json()["policy"] == _DEFAULTS
        assert not (folder / ".policy.json").exists()
        ok = await c.put(f"{ADMIN}/backups/policy", headers=h, json={**_DEFAULTS, **change, "password": PASSWORD})
        assert ok.status_code == 200, ok.text
        async with maker() as s:
            audited = (await s.scalars(select(AuditEvent.data).where(AuditEvent.action == "backup.policy_updated"))).all()
        assert len(audited) == 1 and "password" not in audited[0]


async def test_keeping_more_or_moving_the_times_needs_no_password(folder):
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        more = {"enabled": True, "times": ["05:00", "17:00"], "retention_days": 90, "keep_min": 9}
        assert (await c.put(f"{ADMIN}/backups/policy", headers=h, json=more)).status_code == 200


@pytest.mark.parametrize("name", ["latest", "..%2F..%2Fetc%2Fpasswd", "melorin-20990101T000000Z.mbk.age", f"{NAME}.meta.json"])
async def test_only_exact_catalog_names_are_accepted(folder, name):
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        assert (await c.post(f"{ADMIN}/backups/{name}/verify", headers=h)).status_code == 404


async def test_download_needs_the_password_and_the_link_is_checked(folder):
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        assert (await c.post(f"{ADMIN}/backups/{NAME}/download-link", headers=h, json={"password": "nope"})).status_code == 403
        url = (await c.post(f"{ADMIN}/backups/{NAME}/download-link", headers=h, json={"password": PASSWORD})).json()["url"]
        got = await c.get(url)  # no bearer token: the ticket is the credential
        assert got.status_code == 200 and got.content == DATA and NAME in got.headers["content-disposition"]
        for broken in (url + "x", url.split("?")[0] + "?ticket=abc.def"):
            assert (await c.get(broken)).status_code == 403


async def test_an_expired_download_link_is_refused(folder, monkeypatch):
    from melorin.modules.admin import backups

    monkeypatch.setattr(backups, "_TICKET_TTL", -5)
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        url = (await c.post(f"{ADMIN}/backups/{NAME}/download-link", headers=h, json={"password": PASSWORD})).json()["url"]
        assert _code(await c.get(url)) == "DOWNLOAD_LINK_INVALID"


async def test_a_download_link_works_once(folder, monkeypatch):
    from melorin.modules.admin import backups

    shared = _TicketRedis()  # one store for both requests, as the real Redis is
    monkeypatch.setattr(backups, "get_redis", lambda: shared)
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        url = (await c.post(f"{ADMIN}/backups/{NAME}/download-link", headers=h, json={"password": PASSWORD})).json()["url"]
        assert (await c.get(url)).status_code == 200
        assert _code(await c.get(url)) == "DOWNLOAD_LINK_INVALID"


async def test_a_redis_that_cannot_answer_never_allows_a_download(folder, monkeypatch):
    from redis.exceptions import ConnectionError as RedisConnectionError

    from melorin.modules.admin import backups

    class _Down:
        async def set(self, *_a, **_k):
            raise RedisConnectionError("down")

    monkeypatch.setattr(backups, "get_redis", lambda: _Down())
    async with api_client() as (c, maker, _):
        h = await _owner(c, maker)
        url = (await c.post(f"{ADMIN}/backups/{NAME}/download-link", headers=h, json={"password": PASSWORD})).json()["url"]
        assert (await c.get(url)).status_code == 503
