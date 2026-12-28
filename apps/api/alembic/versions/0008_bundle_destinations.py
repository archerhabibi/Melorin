"""A bundle sells destinations, not whole panels (ADR-001, step 3 of 4).

Each panel membership becomes one membership per destination of that panel. A panel membership had ONE sales counter and ONE
limit: they stay on the first of those rows, and when a limit existed the other rows start disabled, so no upgrade can ever
allow more sales than before. A manual choice is carried over only where it is unambiguous: the order is already pinned to a
destination of the chosen panel, or that panel has exactly one destination.

Revision ID: 0008_bundle_destinations
Revises: 0007_destination_identity
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa

from alembic import op

revision = "0008_bundle_destinations"
down_revision = "0007_destination_identity"
branch_labels = None
depends_on = None

_members = sa.table(
    "bundle_members",
    sa.column("id", sa.Uuid()),
    sa.column("bundle_id", sa.Uuid()),
    sa.column("panel_id", sa.Uuid()),
    sa.column("is_enabled", sa.Boolean()),
    sa.column("sales_limit", sa.Integer()),
    sa.column("sold_count", sa.Integer()),
    sa.column("sort", sa.Integer()),
    sa.column("label", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)
_links = sa.table(
    "bundle_destinations",
    sa.column("id", sa.Uuid()),
    sa.column("bundle_id", sa.Uuid()),
    sa.column("destination_id", sa.Uuid()),
    sa.column("is_enabled", sa.Boolean()),
    sa.column("sales_limit", sa.Integer()),
    sa.column("sold_count", sa.Integer()),
    sa.column("sort", sa.Integer()),
    sa.column("label", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)
_destinations = sa.table(
    "destinations", sa.column("id", sa.Uuid()), sa.column("panel_id", sa.Uuid()), sa.column("created_at", sa.DateTime(timezone=True))
)
_orders = sa.table(
    "orders",
    sa.column("selected_panel_id", sa.Uuid()),
    sa.column("selected_destination_id", sa.Uuid()),
    sa.column("destination_id", sa.Uuid()),
)


def _timestamps() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def _destinations_by_panel(bind) -> dict:
    out: dict = {}
    for row in bind.execute(sa.select(_destinations).order_by(_destinations.c.created_at, _destinations.c.id)):
        out.setdefault(row.panel_id, []).append(row.id)
    return out


def upgrade() -> None:
    op.create_table(
        "bundle_destinations",
        sa.Column("bundle_id", sa.Uuid(), nullable=False),
        sa.Column("destination_id", sa.Uuid(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("sales_limit", sa.Integer(), nullable=True),
        sa.Column("sold_count", sa.Integer(), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(80), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["bundle_id"], ["bundles.id"], name="fk_bundle_destinations_bundle_id_bundles", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["destination_id"], ["destinations.id"], name="fk_bundle_destinations_destination_id_destinations"),
        sa.PrimaryKeyConstraint("id", name="pk_bundle_destinations"),
        sa.UniqueConstraint("bundle_id", "destination_id", name="uq_bundle_destinations_bundle_id_destination_id"),
    )
    op.create_index("ix_bundle_destinations_bundle_id", "bundle_destinations", ["bundle_id"])
    op.create_index("ix_bundle_destinations_destination_id", "bundle_destinations", ["destination_id"])
    with op.batch_alter_table("orders") as batch:
        batch.add_column(sa.Column("selected_destination_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key("fk_orders_selected_destination_id_destinations", "destinations", ["selected_destination_id"], ["id"])

    bind = op.get_bind()
    of_panel = _destinations_by_panel(bind)
    used: set[tuple] = set()
    next_sort: dict = {}
    for m in bind.execute(sa.select(_members).order_by(_members.c.bundle_id, _members.c.sort, _members.c.created_at)).all():
        for i, destination_id in enumerate(of_panel.get(m.panel_id, [])):
            if (m.bundle_id, destination_id) in used:
                continue
            used.add((m.bundle_id, destination_id))
            sort = next_sort.get(m.bundle_id, 0)
            next_sort[m.bundle_id] = sort + 1
            bind.execute(
                _links.insert().values(
                    id=uuid.uuid4(),
                    bundle_id=m.bundle_id,
                    destination_id=destination_id,
                    is_enabled=bool(m.is_enabled) and (i == 0 or m.sales_limit is None),
                    sales_limit=m.sales_limit if i == 0 else None,
                    sold_count=m.sold_count if i == 0 else 0,
                    sort=sort,
                    label=m.label,
                    created_at=m.created_at or dt.datetime.now(dt.UTC),
                    updated_at=m.updated_at or dt.datetime.now(dt.UTC),
                )
            )
    for panel_id, ids in of_panel.items():
        chosen_panel = _orders.c.selected_panel_id == panel_id
        # an order already pinned to a destination of the panel it chose keeps exactly that one: nothing to guess
        bind.execute(
            _orders.update().where(chosen_panel, _orders.c.destination_id.in_(ids)).values(selected_destination_id=_orders.c.destination_id)
        )
        if len(ids) == 1:
            bind.execute(_orders.update().where(chosen_panel).values(selected_destination_id=ids[0]))

    with op.batch_alter_table("orders") as batch:
        batch.drop_column("selected_panel_id")  # its foreign key goes with it
    op.drop_table("bundle_members")


def downgrade() -> None:
    op.create_table(
        "bundle_members",
        sa.Column("bundle_id", sa.Uuid(), nullable=False),
        sa.Column("panel_id", sa.Uuid(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("sales_limit", sa.Integer(), nullable=True),
        sa.Column("sold_count", sa.Integer(), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(80), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["bundle_id"], ["bundles.id"], name="fk_bundle_members_bundle_id_bundles", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["panel_id"], ["panels.id"], name="fk_bundle_members_panel_id_panels"),
        sa.PrimaryKeyConstraint("id", name="pk_bundle_members"),
        sa.UniqueConstraint("bundle_id", "panel_id", name="uq_bundle_members_bundle_id_panel_id"),
    )
    op.create_index("ix_bundle_members_bundle_id", "bundle_members", ["bundle_id"])
    op.create_index("ix_bundle_members_panel_id", "bundle_members", ["panel_id"])
    with op.batch_alter_table("orders") as batch:
        batch.add_column(sa.Column("selected_panel_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key("fk_orders_selected_panel_id_panels", "panels", ["selected_panel_id"], ["id"])

    bind = op.get_bind()
    panel_of = {r.id: r.panel_id for r in bind.execute(sa.select(_destinations))}
    merged: dict[tuple, dict] = {}
    for row in bind.execute(sa.select(_links).order_by(_links.c.bundle_id, _links.c.sort)).all():
        key = (row.bundle_id, panel_of[row.destination_id])
        if key not in merged:
            merged[key] = dict(row._mapping, id=uuid.uuid4(), panel_id=key[1])
            merged[key].pop("destination_id")
        else:
            merged[key]["sold_count"] += row.sold_count
            merged[key]["is_enabled"] = merged[key]["is_enabled"] or row.is_enabled
    for values in merged.values():
        bind.execute(_members.insert().values(**values))
    for destination_id, panel_id in panel_of.items():
        bind.execute(_orders.update().where(_orders.c.selected_destination_id == destination_id).values(selected_panel_id=panel_id))

    with op.batch_alter_table("orders") as batch:
        batch.drop_column("selected_destination_id")
    op.drop_table("bundle_destinations")
