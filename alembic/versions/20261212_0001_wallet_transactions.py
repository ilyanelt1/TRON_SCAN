"""Create wallet tracking and transaction tables.

Revision ID: 20261212_0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "20261212_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wallets",
        sa.Column("address", sa.String(length=34), primary_key=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "wallet_transactions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "wallet_address",
            sa.String(length=34),
            sa.ForeignKey("wallets.address", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tx_hash", sa.String(length=128), nullable=False),
        sa.Column("block_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("from_address", sa.String(length=64), nullable=True),
        sa.Column("to_address", sa.String(length=64), nullable=True),
        sa.Column("amount", sa.String(length=128), nullable=True),
        sa.Column("raw_data", sa.JSON(), nullable=False),
        sa.UniqueConstraint("wallet_address", "tx_hash", name="uq_wallet_transaction_hash"),
    )
    op.create_index(
        "ix_wallet_transactions_wallet_timestamp",
        "wallet_transactions",
        ["wallet_address", "block_timestamp"],
    )


def downgrade() -> None:
    op.drop_index("ix_wallet_transactions_wallet_timestamp", table_name="wallet_transactions")
    op.drop_table("wallet_transactions")
    op.drop_table("wallets")
