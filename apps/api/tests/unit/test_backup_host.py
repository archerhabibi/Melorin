"""The store and admin domains a backup remembers (``manifest.host``): optional, signed, never a secret, never anything but a host name.

They are what lets a restore on another server notice that the backup came from different domains (and offer to keep them). The field is
optional and ``FORMAT_VERSION`` stays 2, so every backup made before it still restores and an older Melorin still reads a newer bundle.
"""

import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from melorin.backup import signing
from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError
from melorin.backup.host import host_from_env, parse_host, valid_hostname
from melorin.backup.manifest import FORMAT_VERSION, Manifest, public_meta

DOMAINS = {"domain": "shop.example.com", "admin_domain": "admin.example.com"}


def _manifest(**over) -> Manifest:
    base = dict(
        created_at="2026-12-21T02:00:00+00:00",
        kind="manual",
        app_version="0.1.0",
        alembic_revision="0005_upstream_bot_ops",
        pg_server_version="16.4",
        dump_sha256="a" * 64,
        dump_size=10,
        row_counts={"users": 3},
        storage_files=0,
        storage_bytes=0,
        storage_digest="d" * 64,
        keys_included=False,
    )
    base.update(over)
    return Manifest(**base)


@pytest.mark.parametrize("value", ["shop.example.com", "a.b.c.example.org", "xn--80ak6aa92e.com", "admin-1.shop.io", "x" * 63 + ".com"])
def test_plain_dns_names_are_accepted(value):
    assert valid_hostname(value)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "localhost",  # no dot: not something to point a certificate at
        "shop.example.com\n",  # a trailing newline would end one .env line and start another
        "shop.example.com\nMELORIN_JWT_SECRET=x",
        "shop.example.com=evil",
        "shop example.com",
        "https://shop.example.com",
        "shop.example.com/path",
        "shop.example.com:8443",
        "-shop.example.com",
        "Shop.Example.com",  # a manifest is written lowercase; upper case never comes from this code
        "shop..example.com",
        "x" * 64 + ".com",
        ("a" * 60 + ".") * 5 + "com",  # over 253 characters
        None,
        7,
        ["shop.example.com"],
    ],
)
def test_anything_that_is_not_a_plain_dns_name_is_refused(value):
    assert not valid_hostname(value)


def test_the_environment_is_read_leniently_a_backup_never_fails_over_it():
    assert host_from_env(" Shop.Example.com ", "ADMIN.example.com") == DOMAINS
    assert host_from_env("localhost", "") == {}
    assert host_from_env("shop.example.com", "not a domain") == {"domain": "shop.example.com"}
    assert host_from_env("", "") == {}


def test_the_config_takes_both_domains_from_the_same_variables_as_the_installer():
    cfg = BackupConfig.from_env({"MELORIN_DOMAIN": "shop.example.com", "MELORIN_ADMIN_DOMAIN": "admin.example.com"})
    assert cfg.host() == DOMAINS
    assert BackupConfig.from_env({}).host() == {}
    assert BackupConfig.from_env({"MELORIN_DOMAIN": "localhost"}).host() == {}  # the .env.example default is not a domain


def test_the_manifest_carries_the_domains_and_round_trips():
    m = _manifest(host=DOMAINS)
    assert json.loads(m.to_json())["host"] == DOMAINS
    assert Manifest.from_json(m.to_json()) == m
    assert m.to_json() == _manifest(host=dict(reversed(DOMAINS.items()))).to_json()  # deterministic whatever the insertion order


def test_a_bundle_from_before_the_field_still_loads_and_the_format_did_not_move():
    data = json.loads(_manifest().to_json())
    del data["host"]
    assert Manifest.from_json(json.dumps(data).encode()).host == {}
    assert FORMAT_VERSION == 2, "raising the format would make every existing backup of the operator unrestorable"


def test_members_this_version_does_not_know_are_ignored_not_refused():
    data = json.loads(_manifest(host=DOMAINS).to_json())
    data["host"]["store_web_url"] = "https://shop.example.com"
    data["something_new"] = {"a": 1}
    assert Manifest.from_json(json.dumps(data).encode()).host == DOMAINS


@pytest.mark.parametrize(
    "bad",
    [
        "shop.example.com",
        ["shop.example.com"],
        None,
        {"domain": "shop.example.com\nMELORIN_JWT_SECRET=x"},
        {"domain": "https://shop.example.com"},
        {"admin_domain": 5},
        {"domain": ""},
    ],
)
def test_a_manifest_whose_host_is_not_a_host_name_is_refused(bad):
    data = json.loads(_manifest().to_json())
    data["host"] = bad
    with pytest.raises(BackupError) as exc:
        Manifest.from_json(json.dumps(data).encode())
    assert exc.value.code == "bad_manifest"
    with pytest.raises(ValueError):
        parse_host(bad)


def test_the_signature_covers_the_domains():
    key = Ed25519PrivateKey.generate()
    raw = _manifest(host=DOMAINS).to_json()
    member = signing.sign_manifest(key, raw)
    assert signing.check_signature(member, raw, (signing.public_bytes(key),))
    forged = _manifest(host={**DOMAINS, "domain": "evil.example.net"}).to_json()
    with pytest.raises(BackupError) as exc:
        signing.check_signature(member, forged, (signing.public_bytes(key),))
    assert exc.value.code == "bundle_unauthentic"


def test_the_unencrypted_sidecar_does_not_tell_where_the_server_is():
    meta = public_meta(_manifest(host=DOMAINS), file_name="melorin-20261221T020000Z.mbk.age", bundle_sha256="b" * 64, bundle_size=1)
    assert "host" not in meta
    assert "example.com" not in json.dumps(meta)
