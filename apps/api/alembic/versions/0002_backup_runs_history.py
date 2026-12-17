"""backup_runs: why a run happened, which file it made, who asked for it and when it ended (docs/18, docs/19).

Five columns the backup history of the admin panel needs: ``kind`` (scheduled | manual | pre-update | pre-restore), ``file_name``, ``note``,
``requested_by`` and ``finished_at``.

They used to be written into ``0001_initial_baseline`` itself, which silently skips every database that was already at that revision: the
history writes then failed with ``column "kind" does not exist``. A forward revision fixes both kinds of database, so it only adds
what is missing: a database built from the baseline of ``main`` gets all five, one built from the edited baseline already has them.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_backup_runs_history"
down_revision = "0001_initial_baseline"
branch_labels = None
depends_on = None

_TABLE = "backup_runs"


def _columns() -> list[sa.Column]:
    return [
        sa.Column("kind", sa.String(length=16), server_default="scheduled", nullable=False),
        sa.Column("file_name", sa.String(length=120), nullable=True),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _present() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    have = _present()
    for column in _columns():
        if column.name not in have:
            op.add_column(_TABLE, column)


def downgrade() -> None:
    have = _present()
    for column in reversed(_columns()):
        if column.name in have:
            op.drop_column(_TABLE, column.name)
