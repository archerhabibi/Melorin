"""A paid new account holds its place on a destination until it exists (ADR-001, step 4 of 4).

Orders that are still waiting for their account and already have a destination get their hold now; a paid order without one
gets it from the worker at its first attempt. Completed, refunded and renewal orders hold nothing.

Revision ID: 0009_destination_reservations
Revises: 0008_bundle_destinations
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa

from alembic import op

revision = "0009_destination_reservations"
down_revision = "0008_bundle_destinations"
branch_labels = None
depends_on = None

_WAITING = ("paid", "processing", "provisioning", "provisioning_failed", "manual_review", "refund_pending")

_orders = sa.table(
    "orders",
    sa.column("id", sa.Uuid()),
    sa.column("kind", sa.String()),
    sa.column("status", sa.String()),
    sa.column("bundle_id", sa.Uuid()),
    sa.column("destination_id", sa.Uuid()),
)
_reservations = sa.table(
    "destination_reservations",
    sa.column("id", sa.Uuid()),
    sa.column("order_id", sa.Uuid()),
    sa.column("destination_id", sa.Uuid()),
    sa.column("bundle_id", sa.Uuid()),
    sa.column("status", sa.String()),
)


def upgrade() -> None:
    op.create_table(
        "destination_reservations",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("destination_id", sa.Uuid(), nullable=False),
        sa.Column("bundle_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(10), server_default="held", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name="fk_destination_reservations_order_id_orders", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["destination_id"], ["destinations.id"], name="fk_destination_reservations_destination_id_destinations"),
        sa.ForeignKeyConstraint(["bundle_id"], ["bundles.id"], name="fk_destination_reservations_bundle_id_bundles"),
        sa.PrimaryKeyConstraint("id", name="pk_destination_reservations"),
        sa.UniqueConstraint("order_id", name="uq_destination_reservations_order_id"),
    )
    op.create_index("ix_destination_reservations_destination_id_status", "destination_reservations", ["destination_id", "status"])
    op.create_index("ix_destination_reservations_bundle_id", "destination_reservations", ["bundle_id"])

    bind = op.get_bind()
    waiting = sa.select(_orders.c.id, _orders.c.destination_id, _orders.c.bundle_id).where(
        _orders.c.kind.in_(("purchase", "test")),
        _orders.c.status.in_(_WAITING),
        _orders.c.destination_id.is_not(None),
        _orders.c.bundle_id.is_not(None),
    )
    for row in bind.execute(waiting).all():
        bind.execute(
            _reservations.insert().values(
                id=uuid.uuid4(), order_id=row.id, destination_id=row.destination_id, bundle_id=row.bundle_id, status="held"
            )
        )


def downgrade() -> None:
    op.drop_table("destination_reservations")
