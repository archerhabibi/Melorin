"""Request and response shapes of the backup screen."""

from __future__ import annotations

import datetime as dt
import uuid

from pydantic import BaseModel, Field

from melorin.domain.backup_policy import KEEP_MIN, MAX_RUNS_PER_DAY, RETENTION_DAYS


class BackupPolicyOut(BaseModel):
    enabled: bool
    times: list[str]  # HH:MM, UTC
    retention_days: int
    keep_min: int


class BackupPolicyIn(BaseModel):
    enabled: bool
    times: list[str] = Field(min_length=1, max_length=MAX_RUNS_PER_DAY)
    retention_days: int = Field(ge=RETENTION_DAYS[0], le=RETENTION_DAYS[1])
    keep_min: int = Field(ge=KEEP_MIN[0], le=KEEP_MIN[1])
    password: str | None = Field(None, max_length=128)  # required when the change keeps less (retention, minimum, switching off)


class BackupItemOut(BaseModel):
    name: str
    created_at: dt.datetime
    kind: str
    size: int
    app_version: str
    alembic_revision: str
    rows_total: int
    storage_files: int
    keys_included: bool
    pinned: bool
    note: str | None
    present: bool


class BackupRunOut(BaseModel):
    id: uuid.UUID
    status: str  # queued | running | succeeded | partial | failed
    kind: str
    size: int | None
    file_name: str | None
    note: str | None
    details: str | None
    created_at: dt.datetime
    finished_at: dt.datetime | None


class BackupOverviewOut(BaseModel):
    items: list[BackupItemOut]
    policy: BackupPolicyOut
    next_run_at: dt.datetime | None
    runs: list[BackupRunOut]
    service_alive: bool
    restore_pending: bool
    free_bytes: int
    used_bytes: int
    offsite_enabled: bool


class BackupNoteIn(BaseModel):
    note: str | None = Field(None, max_length=200)


class BackupPinIn(BaseModel):
    pinned: bool
    password: str | None = Field(None, max_length=128)  # required to UNPIN: retention may then delete the file


class BackupPasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class BackupVerifyOut(BaseModel):
    ok: bool
    error: str | None


class BackupDownloadLinkOut(BaseModel):
    url: str
    expires_in: int
