"""When Melorin backs itself up and how long it keeps the copies (pure rules; stored as one ``system_settings`` row). Times are UTC."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

MAX_RUNS_PER_DAY = 4
RETRY_FIRST = dt.timedelta(minutes=15)  # a failed scheduled backup is tried again after this, doubling ...
RETRY_MAX = dt.timedelta(hours=4)  # ... up to this, so a lasting fault neither loses a day nor floods the admin with notices
RETENTION_DAYS = (1, 3650)
KEEP_MIN = (1, 365)
_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")  # always used with fullmatch: ``$`` would also accept a trailing newline


@dataclass(frozen=True)
class BackupPolicy:
    enabled: bool = True
    times: tuple[str, ...] = ("02:00",)
    retention_days: int = 30
    keep_min: int = 7
    updated_at: dt.datetime | None = None  # a slot that was already over when the policy was saved is not "missed"

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "times": list(self.times),
            "retention_days": self.retention_days,
            "keep_min": self.keep_min,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


def keeps_less(old: BackupPolicy, new: BackupPolicy) -> bool:
    """True when ``new`` lets copies be destroyed, or stops making them, where ``old`` did not: such a change asks for the password."""
    return new.retention_days < old.retention_days or new.keep_min < old.keep_min or (old.enabled and not new.enabled)


def normalise_times(times: object) -> tuple[str, ...]:
    """Sorted, unique ``HH:MM`` values; ValueError when the list is empty, too long or holds anything else."""
    if not isinstance(times, (list, tuple)) or not all(isinstance(t, str) and _TIME.fullmatch(t) for t in times):
        raise ValueError("times must be a list of HH:MM values")
    unique = tuple(sorted(set(times)))
    if not 1 <= len(unique) <= MAX_RUNS_PER_DAY:
        raise ValueError(f"choose 1 to {MAX_RUNS_PER_DAY} times a day")
    return unique


def parse(raw: object, default: BackupPolicy) -> BackupPolicy:
    """Read a stored value; a missing or damaged field falls back to the default so backups never stop over a bad row."""
    if not isinstance(raw, Mapping):
        return default

    def number(key: str, bounds: tuple[int, int], fallback: int) -> int:
        value = raw.get(key)
        return value if type(value) is int and bounds[0] <= value <= bounds[1] else fallback

    try:
        times = normalise_times(raw.get("times"))
    except ValueError:
        times = default.times
    try:
        updated = dt.datetime.fromisoformat(str(raw["updated_at"]))
    except (KeyError, ValueError):
        updated = None
    enabled = raw.get("enabled")
    return BackupPolicy(
        enabled=enabled if isinstance(enabled, bool) else default.enabled,
        times=times,
        retention_days=number("retention_days", RETENTION_DAYS, default.retention_days),
        keep_min=number("keep_min", KEEP_MIN, default.keep_min),
        updated_at=updated,
    )


def _slots(day: dt.date, times: tuple[str, ...]) -> list[dt.datetime]:
    return [dt.datetime.combine(day, dt.time(int(t[:2]), int(t[3:])), tzinfo=dt.timezone.utc) for t in times]


def last_slot(now: dt.datetime, times: tuple[str, ...]) -> dt.datetime:
    """The newest slot at or before ``now``."""
    candidates = _slots(now.date() - dt.timedelta(days=1), times) + _slots(now.date(), times)
    return max(s for s in candidates if s <= now)


def next_slot(now: dt.datetime, times: tuple[str, ...]) -> dt.datetime:
    candidates = _slots(now.date(), times) + _slots(now.date() + dt.timedelta(days=1), times)
    return min(s for s in candidates if s > now)


def retry_delay(failed: int) -> dt.timedelta:
    """How long to wait after the ``failed``-th failed attempt of one slot: 15m, 30m, 1h, 2h, then every 4h."""
    return min(RETRY_FIRST * 2 ** min(max(failed, 1) - 1, 10), RETRY_MAX)


def is_due(
    now: dt.datetime,
    policy: BackupPolicy,
    scheduled: Sequence[tuple[dt.datetime, dt.datetime | None]] = (),
    last_success: dt.datetime | None = None,
) -> bool:
    """Stateless and restart-safe. ``scheduled`` holds ``(started, finished)`` of the recent scheduled runs, whatever their outcome;
    ``last_success`` is when the newest successful backup of any kind started.

    The newest slot gets one scheduled run (a slot missed while the service was down is caught up once). When that run did not produce a
    backup (it failed, or was interrupted) it is tried again after ``retry_delay`` until some backup taken since the slot has succeeded.
    """
    if not policy.enabled:
        return False
    slot = last_slot(now, policy.times)
    attempts = [(started, finished) for started, finished in scheduled if started >= slot]
    if not attempts:
        return policy.updated_at is None or slot > policy.updated_at
    if last_success is not None and last_success >= slot:
        return False
    newest = max(finished or started for started, finished in attempts)
    return now - newest >= retry_delay(len(attempts))
