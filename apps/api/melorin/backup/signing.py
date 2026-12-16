"""Who made this bundle: an Ed25519 signature over ``manifest.json`` (design D10).

age gives confidentiality only. The public recipient (``recipients.txt``) is not a secret and travels with the off-site copies, so whoever
holds it can build a bundle that the identity decrypts. Restoring such a bundle runs ``pg_restore`` as the database superuser, i.e. it
runs arbitrary SQL. A restore therefore trusts a bundle only when it carries a signature made with the private signing key that stays on
the server that makes the backups, and that is checked against a PUBLIC verify key the operator keeps next to the age identity (a
``# melorin-backup-verify-key: <base64>`` comment line in the identity file, which age ignores; one line per signing key ever used, so
rotating the key keeps older backups restorable) or passes explicitly.

The signature covers the manifest, and the manifest covers every other member (dump checksum, uploaded-files digest, key-file checksum),
so one signature authenticates the whole bundle. It is checked as soon as the manifest has been read, before anything else is parsed
or written.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from melorin.backup.errors import BackupError

SIG_NAME = "manifest.sig"
VERIFY_KEY_LINE = "# melorin-backup-verify-key:"
ALGORITHM = "ed25519"
MAX_SIG_BYTES = 4096
_CONTEXT = b"melorin-backup-manifest\x00v2\x00"  # domain separation: this signature can never be mistaken for one made for something else


def key_id(public: bytes) -> str:
    """Short tag of a verify key, to tell two keys apart in a message."""
    return hashlib.sha256(b"melorin-backup-verify-key:" + public).hexdigest()[:16]


def public_bytes(key: Ed25519PrivateKey | Ed25519PublicKey) -> bytes:
    pub = key.public_key() if isinstance(key, Ed25519PrivateKey) else key
    return pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def encode_verify_key(public: bytes) -> str:
    return base64.b64encode(public).decode()


def parse_verify_key(text: str) -> bytes:
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BackupError("the backup verify key is not valid base64", code="bad_verify_key") from exc
    if len(raw) != 32:
        raise BackupError("the backup verify key must be a 32-byte Ed25519 public key in base64", code="bad_verify_key")
    return raw


def verify_keys_from_identity(identity: Path) -> tuple[bytes, ...]:
    """The verify keys kept as comment lines in the age identity file (one per signing key this installation ever had), maybe none."""
    try:
        text = identity.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()  # age reports an unreadable identity itself
    found = dict.fromkeys(line[len(VERIFY_KEY_LINE) :].strip() for line in text.splitlines() if line.startswith(VERIFY_KEY_LINE))
    return tuple(parse_verify_key(value) for value in found)


def load_signing_key(path: Path | None) -> Ed25519PrivateKey:
    """The server-side private key (an unencrypted PEM, made by ``openssl genpkey -algorithm ed25519``)."""
    if path is None or not path.is_file() or path.stat().st_size == 0:
        raise BackupError(
            "backup signing key is missing or empty (MELORIN_BACKUP_SIGNING_KEY_FILE); backups are signed so that a restore can tell them from forgeries",
            code="no_signing_key",
        )
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BackupError(
            f"backup signing key {path} cannot be read ({exc.strerror}); the backup user must be able to read it", code="no_signing_key"
        ) from exc
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise BackupError(f"backup signing key {path} is not an unencrypted PEM private key", code="bad_signing_key") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise BackupError(f"backup signing key {path} must be an Ed25519 key", code="bad_signing_key")
    return key


def sign_manifest(key: Ed25519PrivateKey, manifest: bytes) -> bytes:
    """The content of the ``manifest.sig`` member."""
    body = {
        "alg": ALGORITHM,
        "key_id": key_id(public_bytes(key)),
        "signature": base64.b64encode(key.sign(_CONTEXT + manifest)).decode(),
    }
    return (json.dumps(body, sort_keys=True, indent=2) + "\n").encode()


def check_signature(member: bytes, manifest: bytes, verify_keys: tuple[bytes, ...]) -> str:
    """Return the id of the trusted key that signed ``manifest``; raise ``bundle_unauthentic`` unless ``member`` proves one did."""
    try:
        body = json.loads(member)
        algorithm, signer, signature = body["alg"], body["key_id"], base64.b64decode(body["signature"], validate=True)
    except (ValueError, RecursionError, KeyError, TypeError) as exc:  # binascii.Error and UnicodeDecodeError are ValueErrors
        raise BackupError("this backup is not authentic: its signature file is malformed", code="bundle_unauthentic") from exc
    if algorithm != ALGORITHM:
        raise BackupError(
            f"this backup is not authentic: unsupported signature algorithm {str(algorithm)[:20]!r}", code="bundle_unauthentic"
        )
    trusted = {key_id(public): public for public in verify_keys}
    if not isinstance(signer, str) or signer not in trusted:
        raise BackupError(
            f"this backup was signed by another key (id {str(signer)[:32]!r}) than the ones this restore trusts ({', '.join(trusted)}); "
            "it was not made by this installation, or the identity file lacks its verify key",
            code="bundle_unauthentic",
        )
    try:
        Ed25519PublicKey.from_public_bytes(trusted[signer]).verify(signature, _CONTEXT + manifest)
    except (InvalidSignature, ValueError) as exc:
        raise BackupError(
            "this backup is not authentic: the signature does not match its manifest (forged or altered)", code="bundle_unauthentic"
        ) from exc
    return signer
