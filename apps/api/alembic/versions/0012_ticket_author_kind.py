"""Keep who answered a ticket: the customer, the store's reseller or the platform.

Revision ID: 0012_ticket_author_kind
Revises: 0011_account_return_refund
Create Date: 2026-12-31
"""

from alembic import op
import sqlalchemy as sa

revision = "0012_ticket_author_kind"
down_revision = "0011_account_return_refund"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Additive and nullable: older rows stay NULL, which reads as "customer" or, for a staff message, "platform"
    # (until now only platform administrators could answer as staff).
    op.add_column("ticket_messages", sa.Column("author_kind", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("ticket_messages", "author_kind")
