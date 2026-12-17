"""Load and save the backup policy, and mirror its retention numbers into the backup folder for the standalone engine."""

from __future__ import annotations

import dataclasses
import logging
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from melorin.backup.config import write_policy_file
from melorin.core import settings_store
from melorin.core.config import get_settings
from melorin.core.db import utcnow
from melorin.domain.backup_policy import BackupPolicy, parse

SETTING_KEY = "backup.policy"
log = logging.getLogger("melorin.backup")


def default_policy() -> BackupPolicy:
    s = get_settings()
    return BackupPolicy(retention_days=s.backup_retention_days, keep_min=s.backup_keep_min)


async def load(session: AsyncSession) -> BackupPolicy:
    return parse(await settings_store.get(session, SETTING_KEY), default_policy())


async def save(session: AsyncSession, policy: BackupPolicy) -> BackupPolicy:
    """Queue the new value (the caller commits) and return it with its ``updated_at``."""
    stamped = dataclasses.replace(policy, updated_at=utcnow())
    await settings_store.set_value(session, SETTING_KEY, stamped.as_dict())
    return stamped


def mirror(policy: BackupPolicy) -> None:
    """``melorin backup prune`` and a CLI backup run without the database settings; they read this file. Best effort."""
    try:
        write_policy_file(Path(get_settings().backup_dir), retention_days=policy.retention_days, keep_min=policy.keep_min)
    except OSError as exc:
        log.warning("could not write the backup policy file: %s", exc)
