"""store logos: one row per store (``store_logos``) and the cheap ``stores.logo_version`` pointer.

A store owner (the platform admin for the main store, the reseller for their own) can give the store a logo. The renditions are square
PNGs stored through ``file_objects`` (``purpose = 'store_logo'``); this table only records which files belong to the store, how the upload
was fitted and a ``version`` that goes into the public URL as a cache-buster. ``stores.logo_version`` mirrors that version so every public
store answer can carry the logo URLs without an extra query. Both change in the same transaction.

It is a table of its own, not a key inside ``stores.branding``: nothing that writes the free-form branding JSON can set or wipe a logo.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_store_logos"
down_revision = "0003_tickets_closed_is_final"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "store_logos",
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(length=16), nullable=False),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("fit", sa.String(length=10), server_default="contain", nullable=False),
        sa.Column("has_alpha", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("source_format", sa.String(length=10), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("fit IN ('contain', 'cover')", name=op.f("ck_store_logos_fit_valid")),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], name=op.f("fk_store_logos_store_id_stores"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_store_logos")),
        sa.UniqueConstraint("store_id", name=op.f("uq_store_logos_store_id")),
    )
    op.add_column("stores", sa.Column("logo_version", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("stores", "logo_version")
    op.drop_table("store_logos")
