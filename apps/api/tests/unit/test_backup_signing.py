"""A bundle is trusted only when its manifest carries a valid signature of the key the restoring side knows (design D10).

Without it, anyone holding the PUBLIC age recipient could build a bundle whose ``pg_restore`` runs arbitrary SQL as the database superuser.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from melorin.backup import cli, signing
from melorin.backup.bundle import _consume
from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError
from melorin.backup.manifest import FORMAT_VERSION, Manifest, storage_digest

KEY = Ed25519PrivateKey.generate()
PUBLIC = signing.public_bytes(KEY)


def _pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _manifest(keys: bytes | None = None, **over) -> Manifest:
    dump = b"dump"
    base = dict(
        created_at="2026-12-02T02:00:00+00:00",
        kind="manual",
        app_version="0.1.0",
        alembic_revision="0001",
        pg_server_version="16.4",
        dump_sha256=hashlib.sha256(dump).hexdigest(),
        dump_size=len(dump),
        row_counts={"users": 1},
        storage_files=0,
        storage_bytes=0,
        storage_digest=storage_digest([]),
        keys_included=keys is not None,
        keys_sha256=hashlib.sha256(keys).hexdigest() if keys is not None else "",
    )
    base.update(over)
    return Manifest(**base)


def _stream(members) -> io.BytesIO:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    return buf


def _signed(manifest: Manifest | None = None, key: Ed25519PrivateKey = KEY, keys: bytes | None = None):
    manifest = manifest or _manifest(keys)
    raw = manifest.to_json()
    members = [("manifest.json", raw), ("manifest.sig", signing.sign_manifest(key, raw)), ("db/melorin.dump", b"dump")]
    if keys is not None:
        members.append(("keys/encryption.json", keys))
    return members


def _code(members, verify_keys: tuple[bytes, ...] = (PUBLIC,)) -> str:
    with pytest.raises(BackupError) as exc:
        _consume(_stream(members), None, False, verify_keys)
    return exc.value.code


# ---------------------------------------------------------------- the bundle reader
def test_a_bundle_signed_by_the_trusted_key_is_read():
    out = _consume(_stream(_signed()), None, False, (PUBLIC,))
    assert out.signed_by == signing.key_id(PUBLIC) and out.manifest.format_version == FORMAT_VERSION


def test_a_bundle_signed_by_somebody_else_is_refused():
    """The forgery the design is about: valid in every other respect, made with the public recipient, signed with the attacker's own key."""
    assert _code(_signed(key=Ed25519PrivateKey.generate())) == "bundle_unauthentic"


def test_a_bundle_without_a_signature_is_refused():
    raw = _manifest().to_json()
    assert _code([("manifest.json", raw), ("db/melorin.dump", b"dump")]) == "bundle_unauthentic"


def test_a_signature_in_the_wrong_place_is_refused():
    raw = _manifest().to_json()
    members = [("manifest.json", raw), ("db/melorin.dump", b"dump"), ("manifest.sig", signing.sign_manifest(KEY, raw))]
    assert _code(members) == "bundle_unauthentic"


def test_a_manifest_changed_after_signing_is_refused():
    """The attacker keeps a genuine signature and swaps the dump checksum for the checksum of a dump of their own."""
    members = _signed()
    forged = _manifest(dump_sha256=hashlib.sha256(b"evil dump").hexdigest()).to_json()
    members[0] = ("manifest.json", forged)
    assert _code(members) == "bundle_unauthentic"


def test_no_verify_key_means_no_trust():
    assert _code(_signed(), verify_keys=()) == "no_verify_key"


@pytest.mark.parametrize(
    "garbage",
    [b"", b"not json", b"[]", b'{"alg":"ed25519"}', b'{"alg":"rsa","key_id":"x","signature":"AAAA"}', b"[" * 100_000 + b"]" * 100_000],
)
def test_a_malformed_signature_file_is_refused_cleanly(garbage):
    members = _signed()
    members[1] = ("manifest.sig", garbage)
    assert _code(members) == "bundle_unauthentic"


def test_a_signature_that_is_not_base64_is_refused():
    members = _signed()
    body = json.loads(members[1][1])
    body["signature"] = "***not base64***"
    members[1] = ("manifest.sig", json.dumps(body).encode())
    assert _code(members) == "bundle_unauthentic"


def test_the_key_file_is_covered_by_the_signature_through_the_manifest():
    keys = json.dumps({"current": "k"}).encode()
    assert _consume(_stream(_signed(keys=keys)), None, False, (PUBLIC,)).keys == {"current": "k"}
    members = _signed(keys=keys)
    members[-1] = ("keys/encryption.json", json.dumps({"current": "swapped-for-the-attackers-key"}).encode())
    assert _code(members) == "checksum_mismatch"


def test_keys_the_manifest_does_not_declare_are_refused():
    members = _signed()
    members.append(("keys/encryption.json", b"{}"))
    assert _code(members) == "unsafe_bundle"


