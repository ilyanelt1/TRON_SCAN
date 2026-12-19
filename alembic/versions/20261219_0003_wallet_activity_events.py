"""Add typed wallet activity events.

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
    op.create_table(
        "wallet_activity_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "wallet_address",
            sa.String(length=34),
            sa.ForeignKey("wallets.address", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("activity_category", sa.String(length=32), nullable=False),
        sa.Column("activity_type", sa.String(length=64), nullable=False),
        sa.Column("event_key", sa.String(length=256), nullable=False),
        sa.Column("tx_hash", sa.String(length=128), nullable=False),
        sa.Column("block_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_index", sa.Integer(), nullable=True),
        sa.Column("provider_event_id", sa.String(length=128), nullable=True),
        sa.Column("contract_address", sa.String(length=64), nullable=True),
        sa.Column("actor_address", sa.String(length=64), nullable=True),
        sa.Column("counterparty_address", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="unknown"),
        sa.Column("is_confirmed", sa.Boolean(), nullable=True),
        sa.Column("is_reverted", sa.Boolean(), nullable=True),
        sa.Column("value_raw", sa.String(length=256), nullable=True),
        sa.Column("value_unit", sa.String(length=64), nullable=True),
        sa.Column("normalized_data", sa.JSON(), nullable=True),
        sa.Column("raw_data", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "wallet_address",
            "source",
            "event_key",
            name="uq_wallet_activity_event",
        ),
    )
    op.create_index(
        "ix_wallet_activity_events_wallet_timestamp",
        "wallet_activity_events",
        ["wallet_address", "block_timestamp"],
    )
    op.create_index(
        "ix_wallet_activity_events_wallet_category_timestamp",
        "wallet_activity_events",
        ["wallet_address", "activity_category", "block_timestamp"],
    )
    op.create_index(
        "ix_wallet_activity_events_wallet_tx_hash",
        "wallet_activity_events",
        ["wallet_address", "tx_hash"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_wallet_activity_events_wallet_tx_hash",
        table_name="wallet_activity_events",
    )
    op.drop_index(
        "ix_wallet_activity_events_wallet_category_timestamp",
        table_name="wallet_activity_events",
    )
    op.drop_index(
        "ix_wallet_activity_events_wallet_timestamp",
        table_name="wallet_activity_events",
    )
    op.drop_table("wallet_activity_events")
