"""``python -m melorin.backup <command>``.

Contract with the callers (worker job, ``melorin.sh``): human-readable progress goes to stderr; ``create`` prints the artifact path as the
LAST line of stdout. Exit codes: 0 ok, 2 refused/failed, 3 the local backup is complete but the off-site copy failed.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from melorin.backup import adopt, catalog, create, restore, signing
from melorin.backup.config import BackupConfig
from melorin.backup.errors import BackupError
from melorin.backup.host import DOMAIN_CHOICES
from melorin.backup.manifest import KINDS

EXIT_OK, EXIT_FAILED, EXIT_OFFSITE = 0, 2, 3
EXIT_ROLLED_BACK, EXIT_ROLLBACK_FAILED = 4, 5  # restore: failed after the swap, and the old state is back / could NOT be put back


def _err(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def _cmd_create(args: argparse.Namespace, cfg: BackupConfig) -> int:
    result = asyncio.run(create.create_backup(cfg, kind=args.kind, note=args.note))
    for w in result.warnings:
        _err(f"warning: {w}")
    entry = result.entry
    _err(f"created {entry.name} ({_human_size(entry.size)}, {entry.meta['rows_total']} rows, {entry.meta['storage_files']} files)")
    removed = catalog.prune(cfg) if not args.no_prune else []
    for old in removed:
        _err(f"retention: removed {old.name}")
    rc = EXIT_OK
    uri = args.offsite_uri if args.offsite_uri is not None else cfg.offsite_uri
    if uri:
        try:
            create.offsite_copy(entry, uri)
            _err("off-site copy done")
        except BackupError as exc:
            _err(f"off-site copy failed: {exc}")
            rc = EXIT_OFFSITE
    print(entry.path, flush=True)
    return rc


def _cmd_list(args: argparse.Namespace, cfg: BackupConfig) -> int:
    entries = catalog.list_backups(cfg.backup_dir)
    if args.json:
        print(json.dumps([{**e.meta, "bundle_present": e.bundle_present} for e in entries], indent=2, ensure_ascii=False))
        return EXIT_OK
    if not entries:
        _err(f"no backups in {cfg.backup_dir}")
        return EXIT_OK
    for e in entries:
        flags = ("pinned " if e.pinned else "") + ("" if e.bundle_present else "MISSING-FILE")
        print(
            f"{e.name}  {e.created_at:%Y-%m-%d %H:%M}Z  {e.kind:<11} {_human_size(e.size):>10}  rev={e.meta['alembic_revision']}  {flags}".rstrip()
        )
    return EXIT_OK


def _cmd_verify(args: argparse.Namespace, cfg: BackupConfig) -> int:
    entry = catalog.resolve(cfg.backup_dir, args.backup)
    catalog.verify_checksum(entry)
    _err(f"{entry.name}: checksum OK")
    if args.drill:
        if not args.identity:
            raise BackupError("--drill needs --identity <age identity file>", code="usage")
        res = asyncio.run(restore.drill(cfg, args.backup, Path(args.identity), max_age_hours=args.max_age_hours))
        print(
            f"restore drill passed: backup={res['backup']} tables={res['tables']} rows={res['rows']} alembic={res['alembic']} age_hours={res['age_hours']}"
        )
        return EXIT_OK
    if args.identity:
        from melorin.backup.bundle import read_bundle

        contents = read_bundle(entry.path, Path(args.identity), dest=None, extract_storage=False, verify_key=cfg.verify_key_bytes())
        _err(
            f"{entry.name}: decrypted, signature {contents.signed_by} valid, manifest and all {contents.manifest.storage_files} files + dump match "
            f"(rows: {contents.manifest.rows_total})"
        )
    return EXIT_OK


def _cmd_import(args: argparse.Namespace, cfg: BackupConfig) -> int:
    entry = asyncio.run(adopt.adopt_locked(cfg, Path(args.file), Path(args.identity)))
    _err(f"imported {entry.name} ({_human_size(entry.size)}, created {entry.created_at:%Y-%m-%d %H:%M}Z)")
    print(entry.name, flush=True)
    return EXIT_OK


def _cmd_prune(args: argparse.Namespace, cfg: BackupConfig) -> int:
    entries = catalog.prune(cfg, dry_run=args.dry_run)
    for e in entries:
        _err(("would remove " if args.dry_run else "removed ") + e.name)
    if not entries:
        _err("nothing to remove: every backup is within the retention policy or pinned")
    return EXIT_OK


def _cmd_pin(args: argparse.Namespace, cfg: BackupConfig) -> int:
    entry = catalog.resolve(cfg.backup_dir, args.backup)
    catalog.set_pinned(entry, args.command == "pin")
    _err(f"{entry.name}: {'pinned' if args.command == 'pin' else 'unpinned'}")
    return EXIT_OK


def _cmd_key(args: argparse.Namespace, cfg: BackupConfig) -> int:
    """The PUBLIC half of the signing key, ready to paste into an identity file (design D10). Needs no identity, no database."""
    key = signing.load_signing_key(cfg.signing_key_file)
    public = signing.public_bytes(key)
    _err(
        f"this installation signs every backup with key {signing.key_id(public)}; a restore trusts a bundle only when it carries that signature."
    )
    _err("add this line to the copy of the age identity file you use for restores (or set MELORIN_BACKUP_VERIFY_KEY to the same value):")
    print(f"{signing.VERIFY_KEY_LINE} {signing.encode_verify_key(public)}", flush=True)
    return EXIT_OK


def _cmd_restore(args: argparse.Namespace, cfg: BackupConfig) -> int:
    action = args.action
    if action == "status":
        state = restore.pending_state(cfg)
        print(json.dumps(state or {"phase": "none"}, indent=2))
        return EXIT_OK
    if action == "commit":
        asyncio.run(restore.commit(cfg))
        _err("restore accepted: the previous database and uploads were removed")
        return EXIT_OK
    if action == "rollback":
        asyncio.run(restore.rollback(cfg))
        _err("rolled back: the previous database and uploads are live again")
        return EXIT_OK
    if action == "verify-live":
        print(json.dumps(asyncio.run(restore.verify_live(cfg))))
        return EXIT_OK
    opts = restore.RestoreOptions(safety_backup=not args.no_safety_backup, allow_key_mismatch=args.allow_key_mismatch, domain=args.domain)
    identity = Path(args.identity)
    if action == "plan":
        plan = asyncio.run(restore.plan_restore(cfg, args.backup, identity, opts))
        print(json.dumps(plan.public(), indent=2, ensure_ascii=False))
        return EXIT_OK
    try:
        result = asyncio.run(restore.apply_restore(cfg, args.backup, identity, opts))
    except restore.RestoreFailed as exc:
        _err(f"error [{exc.code}]: {exc}")
        return EXIT_ROLLED_BACK if exc.rolled_back else EXIT_ROLLBACK_FAILED
    for w in result.warnings:
        _err(f"warning: {w}")
    # machine-readable stdout for melorin.sh (no JSON parser needed on the host): `ENV KEY=VALUE` lines to put into .env before the
    # services start, then one `RESULT {json}` line. Key VALUES are secrets: they appear only in the ENV lines.
    for key, value in result.env_updates.items():
        print(f"ENV {key}={value}")
    public = {k: v for k, v in result.__dict__.items() if k != "env_updates"}
    print("RESULT " + json.dumps({"status": "swapped", "env_update_keys": sorted(result.env_updates), **public}), flush=True)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m melorin.backup")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create", help="make a complete encrypted backup bundle")
    c.add_argument("--kind", choices=KINDS, default="manual")
    c.add_argument("--note")
    c.add_argument("--offsite-uri", default=None, help="rclone destination (default: MELORIN_BACKUP_OFFSITE_URI)")
    c.add_argument("--no-prune", action="store_true")
    ls = sub.add_parser("list", help="list backups (no age identity needed)")
    ls.add_argument("--json", action="store_true")
    v = sub.add_parser("verify", help="checksum a backup; with --identity also decrypt and check every component")
    v.add_argument("backup", nargs="?", default="latest")
    v.add_argument("--identity")
    v.add_argument("--drill", action="store_true", help="also restore into a throw-away database and compare every row count")
    v.add_argument("--max-age-hours", type=float, default=None, help="with --drill: fail when the backup is older than this (RPO check)")
    im = sub.add_parser("import", help="add a bundle file that has no sidecars (e.g. copied from off-site storage) to the catalog")
    im.add_argument("file")
    im.add_argument("--identity", required=True)
    pr = sub.add_parser("prune", help="apply the retention policy")
    pr.add_argument("--dry-run", action="store_true")
    for name in ("pin", "unpin"):
        pn = sub.add_parser(name, help=f"{name} a backup so retention never deletes it")
        pn.add_argument("backup")
    sub.add_parser("key", help="print the verify key a restore needs to trust this installation's backups (design D10)")
    r = sub.add_parser("restore", help="restore a backup onto this installation (run by melorin.sh with the services stopped)")
    r.add_argument("action", choices=["plan", "apply", "verify-live", "rollback", "commit", "status"])
    r.add_argument("backup", nargs="?", default="latest")
    r.add_argument("--identity", help="age identity file, or - for stdin (required for plan/apply)")
    r.add_argument("--no-safety-backup", action="store_true")
    r.add_argument("--allow-key-mismatch", action="store_true")
    r.add_argument(
        "--domain",
        choices=DOMAIN_CHOICES,
        default="keep",
        help="when the backup's domains differ from this server's: keep this server's (default) or take the backup's",
    )
    return p


_COMMANDS = {
    "create": _cmd_create,
    "import": _cmd_import,
    "list": _cmd_list,
    "verify": _cmd_verify,
    "prune": _cmd_prune,
    "pin": _cmd_pin,
    "unpin": _cmd_pin,
    "key": _cmd_key,
    "restore": _cmd_restore,
}


@contextlib.contextmanager
def _identity_from_stdin(args: argparse.Namespace) -> Iterator[None]:
    """``--identity -``: the private key arrives on stdin and lives only in a 0600 temp file (tmpfs in the container).

    The host keeps the key file ``root:root 0600`` while this process runs as an unprivileged user, so a bind mount would be unreadable.
    """
    if getattr(args, "identity", None) != "-":
        yield
        return
    data = sys.stdin.buffer.read(64 * 1024)
    if b"AGE-SECRET-KEY-" not in data:
        raise BackupError("no age private key was received on stdin", code="identity_missing")
    fd, name = tempfile.mkstemp(prefix="melorin-identity-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        args.identity = name
        yield
    finally:
        with contextlib.suppress(OSError):
            os.unlink(name)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "restore" and args.action in {"plan", "apply"} and not args.identity:
        parser.error("restore plan/apply need --identity <age identity file>")
    try:
        with _identity_from_stdin(args):
            return _COMMANDS[args.command](args, BackupConfig.from_env())
    except BackupError as exc:
        _err(f"error [{exc.code}]: {exc}")
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