def test_an_old_bundle_format_is_named_as_such():
    old = json.loads(_manifest().to_json())
    old["format_version"] = FORMAT_VERSION - 1
    with pytest.raises(BackupError) as exc:
        Manifest.from_json(json.dumps(old).encode())
    assert exc.value.code == "bundle_too_old"


# ---------------------------------------------------------------- the key plumbing
def test_the_signing_key_round_trips_through_the_identity_comment(tmp_path: Path):
    identity = tmp_path / "identity.txt"
    identity.write_text(
        f"# created: now\n# public key: age1x\nAGE-SECRET-KEY-1X\n{signing.VERIFY_KEY_LINE} {signing.encode_verify_key(PUBLIC)}\n"
    )
    assert signing.verify_keys_from_identity(identity) == (PUBLIC,)


def test_an_identity_without_the_line_has_no_verify_key(tmp_path: Path):
    identity = tmp_path / "identity.txt"
    identity.write_text("AGE-SECRET-KEY-1X\n")
    assert signing.verify_keys_from_identity(identity) == ()


def test_after_a_key_rotation_the_older_backups_are_still_trusted(tmp_path: Path):
    identity = tmp_path / "identity.txt"
    new_key = Ed25519PrivateKey.generate()
    keys = (PUBLIC, signing.public_bytes(new_key))
    identity.write_text("".join(f"{signing.VERIFY_KEY_LINE} {signing.encode_verify_key(k)}\n" for k in (*keys, PUBLIC)))
    trusted = signing.verify_keys_from_identity(identity)
    assert trusted == keys  # a repeated line counts once
    assert _consume(_stream(_signed()), None, False, trusted).signed_by == signing.key_id(PUBLIC)
    assert _consume(_stream(_signed(key=new_key)), None, False, trusted).signed_by == signing.key_id(keys[1])
    assert _code(_signed(key=Ed25519PrivateKey.generate()), verify_keys=trusted) == "bundle_unauthentic"


@pytest.mark.parametrize("text", ["", "***", base64.b64encode(b"too short").decode(), base64.b64encode(bytes(64)).decode()])
def test_a_bad_verify_key_is_refused(text):
    with pytest.raises(BackupError) as exc:
        signing.parse_verify_key(text)
    assert exc.value.code == "bad_verify_key"


def test_the_configured_verify_key_is_used_when_given():
    cfg = BackupConfig(database_url="", storage_dir=Path("s"), backup_dir=Path("b"), verify_key=signing.encode_verify_key(PUBLIC))
    assert cfg.verify_key_bytes() == PUBLIC
    assert BackupConfig(database_url="", storage_dir=Path("s"), backup_dir=Path("b")).verify_key_bytes() is None


def test_the_environment_names_the_key_files(tmp_path: Path):
    cfg = BackupConfig.from_env(
        {
            "MELORIN_BACKUP_DIR": str(tmp_path),
            "MELORIN_BACKUP_SIGNING_KEY_FILE": "/run/melorin-backup/signing.key",
            "MELORIN_BACKUP_VERIFY_KEY": signing.encode_verify_key(PUBLIC),
        }
    )
    assert cfg.signing_key_file == Path("/run/melorin-backup/signing.key") and cfg.verify_key_bytes() == PUBLIC


def test_load_signing_key(tmp_path: Path):
    path = tmp_path / "signing.key"
    path.write_bytes(_pem(KEY))
    assert signing.public_bytes(signing.load_signing_key(path)) == PUBLIC


@pytest.mark.parametrize(
    "content",
    [None, b"", b"not a pem", _pem(rsa.generate_private_key(public_exponent=65537, key_size=2048))],
    ids=["missing", "empty", "not-a-pem", "rsa-key"],  # the RSA key is random: it must not become part of the test id (xdist)
)
def test_a_missing_empty_or_wrong_signing_key_is_refused(tmp_path: Path, content):
    path = tmp_path / "signing.key"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(BackupError) as exc:
        signing.load_signing_key(path)
    assert exc.value.code in {"no_signing_key", "bad_signing_key"}


def test_no_configured_signing_key_is_refused():
    with pytest.raises(BackupError) as exc:
        signing.load_signing_key(None)
    assert exc.value.code == "no_signing_key"


# ---------------------------------------------------------------- `melorin backup key`
def test_cli_key_prints_a_ready_to_paste_verify_key_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    path = tmp_path / "signing.key"
    path.write_bytes(_pem(KEY))
    cfg = BackupConfig(database_url="", storage_dir=Path("s"), backup_dir=Path("b"), signing_key_file=path)
    assert cli._cmd_key(argparse.Namespace(), cfg) == cli.EXIT_OK
    out = capsys.readouterr().out.strip()
    assert out == f"{signing.VERIFY_KEY_LINE} {signing.encode_verify_key(PUBLIC)}"


def test_cli_key_without_a_signing_key_fails_clearly(tmp_path: Path):
    cfg = BackupConfig(database_url="", storage_dir=Path("s"), backup_dir=Path("b"))
    with pytest.raises(BackupError) as exc:
        cli._cmd_key(argparse.Namespace(), cfg)
    assert exc.value.code == "no_signing_key"
