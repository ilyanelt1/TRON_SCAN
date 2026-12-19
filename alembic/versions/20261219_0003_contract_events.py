"""Add isolated TRC20/TRC721 contract-event storage and checkpoint.

Revision ID: 20261219_0003
Revises: 20261213_0002
"""

import sqlalchemy as sa
from alembic import op

revision = "20261219_0003"
down_revision = "20261213_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "wallets",
        sa.Column("contract_events_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "wallet_contract_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "wallet_address",
            sa.String(length=34),
            sa.ForeignKey("wallets.address", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("tx_hash", sa.String(length=128), nullable=False),
        sa.Column("block_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("from_address", sa.String(length=64), nullable=True),
        sa.Column("to_address", sa.String(length=64), nullable=True),
        sa.Column("contract_address", sa.String(length=64), nullable=False),
        sa.Column("token_symbol", sa.String(length=64), nullable=True),
        sa.Column("token_name", sa.String(length=256), nullable=True),
        sa.Column("decimals", sa.Integer(), nullable=True),
        sa.Column("value_raw", sa.String(length=256), nullable=True),
        sa.Column("raw_data", sa.JSON(), nullable=False),
        sa.UniqueConstraint(
            "wallet_address",
            "source",
            "event_key",
            name="uq_wallet_contract_event",
        ),
    )
    op.create_index(
        "ix_wallet_contract_events_wallet_timestamp",
        "wallet_contract_events",
        ["wallet_address", "block_timestamp"],
    )
    op.create_index(
        "ix_wallet_contract_events_wallet_type_timestamp",
        "wallet_contract_events",
        ["wallet_address", "event_type", "block_timestamp"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_wallet_contract_events_wallet_type_timestamp",
        table_name="wallet_contract_events",
    )
    op.drop_index(
        "ix_wallet_contract_events_wallet_timestamp",
        table_name="wallet_contract_events",
    )
    op.drop_table("wallet_contract_events")
    op.drop_column("wallets", "contract_events_synced_at")
