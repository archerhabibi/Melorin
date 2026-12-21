"""``manifest.json``: the self-description of a bundle, and the public (secret-free) sidecar derived from it.

The manifest is the first member of the tar so ``verify`` and ``restore`` can refuse an incompatible bundle after reading a few KB.
Per-table row counts live ONLY inside the encrypted manifest; the unencrypted sidecar carries totals, never a per-table breakdown.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from melorin.backup.errors import BackupError
from melorin.backup.host import parse_host

FORMAT = "melorin-backup"
FORMAT_VERSION = 2  # 2: the manifest is signed (``manifest.sig``) and carries the checksum of the key file
KINDS = ("scheduled", "manual", "pre-restore", "pre-update")
MANIFEST_NAME = "manifest.json"
DUMP_NAME = "db/melorin.dump"
KEYS_NAME = "keys/encryption.json"
STORAGE_PREFIX = "storage/"
MAX_MANIFEST_BYTES = 8 * 1024 * 1024  # a manifest is a few KB; this only bounds a hostile bundle


def _aware_iso(value: str) -> str:
    """``created_at`` as given, once it is proven to be an ISO-8601 timestamp WITH an offset: restore, import, the catalog's sort and
    retention all compute with it, and a naive one cannot be compared with the aware ``now`` (a crash instead of a refusal)."""
    if dt.datetime.fromisoformat(value).tzinfo is None:
        raise ValueError(f"created_at {value!r} has no timezone offset")
    return value


def _count(value: object, name: str) -> int:
    """``value`` as a non-negative integer, strictly: a float (``Infinity`` raised OverflowError in ``int``), a boolean, a string or a
    negative number is refused, because sizes and counts feed the disk check and the checksum comparison."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer, got {value!r}")
    return value


def _flag(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false, got {value!r}")
    return value


@dataclass(frozen=True)
class Manifest:
    created_at: str  # ISO-8601 UTC, second precision
    kind: str
    app_version: str
    alembic_revision: str
    pg_server_version: str
    dump_sha256: str
    dump_size: int
    row_counts: dict[str, int]
    storage_files: int
    storage_bytes: int
    storage_digest: str
    keys_included: bool
    key_fingerprints: list[str] = field(default_factory=list)  # current key first, then the previous ones
    db_bytes: int = 0  # pg_database_size at backup time: what a restore needs on disk (the dump is compressed; 0 = a bundle without it)
    keys_sha256: str = ""  # sha256 of keys/encryption.json (empty when the bundle carries none): the signature then covers the key file too
    host: dict[str, str] = field(default_factory=dict)  # optional, no secret: store and admin domain of the server; {} = unknown
    note: str | None = None
    format_version: int = FORMAT_VERSION

    def to_json(self) -> bytes:
        body = {"format": FORMAT, **asdict(self)}
        return (json.dumps(body, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()

    @classmethod
    def from_json(cls, raw: bytes) -> Manifest:
        try:
            data = json.loads(raw)
        except (
            ValueError,
            RecursionError,
        ) as exc:  # UnicodeDecodeError is a ValueError; deep nesting raises RecursionError, not ValueError
            raise BackupError("manifest.json is not valid JSON", code="bad_manifest") from exc
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise BackupError("this file is not a Melorin backup bundle", code="bad_manifest")
        version = data.get("format_version")
        if not isinstance(version, int) or version < 1:
            raise BackupError("manifest has no valid format_version", code="bad_manifest")
        if version > FORMAT_VERSION:
            raise BackupError(
                f"bundle format {version} is newer than this Melorin ({FORMAT_VERSION}); update Melorin before restoring it",
                code="bundle_too_new",
            )
        if version < FORMAT_VERSION:
            raise BackupError(
                f"bundle format {version} is not supported any more: backups are signed since format {FORMAT_VERSION}",
                code="bundle_too_old",
            )
        try:
            created_at = _aware_iso(str(data["created_at"]))
            kind = str(data["kind"])
            if kind not in KINDS:
                raise ValueError(f"unknown backup kind {kind!r}")
            return cls(
                created_at=created_at,
                kind=kind,
                app_version=str(data["app_version"]),
                alembic_revision=str(data["alembic_revision"]),
                pg_server_version=str(data["pg_server_version"]),
                dump_sha256=str(data["dump_sha256"]),
                dump_size=_count(data["dump_size"], "dump_size"),
                row_counts={str(k): _count(v, f"row_counts.{k}") for k, v in dict(data["row_counts"]).items()},
                storage_files=_count(data["storage_files"], "storage_files"),
                storage_bytes=_count(data["storage_bytes"], "storage_bytes"),
                storage_digest=str(data["storage_digest"]),
                keys_included=_flag(data["keys_included"], "keys_included"),
                key_fingerprints=[str(x) for x in data.get("key_fingerprints", [])],
                db_bytes=_count(data.get("db_bytes", 0), "db_bytes"),
                keys_sha256=str(data.get("keys_sha256", "")),
                host=parse_host(data.get("host", {})),
                note=None if data.get("note") is None else str(data["note"]),
                format_version=version,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise BackupError(f"manifest is incomplete or malformed ({type(exc).__name__}: {exc})", code="bad_manifest") from exc

    @property
    def rows_total(self) -> int:
        return sum(self.row_counts.values())


def storage_digest(entries: Iterable[tuple[str, int, str]]) -> str:
    """Order-independent digest of ``(relative path, size, sha256)`` triples: one value proves the whole uploaded-files tree."""
    h = hashlib.sha256()
    for path, size, sha in sorted(entries):
        h.update(f"{path}\0{size}\0{sha}\n".encode())
    return h.hexdigest()


def key_fingerprint(key: str) -> str:
    """Short, non-reversible tag of a Fernet key: enough to tell two keys apart, useless for guessing one."""
    return hashlib.sha256(b"melorin-backup-key:" + key.encode()).hexdigest()[:16]


def public_meta(manifest: Manifest, *, file_name: str, bundle_sha256: str, bundle_size: int, pinned: bool = False) -> dict[str, Any]:
    """The unencrypted sidecar: everything an operator needs to list and judge a backup, nothing that is a secret."""
    return {
        "format": FORMAT,
        "format_version": manifest.format_version,
        "file": file_name,
        "created_at": manifest.created_at,
        "kind": manifest.kind,
        "app_version": manifest.app_version,
        "alembic_revision": manifest.alembic_revision,
        "pg_server_version": manifest.pg_server_version,
        "bundle_sha256": bundle_sha256,
        "bundle_size": bundle_size,
        "dump_size": manifest.dump_size,
        "rows_total": manifest.rows_total,
        "storage_files": manifest.storage_files,
        "storage_bytes": manifest.storage_bytes,
        "db_bytes": manifest.db_bytes,
        "keys_included": manifest.keys_included,
        "key_fingerprints": manifest.key_fingerprints[:1],
        "pinned": pinned,
        "note": manifest.note,
    }
