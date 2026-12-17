"""PostgreSQL plumbing shared by backup and restore: URL parsing, a password-file environment, client selection by server major."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess  # noqa: S404 - fixed argv lists only, never a shell
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

from melorin.backup.errors import BackupError

_SCHEMES = {"postgresql", "postgresql+asyncpg", "postgres"}
_ERR_TAIL = 2000


@dataclass(frozen=True)
class DbTarget:
    host: str
    port: int
    user: str
    password: str
    dbname: str

    def with_db(self, dbname: str) -> DbTarget:
        return DbTarget(self.host, self.port, self.user, self.password, dbname)

    def connect_kwargs(self) -> dict[str, object]:
        return {"host": self.host, "port": self.port, "user": self.user, "password": self.password, "database": self.dbname}


def parse_database_url(url: str) -> DbTarget:
    u = urlparse(url)
    if u.scheme not in _SCHEMES or not (u.hostname and u.username and u.path.lstrip("/")):
        raise BackupError("MELORIN_DATABASE_URL must be a complete PostgreSQL URL", code="bad_database_url")
    return DbTarget(u.hostname, u.port or 5432, unquote(u.username), unquote(u.password or ""), u.path.lstrip("/"))


def _escape_pgpass(value: str) -> str:
    return value.replace("\\", "\\\\").replace(":", "\\:")


@contextlib.contextmanager
def pg_environment(target: DbTarget, *, dbname: str | None = None) -> Iterator[dict[str, str]]:
    """Environment for libpq clients. The password goes through a 0600 PGPASSFILE that disappears afterwards: never in argv."""
    db = dbname or target.dbname
    fd, name = tempfile.mkstemp(prefix="melorin-pgpass-")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(":".join(_escape_pgpass(str(x)) for x in (target.host, target.port, "*", target.user, target.password)) + "\n")
        Path(name).chmod(0o600)
        env = dict(os.environ)
        env.update(PGHOST=target.host, PGPORT=str(target.port), PGUSER=target.user, PGDATABASE=db, PGPASSFILE=name)
        env.pop("PGPASSWORD", None)
        yield env
    finally:
        with contextlib.suppress(OSError):
            Path(name).unlink()


def pg_client(name: str, server_major: int | None = None) -> str:
    """Path of a PostgreSQL client tool. The image ships clients 16 AND 17 and plain ``pg_dump`` picks 17, whose dump a 16 server cannot
    restore (restore-drill finding r15), so prefer the binary that matches the SERVER's major version."""
    if server_major:
        candidate = Path(f"/usr/lib/postgresql/{server_major}/bin/{name}")
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which(name)
    if not found:
        raise BackupError(f"required tool '{name}' is not installed", code="tool_missing")
    if server_major:
        # no client of the server's own major is installed: a different one is only acceptable when we can prove it is harmless. A dump made
        # by a NEWER pg_dump carries settings (``SET transaction_timeout``) an older server rejects, and that only shows at restore time,
        # i.e. on the day the backup is needed. Failing here makes the backup itself fail loudly instead.
        major = client_major(found)
        if major is not None and major != server_major:
            raise BackupError(
                f"{name} {major} is the only client found but the server is PostgreSQL {server_major}; a dump from a different major may not "
                f"restore. Install postgresql-client-{server_major} (it is looked up in /usr/lib/postgresql/{server_major}/bin)",
                code="tool_mismatch",
            )
    return found


def client_major(binary: str) -> int | None:
    """Major version a PostgreSQL client binary reports, or ``None`` when it cannot be read."""
    try:
        out = subprocess.run([binary, "--version"], capture_output=True, text=True, check=False, timeout=15).stdout  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"\(PostgreSQL\)\s+(\d+)", out)
    return int(match.group(1)) if match else None


def require_tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise BackupError(f"required tool '{name}' is not installed", code="tool_missing")
    return found


def run_checked(argv: list[str], *, env: dict[str, str] | None = None, what: str, input_bytes: bytes | None = None) -> str:
    """Run a command, return stdout; raise BackupError with the stderr tail when it fails."""
    try:
        proc = subprocess.run(argv, env=env, input=input_bytes, capture_output=True, check=False)  # noqa: S603
    except OSError as exc:
        raise BackupError(f"{what}: cannot start {argv[0]} ({exc})", code="tool_failed") from exc
    if proc.returncode != 0:
        tail = proc.stderr.decode(errors="replace").strip()[-_ERR_TAIL:]
        raise BackupError(f"{what} failed (exit {proc.returncode}): {tail}", code="tool_failed")
    return proc.stdout.decode(errors="replace")
