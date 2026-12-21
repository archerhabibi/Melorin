"""Backup engine against a real PostgreSQL + age: create, list, checksum, decrypt-verify, tamper detection, retention."""

from __future__ import annotations

import dataclasses
import datetime as dt
import os
import subprocess

import pytest
from _backup_env import Env, make_signing_key, needs_pg

from melorin.backup import catalog, create
from melorin.backup.bundle import read_bundle
from melorin.backup.errors import BackupError

pytestmark = [pytest.mark.integration, needs_pg]


async def test_create_writes_bundle_and_secret_free_sidecars(env: Env):
    result = await create.create_backup(env.cfg, kind="manual", note="first")
    entry = result.entry
    assert entry.name.startswith("melorin-") and entry.name.endswith(".mbk.age")
    assert entry.path.is_file() and (entry.path.stat().st_mode & 0o777) == 0o600
    meta = entry.meta
    assert meta["alembic_revision"] == "0001_initial_baseline" and meta["rows_total"] == 7 + 3 + 1
    assert meta["storage_files"] == 3 and meta["keys_included"] is True and meta["kind"] == "manual"
    # the unencrypted sidecar must not leak per-table counts or any key material
    sidecar = (entry.sidecars()[0]).read_text()
    assert "row_counts" not in sidecar and env.cfg.encryption_key not in sidecar
    raw = entry.path.read_bytes()
    assert b"melorin-backup" not in raw and b"PGDMP" not in raw and env.cfg.encryption_key.encode() not in raw
    assert list((env.cfg.backup_dir).glob(".work-*")) == [] and list(env.cfg.backup_dir.glob("*.part")) == []


async def test_list_resolve_and_checksum(env: Env):
    a = (await create.create_backup(env.cfg, kind="scheduled")).entry
    b = (await create.create_backup(env.cfg, kind="manual")).entry
    assert a.name != b.name  # two backups in the same second get distinct names
    names = [e.name for e in catalog.list_backups(env.cfg.backup_dir)]
    assert set(names) == {a.name, b.name}
    assert catalog.resolve(env.cfg.backup_dir, "latest").name in names
    assert catalog.resolve(env.cfg.backup_dir, a.name.removesuffix(".mbk.age")).name == a.name
    catalog.verify_checksum(catalog.resolve(env.cfg.backup_dir, a.name))
    with pytest.raises(BackupError) as exc:
        catalog.resolve(env.cfg.backup_dir, "melorin-19990101T000000Z")
    assert exc.value.code == "backup_not_found"


