"""The store and admin domains a backup remembers (``manifest.host``): optional, signed, never a secret, never anything but a host name.

They are what lets a restore on another server notice that the backup came from different domains (and offer to keep them). The field is
optional and ``FORMAT_VERSION`` stays 2, so every backup made before it still restores and an older Melorin still reads a newer bundle.
"""

import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from melorin.backup import cli, signing
from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError
from melorin.backup.host import host_from_env, parse_host, plan_hosts, valid_hostname
from melorin.backup.manifest import FORMAT_VERSION, Manifest, public_meta
from melorin.backup.restore import Plan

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


# ---------------------------------------------------------------- what a restore does about them (backup.host.plan_hosts)
OTHER = {"domain": "shop.other.org", "admin_domain": "admin.other.org"}


@pytest.mark.parametrize("choice", ["keep", "backup"])
def test_equal_domains_ask_nothing_whatever_the_choice(choice):
    plan = plan_hosts(DOMAINS, dict(DOMAINS), choice)
    assert (plan.action, plan.env_updates) == ("same", {})


@pytest.mark.parametrize(
    ("backup", "server"),
    [({}, DOMAINS), (DOMAINS, {}), ({}, {}), ({"domain": "shop.example.com"}, {"admin_domain": "admin.example.com"})],
)
def test_nothing_to_compare_means_this_servers_domains_stay_and_nothing_is_asked(backup, server):
    plan = plan_hosts(backup, server, "backup")
    assert (plan.action, plan.env_updates) == ("unknown", {})


def test_different_domains_keep_this_servers_unless_the_backups_are_chosen():
    kept = plan_hosts(OTHER, DOMAINS, "keep")
    assert (kept.action, kept.env_updates) == ("keep", {})
    taken = plan_hosts(OTHER, DOMAINS, "backup")
    assert taken.action == "backup"
    assert taken.env_updates == {"MELORIN_DOMAIN": "shop.other.org", "MELORIN_ADMIN_DOMAIN": "admin.other.org"}


def test_only_the_name_that_differs_is_written():
    plan = plan_hosts({**DOMAINS, "admin_domain": "admin.other.org"}, DOMAINS, "backup")
    assert plan.env_updates == {"MELORIN_ADMIN_DOMAIN": "admin.other.org"}
    assert plan_hosts({**DOMAINS, "domain": "shop.other.org"}, DOMAINS, "backup").env_updates == {"MELORIN_DOMAIN": "shop.other.org"}


def test_an_unknown_choice_is_refused():
    with pytest.raises(ValueError):
        plan_hosts(OTHER, DOMAINS, "both")


def _plan(**over):
    base = dict(
        backup="melorin-20261221T020000Z.mbk.age",
        created_at="2026-12-21T02:00:00+00:00",
        kind="manual",
        app_version="0.1.0",
        alembic_revision="0005",
        revision_state="current",
        rows_total=1,
        storage_files=0,
        keys_included=True,
        key_action="none",
    )
    base.update(over)
    return Plan(**base)


def test_the_plan_the_shell_reads_has_one_flat_scalar_per_domain_and_never_a_value_of_env():
    public = _plan(
        domain_action="keep",
        host_backup=OTHER,
        host_server=DOMAINS,
        env_updates={"MELORIN_DOMAIN": "shop.other.org", "MELORIN_JWT_SECRET": "s"},
    ).public()
    assert (public["backup_domain"], public["backup_admin_domain"]) == ("shop.other.org", "admin.other.org")
    assert (public["server_domain"], public["server_admin_domain"]) == ("shop.example.com", "admin.example.com")
    assert public["domain_action"] == "keep"
    assert "host_backup" not in public and "host_server" not in public  # a nested ``domain`` twice is what sed cannot tell apart
    assert public["env_updates"] == ["MELORIN_DOMAIN", "MELORIN_JWT_SECRET"]  # names only
    bare = _plan().public()
    assert [bare[k] for k in ("backup_domain", "backup_admin_domain", "server_domain", "server_admin_domain")] == [""] * 4
    assert bare["domain_action"] == "unknown"


def test_the_restore_command_takes_the_choice_and_defaults_to_keeping_this_servers_domains():
    parse = cli.build_parser().parse_args
    assert parse(["restore", "plan", "latest", "--identity", "-"]).domain == "keep"
    assert parse(["restore", "apply", "latest", "--identity", "-", "--domain", "backup"]).domain == "backup"
    with pytest.raises(SystemExit):
        parse(["restore", "apply", "latest", "--identity", "-", "--domain", "both"])
