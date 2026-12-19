"""Persist provider sync state for each wallet source.

Revision ID: 20261219_0004
Revises: 20261219_0003
"""

import sqlalchemy as sa
from alembic import op

revision = "20261219_0004"
down_revision = "20261219_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "wallets",
        sa.Column(
            "source_sync_status",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("wallets", "source_sync_status")
