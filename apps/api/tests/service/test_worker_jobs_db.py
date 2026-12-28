"""Phase 4: periodic worker jobs against real tables (expiry, near-expiry, health, reconcile, retention, backup).

``jobs.session_factory`` is pointed at the per-test schema; backups run a real (tiny) shell script so exit-code
handling (0 = ok, 3 = off-site failed, other = failed) is exercised end to end.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import signal
import stat
import threading

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from _db import make_order, make_product, make_store, make_user, open_schema_engine
from melorin.core.db import utcnow
from melorin.kernel.models.identity import VerificationCode
from melorin.kernel.models.system import BackupRun, OutboxEvent, SystemSetting
from melorin.kernel.models.vpn import Panel, VpnAccount
from melorin.modules.vpn_accounts import notices, reconcile
from melorin.core import integrations
from melorin.modules.panel_integrations.adapters.lifecycle import close_adapter
from _jobs import patch_jobs
from melorin.worker import jobs
import melorin.worker.jobs_backup as backup_jobs


@pytest.fixture
async def maker(monkeypatch):
    async with open_schema_engine() as engine:
        m = async_sessionmaker(engine, expire_on_commit=False)
        patch_jobs(monkeypatch, "session_factory", lambda: m)
        yield m


async def _account(s, *, status="active", expires_in_hours=None, notified=False, panel=None):
    store, user, product = await make_store(s), await make_user(s), await make_product(s)
    order = await make_order(s, user=user, store=store, product=product)
    a = VpnAccount(
        username=f"u{utcnow().timestamp()}{id(object())}"[:60],
        user_id=user.id,
        store_id=store.id,
        order_id=order.id,
        product_id=product.id,
        panel_id=panel.id if panel else None,
        status=status,
        sold_expires_at=None if expires_in_hours is None else utcnow() + dt.timedelta(hours=expires_in_hours),
        near_expiry_notified=notified,
    )
    s.add(a)
    await s.flush()
    return a


async def _outbox(m):
    async with m() as s:
        return (await s.scalars(select(OutboxEvent))).all()


# --- expiry --------------------------------------------------------------------------------------------------------


async def test_expiry_job_expires_only_overdue_active_accounts_and_notifies_once(maker):
    async with maker() as s:
        old = await _account(s, expires_in_hours=-1)
        fresh = await _account(s, expires_in_hours=24)
        no_end = await _account(s, expires_in_hours=None)
        already = await _account(s, status="suspended", expires_in_hours=-5)
        await s.commit()
    await jobs.expiry_job()
    await jobs.expiry_job()  # idempotent: second run finds nothing active+overdue and emits nothing new
    async with maker() as s:
        st = {a.id: a.status for a in (await s.scalars(select(VpnAccount))).all()}
    assert st[old.id] == "expired" and st[fresh.id] == "active" and st[no_end.id] == "active" and st[already.id] == "suspended"
    events = await _outbox(maker)
    assert [e.dedup_key for e in events] == [f"notify:expired:{old.id}:{notices.period_token(old)}"]
    assert events[0].payload["kind"] == "vpn_expired" and events[0].payload["user_id"] == str(old.user_id)


async def test_near_expiry_job_respects_window_flag_and_dedup(maker):
    async with maker() as s:
        soon = await _account(s, expires_in_hours=10)
        later = await _account(s, expires_in_hours=200)
        done = await _account(s, expires_in_hours=10, notified=True)
        past = await _account(s, expires_in_hours=-1)
        await s.commit()
    await jobs.near_expiry_job()
    await jobs.near_expiry_job()
    async with maker() as s:
        flags = {a.id: a.near_expiry_notified for a in (await s.scalars(select(VpnAccount))).all()}
    assert flags[soon.id] is True and flags[later.id] is False and flags[past.id] is False and flags[done.id] is True
    assert [e.dedup_key for e in await _outbox(maker)] == [f"notify:near-expiry:{soon.id}:{notices.period_token(soon)}"]


async def test_a_renewed_account_is_warned_again_before_its_next_expiry(maker):
    """PG-06 acceptance: purchase -> near expiry -> notice -> renewal -> near expiry again -> a SECOND notice."""
    async with maker() as s:
        acc = await _account(s, expires_in_hours=10)
        await s.commit()
    await jobs.near_expiry_job()
    first = [e.dedup_key for e in await _outbox(maker)]
    assert len(first) == 1 and first[0].startswith(f"notify:near-expiry:{acc.id}:")

    async with maker() as s:  # a successful renewal: new expiry far away, flags reset (what provisioning does)
        row = await s.get(VpnAccount, acc.id)
        row.sold_expires_at = utcnow() + dt.timedelta(days=30)
        notices.reset_for_renewal(row)
        await s.commit()
    await jobs.near_expiry_job()
    assert [e.dedup_key for e in await _outbox(maker)] == first  # nothing to warn about yet

    async with maker() as s:  # ... the renewed package is about to end
        row = await s.get(VpnAccount, acc.id)
        row.sold_expires_at = utcnow() + dt.timedelta(hours=20)
        await s.commit()
    await jobs.near_expiry_job()
    await jobs.near_expiry_job()  # idempotent inside the period
    keys = [e.dedup_key for e in await _outbox(maker)]
    assert len(keys) == 2 and keys[0] == first[0] and keys[1] != keys[0]


async def test_near_expiry_window_is_configurable_through_settings(maker):
    async with maker() as s:
        a = await _account(s, expires_in_hours=100)
        s.add(SystemSetting(key="vpn.near_expiry_hours", value=120))
        await s.commit()
    await jobs.near_expiry_job()
    async with maker() as s:
        assert (await s.get(VpnAccount, a.id)).near_expiry_notified is True


# --- panel health --------------------------------------------------------------------------------------------------


class _Adapter:
    def __init__(self, result, *, sync_close=False, close_fails=False):
        self.result, self.closed, self.sync_close, self.close_fails = result, False, sync_close, close_fails

    async def health_check(self):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def close(self):
        if self.close_fails:
            raise RuntimeError("close failed")
        self.closed = True
        if self.sync_close:
            return None

        async def _c():
            return None

        return _c()


async def test_panel_health_job_records_healthy_unhealthy_error_and_closes_adapters(maker, monkeypatch):
    adapters = {"ok": _Adapter(True), "down": _Adapter(False, sync_close=True), "boom": _Adapter(RuntimeError("timeout"), close_fails=True)}
    monkeypatch.setattr("melorin.modules.panel_integrations.adapters.registry.build_adapter", lambda p: adapters[p.name])
    async with maker() as s:
        for name in (*adapters, "disabled"):
            s.add(Panel(name=name, kind="mock", base_url="http://x", is_enabled=name != "disabled"))
        await s.commit()
    await jobs.panel_health_job()
    async with maker() as s:
        by = {p.name: p for p in (await s.scalars(select(Panel))).all()}
    assert (by["ok"].health_status, by["ok"].last_health_error) == ("healthy", None)
    assert (by["down"].health_status, by["down"].last_health_error) == ("unhealthy", "health check returned false")
    assert by["boom"].health_status == "unhealthy" and "timeout" in by["boom"].last_health_error
    assert by["disabled"].health_status == "unknown" and by["disabled"].last_health_at is None
    assert adapters["ok"].closed and adapters["down"].closed  # sync and async close() both honoured; failing close() is swallowed


async def test_close_adapter_tolerates_adapters_without_close():
    await close_adapter(object())


# --- reconciliation / retention / telegram gc ----------------------------------------------------------------------


async def test_reconciliation_job_runs_reconcile_v2_for_enabled_panels_and_survives_a_failing_one(maker, monkeypatch):
    seen = []

    async def fake(session, panel, **kw):
        seen.append(panel.name)
        if panel.name == "boom":
            raise RuntimeError("panel exploded")
        return reconcile.PanelResult(panel_id=panel.id, checked=3)

    monkeypatch.setattr(reconcile, "reconcile_panel", fake)
    async with maker() as s:
        for name, enabled in (("a", True), ("boom", True), ("z", True), ("off", False)):
            s.add(Panel(name=name, kind="mock", base_url="http://x", is_enabled=enabled))
        await s.commit()
    done = await jobs.reconciliation_job()
    assert sorted(seen) == ["a", "boom", "z"]  # a disabled panel is skipped, one failing panel does not stop the others
    assert done == 6


async def test_privacy_retention_deletes_only_old_expired_codes_and_returns_count(maker):
    now = utcnow()

    def code(created_days_ago, expires_days_ago, tag):
        return VerificationCode(
            purpose="email_login",
            target=tag,
            code_hash=tag,
            created_at=now - dt.timedelta(days=created_days_ago),
            expires_at=now - dt.timedelta(days=expires_days_ago),
        )

    async with maker() as s:
        s.add_all([code(30, 29, "old"), code(30, -1, "still-valid"), code(1, 0, "recent")])
        await s.commit()
    assert await jobs.privacy_retention_job() == 1
    async with maker() as s:
        assert {c.target for c in (await s.scalars(select(VerificationCode))).all()} == {"still-valid", "recent"}
    # retention is configurable and never drops below one day
    async with maker() as s:
        s.add(SystemSetting(key="privacy.verification_code_retention_days", value=0))
        await s.commit()
    assert await jobs.privacy_retention_job() == 0


async def test_telegram_login_gc_job_delegates_to_purge(maker, monkeypatch):
    async def fake_purge(session, *a, **k):
        return 4

    monkeypatch.setattr("melorin.channels.telegram.web.purge_old", fake_purge)
    assert await jobs.telegram_login_gc_job() == 4


# --- backup --------------------------------------------------------------------------------------------------------


def _script(tmp_path, body):
    (tmp_path / "scripts").mkdir()
    sh = tmp_path / "scripts" / "backup_secure.sh"
    sh.write_text("#!/bin/sh\n" + body)
    sh.chmod(sh.stat().st_mode | stat.S_IEXEC)
    return sh


@pytest.fixture
def backup_env(maker, monkeypatch, tmp_path):
    monkeypatch.setenv("MELORIN_PROJECT_ROOT", str(tmp_path))

    async def no_s3(session):
        return {}

    monkeypatch.setattr(integrations, "get_backup_s3", no_s3)
    monkeypatch.setattr(integrations, "backup_s3_ready", lambda cfg: False)
    return tmp_path


async def _runs(maker):
    async with maker() as s:
        return (await s.scalars(select(BackupRun))).all()


async def test_backup_artifact_size_is_read_off_the_event_loop(monkeypatch, tmp_path):
    artifact = tmp_path / "dump.enc"
    artifact.write_bytes(b"backup")
    threads = []
    real_stat = backup_jobs.Path.stat

    def spy(self, *a, **k):
        threads.append(threading.get_ident())
        return real_stat(self, *a, **k)

    monkeypatch.setattr(backup_jobs.Path, "stat", spy)
    assert await backup_jobs._artifact_size(str(artifact)) == 6
    assert threads and threading.get_ident() not in threads


@pytest.mark.parametrize("make", ["missing", "directory", "nul", "denied"])
async def test_backup_artifact_size_is_none_for_anything_but_a_readable_file(monkeypatch, tmp_path, make):
    location = {"missing": str(tmp_path / "gone.enc"), "directory": str(tmp_path), "nul": "a\0b", "denied": str(tmp_path / "x")}[make]
    if make == "denied":

        def deny(self, *a, **k):
            raise PermissionError(13, "denied")

        monkeypatch.setattr(backup_jobs.Path, "stat", deny)
    assert await backup_jobs._artifact_size(location) is None


async def test_backup_job_stays_succeeded_when_the_artifact_cannot_be_stat_ed(maker, backup_env, monkeypatch):
    artifact = backup_env / "dump.enc"
    artifact.write_bytes(b"1")
    _script(backup_env, f"echo {artifact}\n")

    def deny(self, *a, **k):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(backup_jobs.Path, "stat", deny)
    assert await jobs.backup_job() == "succeeded"
    (run,) = await _runs(maker)
    assert (run.status, run.location, run.size) == ("succeeded", str(artifact), None)


async def test_backup_job_timeout_kills_the_script_and_its_children_and_records_a_reason(maker, backup_env, monkeypatch):
    pidfile = backup_env / "child.pid"
    _script(backup_env, f"sleep 60 &\necho $! > {pidfile}\nwait\n")
    monkeypatch.setattr(backup_jobs, "_SCRIPT_TIMEOUT", 1)
    assert await jobs.backup_job() == "failed"
    (run,) = await _runs(maker)
    assert run.status == "failed" and "timed out" in run.details
    child = int(pidfile.read_text())
    for _ in range(50):  # SIGKILL is async; the orphan is reaped by init, so poll for its disappearance
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.1)
    else:
        os.kill(child, signal.SIGKILL)
        pytest.fail("the backup script's child outlived the timeout")


async def test_panel_backup_job_records_a_panel_run_and_main_run_uses_the_default_series(maker, backup_env, monkeypatch):
    artifact = backup_env / "panel.enc"
    artifact.write_bytes(b"abc")
    monkeypatch.setenv("MELORIN_PANEL_BACKUP_PATHS", "/data")
    (backup_env / "scripts").mkdir()
    sh = backup_env / "scripts" / "backup_panel.sh"
    sh.write_text(f"#!/bin/sh\necho {artifact}\n")
    sh.chmod(sh.stat().st_mode | stat.S_IEXEC)
    assert await jobs.panel_backup_job() == "succeeded"
    (run,) = await _runs(maker)
    assert (run.target, run.size) == ("panel", 3) and "panel backup encrypted" in run.details


async def test_backup_job_success_records_artifact_size_and_local_only_note(maker, backup_env):
    artifact = backup_env / "dump.enc"
    artifact.write_bytes(b"x" * 123)
    _script(backup_env, f"echo noise\necho {artifact}\n")
    assert await jobs.backup_job() == "succeeded"
    (run,) = await _runs(maker)
    assert (run.status, run.location, run.size) == ("succeeded", str(artifact), 123) and "local only" in run.details


async def test_backup_job_exit_3_is_partial_with_stderr_tail(maker, backup_env):
    artifact = backup_env / "dump.enc"
    artifact.write_bytes(b"1")
    _script(backup_env, f"echo {artifact}\necho s3 unreachable >&2\nexit 3\n")
    assert await jobs.backup_job() == "partial"
    (run,) = await _runs(maker)
    assert run.status == "partial" and "S3 upload failed" in run.details and "s3 unreachable" in run.details


async def test_backup_job_failure_modes_are_recorded_not_raised(maker, backup_env, caplog):
    _script(backup_env, "echo disk full >&2\nexit 1\n")
    assert await jobs.backup_job() == "failed"
    (run,) = await _runs(maker)
    assert run.status == "failed" and "disk full" in run.details and run.location is None
    assert "backup failed" in caplog.text


async def test_backup_job_missing_script_is_a_recorded_failure(maker, backup_env):
    assert await jobs.backup_job() == "failed"
    (run,) = await _runs(maker)
    assert run.status == "failed" and run.details


async def test_backup_job_passes_offsite_settings_to_the_script_when_s3_is_ready(maker, backup_env, monkeypatch):
    artifact = backup_env / "dump.enc"
    artifact.write_bytes(b"1")
    _script(backup_env, f'echo "$MELORIN_BACKUP_OFFSITE_URI" > {backup_env}/uri\necho {artifact}\n')
    monkeypatch.setattr(integrations, "backup_s3_ready", lambda cfg: True)
    monkeypatch.setattr(integrations, "rclone_env", lambda cfg: {"RCLONE_X": "1"})
    monkeypatch.setattr(integrations, "rclone_uri", lambda cfg: "s3:bucket/path")
    assert await jobs.backup_job() == "succeeded"
    assert (backup_env / "uri").read_text().strip() == "s3:bucket/path"
    (run,) = await _runs(maker)
    assert "copied to S3" in run.details


async def test_backup_job_does_not_send_the_backup_to_an_s3_endpoint_the_outbound_policy_refuses(maker, backup_env, monkeypatch):
    """R-10: the endpoint is checked again at every use; the local backup stays, the run is recorded as partial and says why."""
    artifact = backup_env / "dump.enc"
    artifact.write_bytes(b"1")
    _script(
        backup_env,
        f'echo "uri=[$MELORIN_BACKUP_OFFSITE_URI] key=[$RCLONE_CONFIG_MELORINS3_ACCESS_KEY_ID]" > {backup_env}/seen\necho {artifact}\n',
    )

    async def s3(session):
        return {
            **integrations.BACKUP_S3_DEFAULT,
            "enabled": True,
            "bucket": "b",
            "access_key": "AK",
            "secret_key_enc": "x",
            "endpoint": "https://169.254.169.254",
        }

    monkeypatch.setattr(integrations, "get_backup_s3", s3)
    monkeypatch.setattr(integrations, "backup_s3_ready", lambda cfg: True)  # the fixture says "not ready"; here it is ready
    assert await jobs.backup_job() == "partial"
    assert (backup_env / "seen").read_text().strip() == "uri=[] key=[]"  # no remote, no key reached the script
    (run,) = await _runs(maker)
    assert run.status == "partial" and "S3 copy skipped" in run.details and run.location == str(artifact)


async def test_the_health_job_commits_each_panel_before_reading_the_next(maker, monkeypatch):
    """The capacity write locks a panel's destinations and a reservation waits on that lock: it must not be held while
    another panel is read over the network."""
    commits, seen_at_check = [], []
    real_commit = AsyncSession.commit

    async def commit(self):
        commits.append(1)
        await real_commit(self)

    class Probe(_Adapter):
        async def health_check(self):
            seen_at_check.append(len(commits))
            return True

    async with maker() as s:
        s.add_all([Panel(name=name, kind="mock", base_url="http://x", is_enabled=True) for name in ("a", "b", "c")])
        await s.commit()
    monkeypatch.setattr("melorin.modules.panel_integrations.adapters.registry.build_adapter", lambda p: Probe(True))
    monkeypatch.setattr(AsyncSession, "commit", commit)

    await jobs.panel_health_job()

    assert sorted(set(seen_at_check)) == [0, 1, 2]  # one commit between one panel and the next
