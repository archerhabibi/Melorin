"""Persist upstream-bot purchase state across Redis loss and worker crashes.

Revision ID: 0005_upstream_bot_ops
Revises: 0004_store_logos
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_upstream_bot_ops"
down_revision = "0004_store_logos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("panel_operation_state", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "panel_operation_state")
