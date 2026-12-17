"""The backup engine reads its own env (disaster recovery must not depend on the full application Settings); its defaults must equal Settings'."""

from pathlib import Path

from melorin.backup.config import BackupConfig
from melorin.core.config import Settings


def test_engine_defaults_equal_the_application_settings_defaults():
    cfg = BackupConfig.from_env({})
    s = Settings.model_construct()  # no validation, no environment: the declared defaults only
    assert cfg.storage_dir == Path(s.storage_dir)
    assert cfg.backup_dir == Path(s.backup_dir)
    assert cfg.retention_days == s.backup_retention_days
    assert cfg.keep_min == s.backup_keep_min
    assert cfg.include_keys is s.backup_include_keys
    assert cfg.redis_url == s.redis_url


def test_engine_reads_the_same_variable_names_as_settings():
    cfg = BackupConfig.from_env(
        {
            "MELORIN_DATABASE_URL": "postgresql://u:p@h/db",
            "MELORIN_BACKUP_DIR": "/b",
            "MELORIN_STORAGE_DIR": "/s",
            "MELORIN_BACKUP_RECIPIENT_FILE": "/r.txt",
            "MELORIN_ENCRYPTION_KEY": "k1",
            "MELORIN_ENCRYPTION_KEY_PREVIOUS": "k2, k3",
            "MELORIN_BACKUP_INCLUDE_KEYS": "false",
            "MELORIN_BACKUP_RETENTION_DAYS": "10",
            "MELORIN_BACKUP_KEEP_MIN": "3",
            "MELORIN_JWT_SECRET": "signing",
        }
    )
    assert (cfg.database_url, str(cfg.backup_dir), str(cfg.storage_dir), str(cfg.recipient_file)) == (
        "postgresql://u:p@h/db",
        "/b",
        "/s",
        "/r.txt",
    )
    assert (cfg.encryption_key, cfg.encryption_key_previous, cfg.include_keys, cfg.retention_days, cfg.keep_min) == (
        "k1",
        ("k2", "k3"),
        False,
        10,
        3,
    )
    assert cfg.jwt_secret == "signing"
