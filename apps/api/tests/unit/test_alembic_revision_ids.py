"""``alembic_version.version_num`` is VARCHAR(32). A longer id upgrades on SQLite and fails on PostgreSQL at deploy time."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

API = Path(__file__).resolve().parents[2]


def test_every_revision_id_fits_the_version_table():
    config = Config()
    config.set_main_option("script_location", str(API / "alembic"))
    script = ScriptDirectory.from_config(config)
    too_long = [r.revision for r in script.walk_revisions() if len(r.revision) > 32]
    assert not too_long, f"revision ids longer than 32 characters: {too_long}"
    assert len(script.get_heads()) == 1
