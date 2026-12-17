"""Cross-process locks on the backup folder (``flock``): the scheduler, a ``melorin backup now`` and a restore share one volume.

``create`` guards bundle creation and retention; ``restore`` guards everything that swaps or drops databases. A crashed holder releases
its lock automatically because the kernel drops ``flock`` with the file descriptor.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path

from melorin.backup.errors import BackupError

DEFAULT_WAIT = 600.0
_POLL = 0.2


@contextlib.asynccontextmanager
async def hold(backup_dir: Path, name: str, *, wait: float = DEFAULT_WAIT) -> AsyncIterator[None]:
    backup_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(backup_dir / f".{name}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise BackupError(f"another {name} operation is still running on this server; try again later", code="busy") from None
                await asyncio.sleep(_POLL)
        yield
    finally:
        os.close(fd)  # closing the descriptor releases the lock
