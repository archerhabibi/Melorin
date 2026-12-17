"""Melorin backup and restore engine (design: docs/designs/backup-restore-v1.md).

A backup is ONE age-encrypted bundle (``melorin-<UTC>.mbk.age``): a tar holding ``manifest.json``, the PostgreSQL custom-format dump,
the uploaded files and (by default) the Fernet keys that make the encrypted columns readable on a new server. A small unencrypted,
secret-free ``.meta.json`` and a ``.sha256`` sit next to it so the server and the admin panel can list and checksum backups
without holding the age identity.

Import rule: this package imports nothing else of Melorin (enforced by import-linter), so the CLI can run in a
one-off container without starting the application.
"""

from melorin.backup.errors import BackupError

__all__ = ["BackupError"]