async def test_bit_flip_is_caught_by_checksum(env: Env):
    entry = (await create.create_backup(env.cfg)).entry
    data = bytearray(entry.path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    entry.path.write_bytes(bytes(data))
    with pytest.raises(BackupError) as exc:
        catalog.verify_checksum(entry)
    assert exc.value.code == "checksum_mismatch"


async def test_read_bundle_round_trips_every_component(env: Env, tmp_path):
    entry = (await create.create_backup(env.cfg)).entry
    dest = tmp_path / "extract"
    got = read_bundle(entry.path, env.identity, dest)
    m = got.manifest
    assert m.row_counts["users"] == 7 and m.row_counts["receipts"] == 3 and m.row_counts["alembic_version"] == 1
    assert got.keys and got.keys["current"] == env.cfg.encryption_key and got.keys["previous"] == list(env.cfg.encryption_key_previous)
    for rel, data in env.storage_files.items():
        assert (dest / "storage" / rel).read_bytes() == data
    listing = subprocess.run(["pg_restore", "--list", str(got.dump_path)], capture_output=True, text=True, check=True).stdout
    assert "TABLE DATA public users" in listing


async def test_wrong_identity_and_missing_identity(env: Env, tmp_path):
    entry = (await create.create_backup(env.cfg)).entry
    other = tmp_path / "other.txt"
    subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
    with pytest.raises(BackupError) as exc:
        read_bundle(entry.path, other, None, extract_storage=False)
    assert exc.value.code == "identity_mismatch"
    with pytest.raises(BackupError) as exc2:
        read_bundle(entry.path, tmp_path / "nope.txt", None)
    assert exc2.value.code == "identity_missing"


async def test_truncated_bundle_is_refused(env: Env):
    entry = (await create.create_backup(env.cfg)).entry
    entry.path.write_bytes(entry.path.read_bytes()[: entry.size // 2])
    with pytest.raises(BackupError) as exc:
        read_bundle(entry.path, env.identity, None, extract_storage=False)
    assert exc.value.code in {"bundle_damaged", "decrypt_failed", "bundle_truncated"}


async def test_the_backup_notes_the_domains_of_its_server_and_a_backup_without_them_still_opens(env: Env):
    cfg = dataclasses.replace(env.cfg, host_domain="shop.example.com", host_admin_domain="admin.example.com")
    noted = read_bundle((await create.create_backup(cfg)).entry.path, env.identity, None, extract_storage=False)
    assert noted.manifest.host == {"domain": "shop.example.com", "admin_domain": "admin.example.com"}
    bare = read_bundle((await create.create_backup(env.cfg)).entry.path, env.identity, None, extract_storage=False)
    assert bare.manifest.host == {}  # an install without a valid domain in its environment (a dev stack, a drill runner) records none


async def test_without_keys_flag_leaves_keys_out(env: Env):
    cfg = dataclasses.replace(env.cfg, include_keys=False)
    entry = (await create.create_backup(cfg)).entry
    got = read_bundle(entry.path, env.identity, None, extract_storage=False)
    assert got.keys is None and got.manifest.keys_included is False
    assert got.manifest.key_fingerprints  # fingerprints still let a restore detect a key mismatch


async def test_create_refuses_a_non_melorin_database(env: Env):
    import asyncpg

    from melorin.backup.pg import parse_database_url

    conn = await asyncpg.connect(**parse_database_url(env.cfg.database_url).connect_kwargs())  # type: ignore[arg-type]
    await conn.execute("drop table alembic_version")
    await conn.close()
    with pytest.raises(BackupError) as exc:
        await create.create_backup(env.cfg)
    assert exc.value.code == "not_melorin_db"
    assert list(env.cfg.backup_dir.glob("melorin-*")) == []


async def test_retention_keeps_newest_pinned_and_safety_kinds_separately(env: Env):
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    made = []
    for i in range(5):
        made.append((await create.create_backup(env.cfg, kind="scheduled", now=base + dt.timedelta(days=i))).entry)
    made.append((await create.create_backup(env.cfg, kind="pre-restore", now=base)).entry)
    cfg = dataclasses.replace(env.cfg, retention_days=2, keep_min=2, safety_retention_days=1, safety_keep_min=0)
    catalog.set_pinned(catalog.resolve(cfg.backup_dir, made[0].name), True)
    now = base + dt.timedelta(days=30)
    doomed = {e.name for e in catalog.prune(cfg, dry_run=True, now=now)}
    assert made[0].name not in doomed  # pinned
    assert made[4].name not in doomed and made[3].name not in doomed  # newest two scheduled
    assert {made[1].name, made[2].name, made[5].name} <= doomed
    catalog.prune(cfg, now=now)
    remaining = {e.name for e in catalog.list_backups(cfg.backup_dir)}
    assert remaining == {made[0].name, made[3].name, made[4].name}
    assert not any(p.name.startswith(made[1].name) for p in cfg.backup_dir.iterdir())


async def test_adopt_rebuilds_the_sidecars_of_a_bare_bundle(env: Env, tmp_path):
    from melorin.backup.adopt import adopt_bundle

    original = (await create.create_backup(env.cfg)).entry
    bare = tmp_path / "copied-from-offsite.age"
    bare.write_bytes(original.path.read_bytes())
    fresh_cfg = dataclasses.replace(env.cfg, backup_dir=tmp_path / "new-server-backups")
    entry = adopt_bundle(fresh_cfg, bare, env.identity)
    assert entry.name.startswith("melorin-") and entry.meta["rows_total"] == original.meta["rows_total"]
    catalog.verify_checksum(catalog.resolve(fresh_cfg.backup_dir, "latest"))
    assert adopt_bundle(fresh_cfg, bare, env.identity).name == entry.name  # idempotent
    assert len(catalog.list_backups(fresh_cfg.backup_dir)) == 1


async def test_adopt_refuses_a_bundle_the_identity_cannot_open(env: Env, tmp_path):
    from melorin.backup.adopt import adopt_bundle

    original = (await create.create_backup(env.cfg)).entry
    other = tmp_path / "other.txt"
    subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
    fresh_cfg = dataclasses.replace(env.cfg, backup_dir=tmp_path / "nb")
    with pytest.raises(BackupError) as exc:
        adopt_bundle(fresh_cfg, original.path, other)
    assert exc.value.code == "identity_mismatch" and catalog.list_backups(fresh_cfg.backup_dir) == []


async def test_an_import_that_runs_out_of_disk_says_so_and_leaves_nothing_behind(env: Env, tmp_path, monkeypatch):
    from melorin.backup.adopt import adopt_bundle

    original = (await create.create_backup(env.cfg)).entry
    fresh_cfg = dataclasses.replace(env.cfg, backup_dir=tmp_path / "full-server")

    def disk_full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(catalog, "write_json_atomic", disk_full)
    with pytest.raises(BackupError) as exc:
        adopt_bundle(fresh_cfg, original.path, env.identity)
    assert exc.value.code == "disk_full"
    assert list(fresh_cfg.backup_dir.iterdir()) == []


def _leftovers(env: Env) -> list[str]:
    """Everything in the backup folder that is not a hidden lock file: a failed run must leave none of it."""
    return sorted(p.name for p in env.cfg.backup_dir.iterdir() if not p.name.endswith(".lock"))


async def test_a_backup_that_fails_while_the_bundle_is_written_leaves_no_partial_bundle(env: Env, monkeypatch):
    """Review finding: age had already started its ``.part`` when an upload changed under the backup, and nothing removed it. The
    scheduler retries 15 minutes later and counts the leftover as used space, which is the worst thing to do on a nearly full disk."""
    big = env.cfg.storage_dir / "aa" / "big"
    big.write_bytes(
        os.urandom(300_000)
    )  # age writes its output in 64 KiB chunks: it must have been handed more than one before the failure
    real = create._tar_file

    def changed_under_us(tar, name, path, expected_sha, mtime):
        if name == "storage/cc/three":  # the last member: everything before it has already gone to age
            path.write_bytes(b"X" * path.stat().st_size)  # a hard link: the live upload itself is rewritten in place, same size
        return real(tar, name, path, expected_sha, mtime)

    monkeypatch.setattr(create, "_tar_file", changed_under_us)
    with pytest.raises(BackupError) as exc:
        await create.create_backup(env.cfg)
    assert exc.value.code == "source_changed"
    assert _leftovers(env) == []


async def test_a_backup_that_fails_after_the_bundle_exists_does_not_leave_it_invisible(env: Env, monkeypatch):
    """The bundle is complete but its sidecar could not be written (the disk filled up at the very end): no catalog entry will ever
    show it, no retention will ever remove it, and it still holds all the space."""

    def disk_full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(catalog, "write_json_atomic", disk_full)
    with pytest.raises(OSError):
        await create.create_backup(env.cfg)
    assert _leftovers(env) == []
    assert catalog.list_backups(env.cfg.backup_dir) == []


async def _forged(env: Env, tmp_path):
    """What an attacker holding only the PUBLIC recipient (it is not a secret) can build: a bundle the identity decrypts, signed with their own key."""
    attacker_key = tmp_path / "attacker-signing.key"
    make_signing_key(attacker_key)
    cfg = dataclasses.replace(env.cfg, signing_key_file=attacker_key, backup_dir=tmp_path / "forged")
    return (await create.create_backup(cfg)).entry


async def test_a_bundle_signed_by_another_key_is_refused_everywhere(env: Env, tmp_path):
    from melorin.backup import restore
    from melorin.backup.adopt import adopt_bundle

    forged = await _forged(env, tmp_path)
    with pytest.raises(BackupError) as exc:
        read_bundle(forged.path, env.identity, None, extract_storage=False)
    assert exc.value.code == "bundle_unauthentic"
    fresh_cfg = dataclasses.replace(env.cfg, backup_dir=forged.path.parent)  # the forgery already sits in this server's catalog
    with pytest.raises(BackupError) as exc2:
        await restore.plan_restore(fresh_cfg, forged.name, env.identity)
    assert exc2.value.code == "bundle_unauthentic"
    with pytest.raises(BackupError) as exc3:
        await restore.drill(fresh_cfg, forged.name, env.identity)
    assert exc3.value.code == "bundle_unauthentic"
    with pytest.raises(BackupError) as exc4:
        adopt_bundle(dataclasses.replace(env.cfg, backup_dir=tmp_path / "nb"), forged.path, env.identity)
    assert exc4.value.code == "bundle_unauthentic" and catalog.list_backups(tmp_path / "nb") == []


async def test_a_genuine_bundle_needs_the_verify_key_from_somewhere(env: Env, tmp_path):
    entry = (await create.create_backup(env.cfg)).entry
    bare = tmp_path / "identity-without-the-line.txt"  # an operator who saved only the secret line of the identity file
    bare.write_text("".join(line for line in env.identity.read_text().splitlines(keepends=True) if "verify-key" not in line))
    with pytest.raises(BackupError) as exc:
        read_bundle(entry.path, bare, None, extract_storage=False)
    assert exc.value.code == "no_verify_key"
    assert read_bundle(entry.path, bare, None, extract_storage=False, verify_key=env.public_key).signed_by  # given explicitly it works
    # ...and a wrong age identity is still reported as a wrong identity, not as a missing verify key
    other = tmp_path / "other.txt"
    subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
    with pytest.raises(BackupError) as exc2:
        read_bundle(entry.path, other, None, extract_storage=False)
    assert exc2.value.code == "identity_mismatch"


async def test_a_backup_without_a_signing_key_fails_before_anything_is_dumped(env: Env):
    for missing in (None, env.cfg.backup_dir / "nope.key"):
        with pytest.raises(BackupError) as exc:
            await create.create_backup(dataclasses.replace(env.cfg, signing_key_file=missing))
        assert exc.value.code == "no_signing_key"
    assert not list(env.cfg.backup_dir.glob(".work-*")) and not list(env.cfg.backup_dir.glob("melorin-*"))
