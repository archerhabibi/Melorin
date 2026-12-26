"""Give every destination a canonical identity on its panel, and room for what the panel reports (ADR-001, step 2 of 4).

The identity ``(panel_id, target_type, remote_target_id)`` is filled ONLY from a stored target that names exactly one object.
An inherited or multi-object target becomes ``legacy`` (never guessed); of two rows aiming at one object the oldest keeps it.
No account or order is touched.

Revision ID: 0007_destination_identity
Revises: 0006_destinations
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0007_destination_identity"
down_revision = "0006_destinations"
branch_labels = None
depends_on = None

_INDEX = "uq_destinations_identity"
_WHERE = "remote_target_id IS NOT NULL"
# the selectable target kinds of each provider AT THIS REVISION; any other provider has nothing to pick
_KINDS = {"pasarguard": ("group", "template"), "sanaei": ("inbound",)}
_KEYS = (("template", "user_template_id"), ("group", "group_ids"), ("inbound", "inbound_ids"))


def _identity(panel_kind: str, target) -> tuple[str, str | None]:
    kinds = _KINDS.get(panel_kind)
    if not kinds:
        return "none", None
    for kind, key in _KEYS:
        if kind not in kinds or not isinstance(target, dict) or key not in target:
            continue
        value = target[key]
        values = value if isinstance(value, list) else [value]
        ids = {int(v) for v in values if not isinstance(v, bool) and str(v).isdigit() and int(v) > 0}
        if len(ids) == 1 and len(ids) == len({str(v) for v in values}):
            return kind, str(ids.pop())
        break
    return "legacy", None


def upgrade() -> None:
    op.add_column("destinations", sa.Column("target_type", sa.String(10), nullable=False, server_default="legacy"))
    op.add_column("destinations", sa.Column("remote_target_id", sa.String(64), nullable=True))
    op.add_column("destinations", sa.Column("remote_name", sa.String(120), nullable=True))
    op.add_column("destinations", sa.Column("remote_state", sa.String(10), nullable=False, server_default="unknown"))
    op.add_column("destinations", sa.Column("remote_usage", sa.Integer(), nullable=True))
    op.add_column("destinations", sa.Column("remote_usage_at", sa.DateTime(timezone=True), nullable=True))

    destinations = sa.table(
        "destinations",
        sa.column("id", sa.Uuid()),
        sa.column("panel_id", sa.Uuid()),
        sa.column("target", sa.JSON()),
        sa.column("target_type", sa.String()),
        sa.column("remote_target_id", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    panels = sa.table("panels", sa.column("id", sa.Uuid()), sa.column("kind", sa.String()))
    bind = op.get_bind()
    rows = bind.execute(
        sa.select(destinations.c.id, destinations.c.panel_id, destinations.c.target, panels.c.kind)
        .join(panels, panels.c.id == destinations.c.panel_id)
        .order_by(destinations.c.created_at, destinations.c.id)
    ).all()
    taken: set[tuple] = set()
    for row in rows:
        target_type, remote_id = _identity(row.kind, row.target)
        if remote_id is not None:
            key = (row.panel_id, target_type, remote_id)
            if key in taken:
                target_type, remote_id = "legacy", None
            taken.add(key)
        bind.execute(destinations.update().where(destinations.c.id == row.id).values(target_type=target_type, remote_target_id=remote_id))

    op.create_index(
        _INDEX,
        "destinations",
        ["panel_id", "target_type", "remote_target_id"],
        unique=True,
        postgresql_where=sa.text(_WHERE),
        sqlite_where=sa.text(_WHERE),
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="destinations")
    for column in ("remote_usage_at", "remote_usage", "remote_state", "remote_name", "remote_target_id", "target_type"):
        op.drop_column("destinations", column)
