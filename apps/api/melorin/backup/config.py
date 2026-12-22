"""Everything the engine needs, as a plain value object so tests (and one-off containers) never depend on the global settings."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from melorin.backup.errors import BackupError
from melorin.backup.host import host_from_env


POLICY_FILE = ".policy.json"  # retention chosen in the admin panel, mirrored next to the backups so the engine needs no application DB


def write_policy_file(backup_dir: Path, *, retention_days: int, keep_min: int) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    tmp = backup_dir / (POLICY_FILE + ".part")
    tmp.write_text(json.dumps({"retention_days": retention_days, "keep_min": keep_min}) + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(backup_dir / POLICY_FILE)


def _read_policy_file(backup_dir: Path) -> dict[str, int]:
    try:
        data = json.loads((backup_dir / POLICY_FILE).read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if k in ("retention_days", "keep_min") and type(v) is int and v >= 1}
    except (OSError, ValueError, AttributeError, RecursionError):
        return {}


@dataclass(frozen=True)
class BackupConfig:
    database_url: str
    storage_dir: Path
    backup_dir: Path
    recipient_file: Path | None = None
    signing_key_file: Path | None = None  # PRIVATE Ed25519 key that signs every bundle (stays on the backup server)
    verify_key: str = ""  # base64 PUBLIC key a restore checks signatures against; default: the line in the age identity file
    encryption_key: str = ""
    encryption_key_previous: tuple[str, ...] = ()
    include_keys: bool = True
    jwt_secret: str = ""
    retention_days: int = 30
    keep_min: int = 7
    safety_retention_days: int = 14
    safety_keep_min: int = 2
    offsite_uri: str = ""
    redis_url: str = ""
    project_root: Path | None = None  # where alembic.ini lives; default = parent of the melorin package
    host_domain: str = ""  # MELORIN_DOMAIN and MELORIN_ADMIN_DOMAIN of THIS server: noted in every backup, compared at a restore
    host_admin_domain: str = ""

    def __post_init__(self) -> None:
        # An operator may read 0 as "no limit", and ``catalog.prune`` reads it as "nothing is protected": with ``keep_min`` 0 every backup older
        # than the retention goes, including the last ones when the scheduler has stalled (that is the case ``keep_min`` exists for). The panel
        # refuses these values (``domain.backup_policy``); the engine reads its own environment, so it has to refuse them itself.
        for field_name, value in (("retention_days", self.retention_days), ("keep_min", self.keep_min)):
            if value < 1:
                raise BackupError(
                    f"MELORIN_BACKUP_{field_name.upper()} must be at least 1 (it is {value}): 0 or less would let retention delete every backup",
                    code="bad_config",
                )

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> BackupConfig:
        """Read the engine's own ``MELORIN_*`` variables straight from the environment.

        Deliberately NOT through ``melorin.core.config.Settings``: disaster recovery must work on a machine whose application settings
        are incomplete or broken (a restore drill runner has no JWT secret, a new server has no bot tokens yet). The defaults below are
        the same as ``Settings``; ``tests/contracts/test_backup_config_defaults.py`` keeps them from drifting.
        """
        env = os.environ if environ is None else environ

        def get(name: str, default: str = "") -> str:
            return env.get("MELORIN_" + name, default).strip()

        def number(name: str, default: int) -> int:
            raw = get(name)
            try:
                return int(raw) if raw else default
            except ValueError as exc:
                raise BackupError(f"MELORIN_{name} must be a whole number", code="bad_config") from exc

        previous = tuple(k.strip() for k in get("ENCRYPTION_KEY_PREVIOUS").split(",") if k.strip())
        recipient = get("BACKUP_RECIPIENT_FILE")
        signing_key = get("BACKUP_SIGNING_KEY_FILE")
        backup_dir = Path(get("BACKUP_DIR", "./var/backups"))
        policy = _read_policy_file(backup_dir)
        return cls(
            database_url=get("DATABASE_URL"),
            storage_dir=Path(get("STORAGE_DIR", "./var/storage")),
            backup_dir=backup_dir,
            recipient_file=Path(recipient) if recipient else None,
            signing_key_file=Path(signing_key) if signing_key else None,
            verify_key=get("BACKUP_VERIFY_KEY"),
            encryption_key=get("ENCRYPTION_KEY"),
            encryption_key_previous=previous,
            jwt_secret=get("JWT_SECRET"),
            include_keys=get("BACKUP_INCLUDE_KEYS", "true").lower() not in {"0", "false", "no", "off"},
            retention_days=policy.get("retention_days", number("BACKUP_RETENTION_DAYS", 30)),
            keep_min=policy.get("keep_min", number("BACKUP_KEEP_MIN", 7)),
            offsite_uri=get("BACKUP_OFFSITE_URI"),
            redis_url=get("REDIS_URL", "redis://localhost:6379/0"),
            host_domain=get("DOMAIN"),
            host_admin_domain=get("ADMIN_DOMAIN"),
        )

    def host(self) -> dict[str, str]:
        """This server's store and admin domains, as far as they are valid host names (what a backup records, what a restore compares)."""
        return host_from_env(self.host_domain, self.host_admin_domain)

    def verify_key_bytes(self) -> bytes | None:
        """The explicitly configured verify key (``MELORIN_BACKUP_VERIFY_KEY``), or ``None``: the identity file is then asked."""
        from melorin.backup.signing import parse_verify_key

        return parse_verify_key(self.verify_key) if self.verify_key else None

    def require_recipients(self) -> Path:
        path = self.recipient_file
        if path is None or not path.is_file() or path.stat().st_size == 0:
            raise BackupError("backup recipient file is missing or empty (MELORIN_BACKUP_RECIPIENT_FILE)", code="no_recipients")
        if not os.access(path, os.R_OK):  # seen on a real stack: a 0600 file owned by root, read by the non-root backup user
            raise BackupError(
                f"backup recipient file {path} exists but this process cannot read it; it only holds a PUBLIC key, so mode 0644 is fine",
                code="no_recipients",
            )
        return path
