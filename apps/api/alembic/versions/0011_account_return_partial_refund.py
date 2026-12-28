"""Add durable customer-return saga state and partial-refund accounting.

Revision ID: 0011_account_return_partial_refund
Revises: 0010_destination_live_users
Create Date: 2026-12-28
"""

from alembic import op
import sqlalchemy as sa

revision = "0011_account_return_partial_refund"
down_revision = "0010_destination_live_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Gross order totals remain immutable. These columns record amounts already returned to customers/resellers.
    op.add_column("orders", sa.Column("refunded_total", sa.BigInteger(), server_default="0", nullable=False))
    op.add_column("orders", sa.Column("reseller_cost_refunded", sa.BigInteger(), server_default="0", nullable=False))

    # Existing AccountReturn rows are completed legacy full refunds. Seed them as terminal REFUNDED rows, then make
    # REQUESTED the default for new requests.
    op.add_column("account_returns", sa.Column("status", sa.String(length=24), server_default="refunded", nullable=False))
    op.add_column("account_returns", sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.add_column("account_returns", sa.Column("restore_target_status", sa.String(length=24), nullable=True))
    op.add_column("account_returns", sa.Column("reason", sa.String(length=32), server_default="other", nullable=False))
    op.add_column("account_returns", sa.Column("automatic", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("account_returns", sa.Column("free_bytes", sa.BigInteger(), server_default="0", nullable=False))
    op.add_column("account_returns", sa.Column("deducted_amount", sa.BigInteger(), server_default="0", nullable=False))
    op.add_column("account_returns", sa.Column("previous_state", sa.JSON(), nullable=True))
    op.add_column("account_returns", sa.Column("panel_snapshot", sa.JSON(), nullable=True))
    op.add_column("account_returns", sa.Column("settings_snapshot", sa.JSON(), nullable=True))
    op.add_column("account_returns", sa.Column("reviewed_by", sa.Uuid(), nullable=True))
    op.add_column("account_returns", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("account_returns", sa.Column("rejection_reason", sa.String(length=500), nullable=True))
    op.add_column(
        "account_returns",
        sa.Column("refund_ledger_tx_id", sa.Uuid(), sa.ForeignKey("ledger_transactions.id"), nullable=True),
    )
    op.add_column(
        "account_returns",
        sa.Column("reseller_cost_refund_tx_id", sa.Uuid(), sa.ForeignKey("ledger_transactions.id"), nullable=True),
    )
    op.add_column("account_returns", sa.Column("panel_disabled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("account_returns", sa.Column("panel_deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("account_returns", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("account_returns", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("account_returns", sa.Column("attempts", sa.Integer(), server_default="0", nullable=False))
    op.add_column("account_returns", sa.Column("error", sa.Text(), nullable=True))

    op.create_foreign_key("fk_account_returns_reviewed_by_users", "account_returns", "users", ["reviewed_by"], ["id"])
    op.create_index("ix_account_returns_status", "account_returns", ["status"])
    op.create_index("ix_account_returns_updated_at", "account_returns", ["updated_at"])
    op.create_index(
        "ix_account_returns_user_store_requested_status",
        "account_returns",
        ["user_id", "store_id", "requested_at", "status"],
    )

    # Legacy full refunds already reversed the whole order. Backfill the new accounting columns so historical net
    # revenue and reseller-cost reports do not accidentally count a fully refunded order as a sale.
    op.execute(
        "UPDATE orders SET refunded_total = total, reseller_cost_refunded = COALESCE(reseller_cost, 0) WHERE status = 'refunded'"
    )
    op.execute(
        "UPDATE account_returns SET requested_at = created_at, completed_at = created_at, updated_at = created_at, attempts = 1, deducted_amount = 0"
    )
    op.alter_column("account_returns", "status", server_default="requested")


def downgrade() -> None:
    op.drop_index("ix_account_returns_user_store_requested_status", table_name="account_returns")
    op.drop_index("ix_account_returns_updated_at", table_name="account_returns")
    op.drop_index("ix_account_returns_status", table_name="account_returns")
    op.drop_constraint("fk_account_returns_reviewed_by_users", "account_returns", type_="foreignkey")
    for name in (
        "error",
        "attempts",
        "restore_target_status",
        "requested_at",
        "updated_at",
        "completed_at",
        "panel_deleted_at",
        "panel_disabled_at",
        "reseller_cost_refund_tx_id",
        "refund_ledger_tx_id",
        "rejection_reason",
        "reviewed_at",
        "reviewed_by",
        "settings_snapshot",
        "panel_snapshot",
        "previous_state",
        "deducted_amount",
        "free_bytes",
        "automatic",
        "reason",
        "status",
    ):
        op.drop_column("account_returns", name)
    op.drop_column("orders", "reseller_cost_refunded")
    op.drop_column("orders", "refunded_total")
