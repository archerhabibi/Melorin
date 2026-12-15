"""The dedicated backup scheduler (T-R14) and the backup policy: queued requests first, one catch-up per missed slot, panel slot fixed."""

import asyncio
import datetime as dt

import pytest

from melorin.domain.backup_policy import BackupPolicy, is_due, last_slot, next_slot, normalise_times, parse, retry_delay
from melorin.worker import arq_app, backup_main, jobs

UTC = dt.timezone.utc


def at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime(2026, 11, day, hour, minute, tzinfo=UTC)


def test_next_run_is_strictly_in_the_future_and_rolls_over_midnight():
    assert backup_main.next_run(at(10, 2), 2, 0) == at(11, 2)
    assert backup_main.next_run(at(10, 2), 2, 40) == at(10, 2, 40)


def test_slots_wrap_around_midnight():
    times = ("02:00", "14:00")
    assert last_slot(at(10, 1), times) == at(9, 14) and last_slot(at(10, 14), times) == at(10, 14)
    assert next_slot(at(10, 14), times) == at(11, 2) and next_slot(at(10, 1), times) == at(10, 2)


def ran(day: int, hour: int, minute: int = 0) -> tuple[dt.datetime, dt.datetime]:
    """A scheduled run that started then and took a minute."""
    started = at(day, hour, minute)
    return started, started + dt.timedelta(minutes=1)


def test_due_once_per_slot_and_a_missed_slot_is_caught_up():
    policy = BackupPolicy(times=("02:00",))
    assert is_due(at(10, 9), policy)  # a fresh install proves its backups work straight away
    assert is_due(at(10, 9), policy, [ran(9, 2, 1)], at(9, 2, 1))  # the service was down at 02:00
    assert not is_due(at(10, 9), policy, [ran(10, 2, 1)], at(10, 2, 1))
    assert not is_due(at(10, 9), BackupPolicy(enabled=False))


def test_saving_the_policy_does_not_trigger_a_slot_that_is_already_over():
    policy = BackupPolicy(times=("08:00",), updated_at=at(10, 9))
    assert not is_due(at(10, 9, 1), policy, [ran(10, 2)], at(10, 2))
    assert is_due(at(11, 8), policy, [ran(10, 2)], at(10, 2))


def test_a_failed_slot_is_retried_with_a_growing_delay():
    """Review finding: a failed 02:00 run was not tried again until the next slot, up to 24 hours later."""
    policy = BackupPolicy(times=("02:00",))
    first = [ran(10, 2)]  # finished 02:01, no successful backup since the slot
    assert not is_due(at(10, 2, 15), policy, first, at(9, 2))
    assert is_due(at(10, 2, 16), policy, first, at(9, 2))
    second = [*first, ran(10, 2, 16)]  # finished 02:17: now wait 30 minutes
    assert not is_due(at(10, 2, 46), policy, second)
    assert is_due(at(10, 2, 47), policy, second)
    assert [retry_delay(n) // dt.timedelta(minutes=1) for n in (1, 2, 3, 4, 5, 6, 50)] == [15, 30, 60, 120, 240, 240, 240]


def test_a_retry_stops_at_the_first_backup_that_succeeds_and_at_the_next_slot():
    policy = BackupPolicy(times=("02:00",))
    failed = [ran(10, 2)]
    assert not is_due(at(10, 9), policy, failed, at(10, 2, 30))  # somebody ran "back up now" meanwhile: the slot has its backup
    assert is_due(at(11, 2), policy, failed)  # the next slot starts over, without waiting for the delay
    assert not is_due(at(10, 9), BackupPolicy(enabled=False), failed)


def test_an_interrupted_run_counts_as_a_failed_attempt():
    policy = BackupPolicy(times=("02:00",))
    interrupted = [(at(10, 2), None)]  # the container was restarted mid-backup: no end time
    assert not is_due(at(10, 2, 14), policy, interrupted)
    assert is_due(at(10, 2, 15), policy, interrupted)


def test_editing_the_policy_does_not_cancel_the_retry_of_a_failed_run():
    policy = BackupPolicy(times=("02:00",), updated_at=at(10, 2, 5))
    assert is_due(at(10, 2, 16), policy, [ran(10, 2)])


@pytest.mark.parametrize(
    "bad",
    [[], ["24:00"], ["2:00"], ["01:00", "02:00", "03:00", "04:00", "05:00"], "02:00", [2], ["02:00\n"], ["02:00", "02:00\n"], ["02:00 "]],
)
def test_invalid_times_are_refused(bad):
    with pytest.raises(ValueError):
        normalise_times(bad)


def test_a_damaged_stored_policy_falls_back_field_by_field():
    default = BackupPolicy()
    assert parse(None, default) == default
    got = parse({"enabled": "yes", "times": ["13:00", "01:00", "01:00"], "retention_days": 0, "keep_min": True}, default)
    assert got == BackupPolicy(times=("01:00", "13:00"))


def test_worker_no_longer_registers_or_schedules_backups():
    assert jobs.backup_job not in arq_app.WorkerSettings.functions
    assert jobs.panel_backup_job not in arq_app.WorkerSettings.functions
    names = {c.name for c in arq_app.WorkerSettings.cron_jobs}
    assert not {n for n in names if "backup" in n}


def test_a_crashing_step_does_not_stop_the_loop_and_the_panel_slot_still_runs(monkeypatch):
    calls: list[str] = []
    clock = [at(10, 2, 39)]
    stop = asyncio.Event()

    async def recover(now):
        calls.append("recover")

    async def tick(now):
        calls.append("tick")
        raise RuntimeError("dump failed")

    async def panel():
        calls.append("panel")
        stop.set()

    real_wait = asyncio.wait_for

    async def fast(coro, timeout):
        if timeout:  # jump the clock instead of sleeping
            coro.close()
            clock[0] += dt.timedelta(seconds=timeout)
            raise asyncio.TimeoutError
        return await real_wait(coro, timeout)

    monkeypatch.setattr(backup_main, "recover", recover)
    monkeypatch.setattr(backup_main, "tick", tick)
    monkeypatch.setattr(backup_main.jobs, "panel_backup_job", panel)
    monkeypatch.setattr(backup_main.asyncio, "wait_for", fast)
    asyncio.run(backup_main.run_forever(stop, clock=lambda: clock[0]))
    assert calls[0] == "recover" and calls.count("panel") == 1 and calls.count("tick") >= 6
