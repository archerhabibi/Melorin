"""Rename the capacity slot "server" to "destination" (ADR-001, step 1 of 4).

Names only: the table, its keys, indexes and constraints. No row changes and no behaviour changes, so the downgrade is exact.

Revision ID: 0006_destinations
Revises: 0005_upstream_bot_ops
"""

from __future__ import annotations

from alembic import op

revision = "0006_destinations"
down_revision = "0005_upstream_bot_ops"
branch_labels = None
depends_on = None

# (table after the rename, old column, new column)
_COLUMNS = (("vpn_accounts", "server_id", "destination_id"), ("orders", "allocated_server_id", "destination_id"))
_CONSTRAINTS = (
    ("destinations", "pk_servers", "pk_destinations"),
    ("destinations", "fk_servers_panel_id_panels", "fk_destinations_panel_id_panels"),
    ("vpn_accounts", "fk_vpn_accounts_server_id_servers", "fk_vpn_accounts_destination_id_destinations"),
    ("orders", "fk_orders_allocated_server_id_servers", "fk_orders_destination_id_destinations"),
)
# (table after the rename, column after upgrade, column before upgrade, old index, new index)
_INDEXES = (
    ("destinations", "panel_id", "panel_id", "ix_servers_panel_id", "ix_destinations_panel_id"),
    ("vpn_accounts", "destination_id", "server_id", "ix_vpn_accounts_server_id", "ix_vpn_accounts_destination_id"),
)


def _postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.rename_table("servers", "destinations")
    for table, old, new in _COLUMNS:
        op.alter_column(table, old, new_column_name=new)
    if _postgresql():
        for table, old, new in _CONSTRAINTS:
            op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new}")
        for _table, _column, _before, old, new in _INDEXES:
            op.execute(f"ALTER INDEX {old} RENAME TO {new}")
    else:  # SQLite cannot rename constraints (nothing reads their names there); indexes are rebuilt
        for table, column, _before, old, new in _INDEXES:
            op.drop_index(old, table_name=table)
            op.create_index(new, table, [column])


def downgrade() -> None:
    if _postgresql():
        for _table, _column, _before, old, new in _INDEXES:
            op.execute(f"ALTER INDEX {new} RENAME TO {old}")
        for table, old, new in _CONSTRAINTS:
            op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {new} TO {old}")
    else:
        for table, column, _before, _old, new in _INDEXES:
            op.drop_index(new, table_name=table)
    for table, old, new in _COLUMNS:
        op.alter_column(table, new, new_column_name=old)
    op.rename_table("destinations", "servers")
    if not _postgresql():
        for _table, _column, before, old, _new in _INDEXES:
            op.create_index(old, "servers" if _table == "destinations" else _table, [before])
