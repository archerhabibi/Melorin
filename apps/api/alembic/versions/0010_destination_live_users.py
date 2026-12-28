"""How many of a destination's users are in service, for the ``least_active`` distribution (ADR-001, decision 11).

The panel's group listing only gives the total, which keeps expired and used-up users. The health job now also reads the
users that are serving or waiting for their first connection, dated by ``remote_usage_at``.

Revision ID: 0010_destination_live_users
Revises: 0009_destination_reservations
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0010_destination_live_users"
down_revision = "0009_destination_reservations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("destinations", sa.Column("remote_active", sa.Integer(), nullable=True))


def downgrade() -> None:
    # the code before this revision does not know the method: its bundles go back to the default rotation
    op.execute("update bundles set balancing = 'round_robin' where balancing = 'least_active'")
    op.drop_column("destinations", "remote_active")
