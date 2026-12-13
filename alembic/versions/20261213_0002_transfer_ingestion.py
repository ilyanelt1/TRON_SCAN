"""Add normalized transfers and transaction detail cache.

Revision ID: 20261213_0002
Revises: 20261212_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "20261213_0002"
down_revision = "20261212_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "wallets",
        sa.Column("transfers_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "wallet_transactions",
        sa.Column("details_data", sa.JSON(), nullable=True),
    )
    op.create_table(
        "wallet_transfers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "wallet_address",
            sa.String(length=34),
            sa.ForeignKey("wallets.address", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("asset_type", sa.String(length=16), nullable=False),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column("tx_hash", sa.String(length=128), nullable=False),
        sa.Column("block_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("from_address", sa.String(length=64), nullable=True),
        sa.Column("to_address", sa.String(length=64), nullable=True),
        sa.Column("contract_address", sa.String(length=64), nullable=True),
        sa.Column("token_id", sa.String(length=128), nullable=True),
        sa.Column("token_symbol", sa.String(length=64), nullable=True),
        sa.Column("token_name", sa.String(length=256), nullable=True),
        sa.Column("decimals", sa.Integer(), nullable=True),
        sa.Column("amount_raw", sa.String(length=256), nullable=True),
        sa.Column("raw_data", sa.JSON(), nullable=False),
        sa.UniqueConstraint(
            "wallet_address",
            "source",
            "event_key",
            name="uq_wallet_transfer_event",
        ),
    )
    op.create_index(
        "ix_wallet_transfers_wallet_timestamp",
        "wallet_transfers",
        ["wallet_address", "block_timestamp"],
    )
    op.create_index(
        "ix_wallet_transfers_wallet_asset_timestamp",
        "wallet_transfers",
        ["wallet_address", "asset_type", "block_timestamp"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_wallet_transfers_wallet_asset_timestamp",
        table_name="wallet_transfers",
    )
    op.drop_index("ix_wallet_transfers_wallet_timestamp", table_name="wallet_transfers")
    op.drop_table("wallet_transfers")
    op.drop_column("wallet_transactions", "details_data")
    op.drop_column("wallets", "transfers_synced_at")
