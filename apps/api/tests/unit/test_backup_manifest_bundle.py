"""Pure (no PostgreSQL) checks of the bundle format: manifest validation, path safety, key fingerprints, the secret-free sidecar."""

import json

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from melorin.backup import signing
from melorin.backup.bundle import safe_relative
from melorin.backup.errors import BackupError
from melorin.backup.manifest import FORMAT, FORMAT_VERSION, Manifest, key_fingerprint, public_meta, storage_digest


def _manifest(**over):
    base = dict(
        created_at="2026-12-02T02:00:00+00:00",
        kind="scheduled",
        app_version="0.1.0",
        alembic_revision="0001",
        pg_server_version="16.4",
        dump_sha256="a" * 64,
        dump_size=10,
        row_counts={"users": 3, "orders": 5},
        storage_files=2,
        storage_bytes=20,
        storage_digest="d" * 64,
        keys_included=True,
        key_fingerprints=["abc", "def"],
    )
    base.update(over)
    return Manifest(**base)


def test_manifest_round_trips_and_is_deterministic():
    m = _manifest(note="ünïcode")
    assert Manifest.from_json(m.to_json()) == m
    assert m.to_json() == _manifest(note="ünïcode").to_json()


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda d: d.update(format="something-else"), "bad_manifest"),
        (lambda d: d.update(format_version=FORMAT_VERSION + 1), "bundle_too_new"),
        (lambda d: d.update(format_version="1"), "bad_manifest"),
        (lambda d: d.pop("dump_sha256"), "bad_manifest"),
        (lambda d: d.update(row_counts={"users": "many"}), "bad_manifest"),
        (lambda d: d.update(created_at="2026-12-02T02:00:00"), "bad_manifest"),  # no timezone offset
        (lambda d: d.update(created_at="yesterday"), "bad_manifest"),
        (lambda d: d.update(kind="surprise"), "bad_manifest"),
    ],
)
def test_manifest_rejects_foreign_new_or_incomplete_input(mutate, code):
    data = json.loads(_manifest().to_json())
    mutate(data)
    with pytest.raises(BackupError) as exc:
        Manifest.from_json(json.dumps(data).encode())
    assert exc.value.code == code


def test_manifest_rejects_garbage():
    for raw in (b"", b"not json", b"[]", b"\xff\xfe", b"[" * 100_000 + b"]" * 100_000):  # the last one raises RecursionError in json
        with pytest.raises(BackupError):
            Manifest.from_json(raw)


@pytest.mark.parametrize("name", ["../etc/passwd", "/abs/path", "a/../../b", "a//b", "", ".", "a\\b", "a\0b", "./a"])
def test_unsafe_member_names_are_refused(name):
    with pytest.raises(BackupError) as exc:
        safe_relative(name)
    assert exc.value.code == "unsafe_bundle"


def test_plain_member_names_pass():
    assert safe_relative("aa/0123abcd") == "aa/0123abcd"


def test_storage_digest_is_order_independent_and_sensitive():
    a, b = ("aa/1", 3, "x" * 64), ("bb/2", 4, "y" * 64)
    assert storage_digest([a, b]) == storage_digest([b, a])
    assert storage_digest([a, b]) != storage_digest([a, ("bb/2", 4, "z" * 64)])
    assert storage_digest([a]) != storage_digest([("aa/1", 4, "x" * 64)])


def test_key_fingerprint_is_short_stable_and_not_the_key():
    assert key_fingerprint("secret-key") == key_fingerprint("secret-key") != key_fingerprint("other")
    assert len(key_fingerprint("secret-key")) == 16 and "secret" not in key_fingerprint("secret-key")


def test_public_meta_carries_no_secret_and_no_per_table_counts():
    m = _manifest()
    meta = public_meta(m, file_name="melorin-x.mbk.age", bundle_sha256="b" * 64, bundle_size=99)
    text = json.dumps(meta)
    assert meta["format"] == FORMAT and meta["rows_total"] == 8 and meta["key_fingerprints"] == ["abc"]
    assert "users" not in text and "orders" not in text and "row_counts" not in text


def _tar_stream(members):
    """An in-memory tar of ``(name, bytes)`` pairs, the shape ``bundle._consume`` reads from age's stdout."""
    import io
    import tarfile

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    return buf


SIGNING_KEY = Ed25519PrivateKey.generate()
VERIFY_KEY = signing.public_bytes(SIGNING_KEY)


def _bundle_members(storage, keys=None):
    import hashlib

    dump = b"dump"
    entries = [(n, len(d), hashlib.sha256(d).hexdigest()) for n, d in storage]
    manifest = _manifest(
        dump_sha256=hashlib.sha256(dump).hexdigest(),
        dump_size=len(dump),
        storage_files=len(entries),
        storage_bytes=sum(s for _, s, _ in entries),
        storage_digest=storage_digest(entries),
        keys_included=keys is not None,
        keys_sha256=hashlib.sha256(keys).hexdigest() if keys is not None else "",
    )
    members = [
        ("manifest.json", manifest.to_json()),
        ("manifest.sig", signing.sign_manifest(SIGNING_KEY, manifest.to_json())),
        ("db/melorin.dump", dump),
    ]
    members += [("storage/" + n, d) for n, d in storage]
    if keys is not None:
        members.append(("keys/encryption.json", keys))
    return members


def test_a_consistent_bundle_is_read():
    from melorin.backup.bundle import _consume

    out = _consume(_tar_stream(_bundle_members([("a/one", b"1"), ("b/two", b"22")])), None, False, (VERIFY_KEY,))
    assert [e[0] for e in out.storage_entries] == ["a/one", "b/two"]


def test_an_uploaded_file_listed_twice_is_refused():
    """Both copies would be counted by the manifest, but the extraction would keep only the last one."""
    from melorin.backup.bundle import _consume

    stream = _tar_stream(_bundle_members([("a/one", b"1"), ("a/one", b"1")]))
    with pytest.raises(BackupError) as exc:
        _consume(stream, None, False, (VERIFY_KEY,))
    assert exc.value.code == "unsafe_bundle"


def test_two_key_files_are_refused():
    from melorin.backup.bundle import _consume

    members = _bundle_members([], keys=b"{}") + [("keys/encryption.json", b"{}")]
    with pytest.raises(BackupError) as exc:
        _consume(_tar_stream(members), None, False, (VERIFY_KEY,))
    assert exc.value.code == "unsafe_bundle"


def test_a_deeply_nested_key_file_is_refused_cleanly():
    from melorin.backup.bundle import _consume

    members = _bundle_members([], keys=b"[" * 100_000 + b"]" * 100_000)
    with pytest.raises(BackupError) as exc:
        _consume(_tar_stream(members), None, False, (VERIFY_KEY,))
    assert exc.value.code == "bad_keys"
