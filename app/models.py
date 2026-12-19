from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Wallet(Base):
    __tablename__ = "wallets"

    address: Mapped[str] = mapped_column(String(34), primary_key=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    transfers_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    contract_events_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    source_sync_status: Mapped[dict[str, object]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
    )

    transactions: Mapped[list[WalletTransaction]] = relationship(
        back_populates="wallet",
        cascade="all, delete-orphan",
    )
    transfers: Mapped[list[WalletTransfer]] = relationship(
        back_populates="wallet",
        cascade="all, delete-orphan",
    )
    contract_events: Mapped[list[WalletContractEvent]] = relationship(
        back_populates="wallet",
        cascade="all, delete-orphan",
    )


class WalletTransaction(Base):
    __tablename__ = "wallet_transactions"
    __table_args__ = (
        UniqueConstraint("wallet_address", "tx_hash", name="uq_wallet_transaction_hash"),
        Index("ix_wallet_transactions_wallet_timestamp", "wallet_address", "block_timestamp"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    wallet_address: Mapped[str] = mapped_column(
        ForeignKey("wallets.address", ondelete="CASCADE"),
        nullable=False,
    )
    tx_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    block_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    from_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    amount: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_data: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    details_data: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)

    wallet: Mapped[Wallet] = relationship(back_populates="transactions")


class WalletTransfer(Base):
    __tablename__ = "wallet_transfers"
    __table_args__ = (
        UniqueConstraint(
            "wallet_address",
            "source",
            "event_key",
            name="uq_wallet_transfer_event",
        ),
        Index("ix_wallet_transfers_wallet_timestamp", "wallet_address", "block_timestamp"),
        Index(
            "ix_wallet_transfers_wallet_asset_timestamp",
            "wallet_address",
            "asset_type",
            "block_timestamp",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    wallet_address: Mapped[str] = mapped_column(
        ForeignKey("wallets.address", ondelete="CASCADE"),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(16), nullable=False)
    event_key: Mapped[str] = mapped_column(String(128), nullable=False)
    tx_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    block_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    from_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contract_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    token_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    decimals: Mapped[int | None] = mapped_column(nullable=True)
    amount_raw: Mapped[str | None] = mapped_column(String(256), nullable=True)
    raw_data: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)

    wallet: Mapped[Wallet] = relationship(back_populates="transfers")


class WalletContractEvent(Base):
    __tablename__ = "wallet_contract_events"
    __table_args__ = (
        UniqueConstraint(
            "wallet_address",
            "source",
            "event_key",
            name="uq_wallet_contract_event",
        ),
        Index(
            "ix_wallet_contract_events_wallet_timestamp",
            "wallet_address",
            "block_timestamp",
        ),
        Index(
            "ix_wallet_contract_events_wallet_type_timestamp",
            "wallet_address",
            "event_type",
            "block_timestamp",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    wallet_address: Mapped[str] = mapped_column(
        ForeignKey("wallets.address", ondelete="CASCADE"),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    event_key: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    tx_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    block_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    from_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contract_address: Mapped[str] = mapped_column(String(64), nullable=False)
    token_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    decimals: Mapped[int | None] = mapped_column(nullable=True)
    value_raw: Mapped[str | None] = mapped_column(String(256), nullable=True)
    raw_data: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)

    wallet: Mapped[Wallet] = relationship(back_populates="contract_events")
