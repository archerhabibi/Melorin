"""Reading a bundle: age-decrypt -> tar stream -> manifest first -> its signature -> every component hashed against the manifest.

The same reader serves ``verify`` (hash only, nothing written) and ``restore`` (components extracted into a work directory), so what
``verify`` proves is exactly what ``restore`` will consume.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import subprocess  # noqa: S404 - fixed argv lists only, never a shell
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from melorin.backup import signing
from melorin.backup.errors import BackupError
from melorin.backup.manifest import (
    DUMP_NAME,
    KEYS_NAME,
    MANIFEST_NAME,
    MAX_MANIFEST_BYTES,
    STORAGE_PREFIX,
    Manifest,
    storage_digest,
)
from melorin.backup.pg import require_tool

_CHUNK = 1024 * 1024
_MAX_KEYS_BYTES = 1024 * 1024
_DISK_FULL = (errno.ENOSPC, errno.EDQUOT)


@dataclass
class BundleContents:
    manifest: Manifest
    dump_path: Path | None = None
    storage_dir: Path | None = None
    keys: dict[str, object] | None = None
    storage_entries: list[tuple[str, int, str]] = field(default_factory=list)
    signed_by: str = ""  # id of the verify key the signature was checked against


def safe_relative(name: str) -> str:
    """A tar member name is untrusted input: refuse absolute paths, ``..``, ``.``, empty parts and anything that is not plain.

    The RAW string is judged (``PurePosixPath`` would silently normalise ``a//b`` and ``./a`` into something that looks fine)."""
    if not name or name.startswith("/") or "\\" in name or "\0" in name or any(part in ("", ".", "..") for part in name.split("/")):
        raise BackupError(f"unsafe path inside the bundle: {name!r}", code="unsafe_bundle")
    return name


def _copy_hashed(src, dst, expected_size: int) -> tuple[str, int]:  # noqa: ANN001 - binary file objects
    h = hashlib.sha256()
    total = 0
    while True:
        chunk = src.read(_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        h.update(chunk)
        if dst is not None:
            dst.write(chunk)
    if total != expected_size:
        raise BackupError("bundle member is shorter than its tar header says (truncated bundle)", code="bundle_truncated")
    return h.hexdigest(), total


def _decrypt_error(returncode: int, stderr: str) -> BackupError:
    text = stderr.strip()[-1500:]
    if "no identity matched" in text or "incorrect passphrase" in text:
        return BackupError("this age identity cannot decrypt the backup (wrong key file)", code="identity_mismatch")
    return BackupError(f"age could not decrypt the bundle (exit {returncode}): {text}", code="decrypt_failed")


def read_bundle(
    bundle: Path, identity: Path, dest: Path | None = None, *, extract_storage: bool = True, verify_key: bytes | None = None
) -> BundleContents:
    """Decrypt and fully verify ``bundle``. With ``dest`` the dump and (optionally) the storage files are written under it;
    without ``dest`` everything is only hashed. Raises BackupError on any mismatch; never returns an unverified result.

    ``verify_key`` is the public Ed25519 key the manifest's signature must match; without it the ``# melorin-backup-verify-key:`` line
    of the identity file is used. A bundle is never read without one: age alone does not say who made the file."""
    age = require_tool("age")
    if not identity.is_file():
        raise BackupError(f"age identity file not found: {identity}", code="identity_missing")
    if verify_key is None:
        verify_key = signing.verify_key_from_identity(
            identity
        )  # may still be None: judged in ``_consume``, after age accepted the identity
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen([age, "--decrypt", "--identity", str(identity), str(bundle)], stdout=subprocess.PIPE, stderr=err)  # noqa: S603
        try:
            contents = _consume(proc.stdout, dest, extract_storage, verify_key)
        except (tarfile.TarError, EOFError, OSError) as exc:
            proc.kill()
            proc.wait()
            if isinstance(exc, OSError) and exc.errno in _DISK_FULL:  # our own write failed: the bundle itself says nothing about it
                raise BackupError(
                    "the disk is full while the backup was being unpacked; free some space and run it again", code="disk_full"
                ) from exc
            err.seek(0)
            if proc.returncode not in (0, None) and err.read():
                err.seek(0)
                raise _decrypt_error(proc.returncode, err.read().decode(errors="replace")) from exc
            raise BackupError(f"bundle is damaged or truncated ({type(exc).__name__}: {exc})", code="bundle_damaged") from exc
        except BackupError:
            proc.kill()
            proc.wait()
            raise
        finally:
            if proc.stdout:
                proc.stdout.close()
        rc = proc.wait()
        if rc != 0:
            err.seek(0)
            raise _decrypt_error(rc, err.read().decode(errors="replace"))
    return contents


def _consume(stream, dest: Path | None, extract_storage: bool, verify_key: bytes | None) -> BundleContents:  # noqa: ANN001, C901
    with tarfile.open(fileobj=stream, mode="r|") as tar:
        first = tar.next()
        if first is None or first.name != MANIFEST_NAME or not first.isreg():
            raise BackupError("not a Melorin backup: manifest.json is not the first member", code="bad_manifest")
        if first.size > MAX_MANIFEST_BYTES:
            raise BackupError("manifest.json is implausibly large", code="bad_manifest")
        reader = tar.extractfile(first)
        manifest_raw = reader.read() if reader else b""
        # the signature comes second and is judged BEFORE the manifest is parsed or anything else is read or written
        if verify_key is None:  # only now: a wrong age identity must still be reported as a wrong identity
            raise BackupError(
                f"cannot tell who made this backup: the age identity file has no '{signing.VERIFY_KEY_LINE} <base64>' line and no verify key was given "
                "(MELORIN_BACKUP_VERIFY_KEY or --verify-key). `melorin backup key` prints the key; add that line to your copy of the identity file",
                code="no_verify_key",
            )
        signature = tar.next()
        if signature is None or signature.name != signing.SIG_NAME or not signature.isreg() or signature.size > signing.MAX_SIG_BYTES:
            raise BackupError(
                "this backup is not signed (manifest.sig is not its second member): it was made by an older Melorin, or not by this installation",
                code="bundle_unauthentic",
            )
        sig_reader = tar.extractfile(signature)
        signing.check_signature(sig_reader.read() if sig_reader else b"", manifest_raw, verify_key)
        manifest = Manifest.from_json(manifest_raw)
        out = BundleContents(manifest=manifest, signed_by=signing.key_id(verify_key))
        seen_dump = False
        seen_paths: set[str] = set()  # one entry per path: a second one would silently overwrite the first while the manifest counts both
        for member in tar:
            if member is first or member is signature:  # TarFile.__iter__ replays the members already consumed by next()
                continue
            if not member.isreg():
                raise BackupError(f"unexpected non-file member in bundle: {member.name!r}", code="unsafe_bundle")
            src = tar.extractfile(member)
            if src is None:
                raise BackupError(f"cannot read bundle member {member.name!r}", code="bundle_damaged")
            if member.name == DUMP_NAME:
                if seen_dump:
                    raise BackupError("bundle contains two database dumps", code="unsafe_bundle")
                seen_dump = True
                target = None
                if dest is not None:
                    dest.mkdir(parents=True, exist_ok=True)
                    out.dump_path = dest / "melorin.dump"
                    target = out.dump_path.open("wb")
                try:
                    sha, size = _copy_hashed(src, target, member.size)
                finally:
                    if target:
                        target.close()
                if sha != manifest.dump_sha256 or size != manifest.dump_size:
                    raise BackupError("database dump does not match the manifest checksum", code="checksum_mismatch")
            elif member.name == KEYS_NAME:
                if out.keys is not None:
                    raise BackupError("bundle contains two key files", code="unsafe_bundle")
                if not manifest.keys_included:
                    raise BackupError("bundle carries encryption keys the manifest does not declare", code="unsafe_bundle")
                if member.size > _MAX_KEYS_BYTES:
                    raise BackupError("key file is implausibly large", code="unsafe_bundle")
                raw_keys = src.read()
                if hashlib.sha256(raw_keys).hexdigest() != manifest.keys_sha256:
                    raise BackupError("the key file does not match the manifest checksum", code="checksum_mismatch")
                try:
                    out.keys = json.loads(raw_keys)
                except (ValueError, RecursionError) as exc:
                    raise BackupError("keys/encryption.json is not valid JSON", code="bad_keys") from exc
            elif member.name.startswith(STORAGE_PREFIX):
                rel = safe_relative(member.name[len(STORAGE_PREFIX) :])
                if rel in seen_paths:
                    raise BackupError(f"bundle lists the uploaded file {rel!r} twice", code="unsafe_bundle")
                seen_paths.add(rel)
                target = None
                path = None
                if dest is not None and extract_storage:
                    out.storage_dir = dest / "storage"
                    path = out.storage_dir / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    target = path.open("wb")
                try:
                    sha, size = _copy_hashed(src, target, member.size)
                finally:
                    if target:
                        target.close()
                if path is not None:
                    os.chmod(path, 0o600)
                out.storage_entries.append((rel, size, sha))
            else:
                raise BackupError(f"unknown member in bundle: {member.name!r}", code="unsafe_bundle")
    if not seen_dump:
        raise BackupError("bundle has no database dump", code="bundle_damaged")
    files = len(out.storage_entries)
    total = sum(s for _, s, _ in out.storage_entries)
    if files != manifest.storage_files or total != manifest.storage_bytes or storage_digest(out.storage_entries) != manifest.storage_digest:
        raise BackupError("uploaded files do not match the manifest (missing, extra or altered files)", code="checksum_mismatch")
    if manifest.keys_included and out.keys is None:
        raise BackupError("manifest promises encryption keys but the bundle has none", code="bundle_damaged")
    if not manifest.keys_included and out.keys is not None:
        raise BackupError("bundle carries encryption keys the manifest does not declare", code="unsafe_bundle")
    if extract_storage and dest is not None and out.storage_dir is None:
        out.storage_dir = dest / "storage"
        out.storage_dir.mkdir(parents=True, exist_ok=True)
    return out
