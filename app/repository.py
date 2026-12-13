from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import Wallet, WalletTransaction, WalletTransfer


def track_wallet(session: Session, address: str) -> Wallet:
    wallet = session.get(Wallet, address)
    if wallet is None:
        wallet = Wallet(address=address, is_active=True)
        session.add(wallet)
    else:
        wallet.is_active = True
    session.commit()
    session.refresh(wallet)
    return wallet


def list_wallets(session: Session) -> list[Wallet]:
    statement = select(Wallet).order_by(Wallet.created_at.desc())
    return list(session.scalars(statement))


def save_transactions(
    session: Session,
    address: str,
    transactions: list[dict[str, object]],
) -> int:
    if session.get(Wallet, address) is None:
        session.add(Wallet(address=address, is_active=True))
        session.flush()

    inserted = 0
    for item in transactions:
        tx_hash = item.get("hash")
        timestamp = item.get("timestamp")
        if not isinstance(tx_hash, str) or not tx_hash or not isinstance(timestamp, (int, float)):
            continue
        tx_time = datetime.fromtimestamp(timestamp / 1000, tz=UTC)
        record = {
            "wallet_address": address,
            "tx_hash": tx_hash,
            "block_timestamp": tx_time,
            "from_address": (
                item.get("ownerAddress") if isinstance(item.get("ownerAddress"), str) else None
            ),
            "to_address": item.get("toAddress") if isinstance(item.get("toAddress"), str) else None,
            "amount": str(item["amount"]) if item.get("amount") is not None else None,
            "raw_data": item,
        }
        dialect = session.get_bind().dialect.name
        statement: Any
        if dialect == "postgresql":
            statement = (
                pg_insert(WalletTransaction)
                .values(**record)
                .on_conflict_do_nothing(index_elements=["wallet_address", "tx_hash"])
            )
        elif dialect == "sqlite":
            statement = (
                sqlite_insert(WalletTransaction)
                .values(**record)
                .on_conflict_do_nothing(index_elements=["wallet_address", "tx_hash"])
            )
        else:
            raise RuntimeError(f"unsupported database dialect: {dialect}")
        result = session.execute(statement)
        inserted += int(getattr(result, "rowcount", 0) or 0)

    session.commit()
    return inserted


def mark_wallet_synced(session: Session, address: str, synced_through: datetime) -> None:
    if synced_through.tzinfo is None:
        raise ValueError("synchronization checkpoint must be timezone-aware")
    checkpoint = synced_through.astimezone(UTC)
    statement = (
        update(Wallet)
        .where(Wallet.address == address)
        .values(
            last_synced_at=case(
                (Wallet.last_synced_at.is_(None), checkpoint),
                (Wallet.last_synced_at < checkpoint, checkpoint),
                else_=Wallet.last_synced_at,
            )
        )
    )
    result = session.execute(statement)
    if result.rowcount == 0:
        session.rollback()
        raise ValueError("wallet must be tracked before updating its synchronization checkpoint")
    session.commit()


def query_transactions(
    session: Session,
    address: str,
    limit: int,
    offset: int,
    from_date: datetime | None,
    to_date: datetime | None,
) -> tuple[list[WalletTransaction], int]:
    filters = [WalletTransaction.wallet_address == address]
    if from_date is not None:
        filters.append(WalletTransaction.block_timestamp >= from_date)
    if to_date is not None:
        filters.append(WalletTransaction.block_timestamp <= to_date)
    count_statement = select(func.count()).select_from(WalletTransaction).where(*filters)
    statement = (
        select(WalletTransaction)
        .where(*filters)
        .order_by(WalletTransaction.block_timestamp.desc(), WalletTransaction.tx_hash)
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(statement)), session.scalar(count_statement) or 0


def save_transfers(
    session: Session,
    address: str,
    transfers: list[dict[str, object]],
) -> int:
    if session.get(Wallet, address) is None:
        session.add(Wallet(address=address, is_active=True))
        session.flush()

    inserted = 0
    dialect = session.get_bind().dialect.name
    for transfer in transfers:
        record = {"wallet_address": address, **transfer}
        statement: Any
        if dialect == "postgresql":
            statement = (
                pg_insert(WalletTransfer)
                .values(**record)
                .on_conflict_do_nothing(index_elements=["wallet_address", "source", "event_key"])
            )
        elif dialect == "sqlite":
            statement = (
                sqlite_insert(WalletTransfer)
                .values(**record)
                .on_conflict_do_nothing(index_elements=["wallet_address", "source", "event_key"])
            )
        else:
            raise RuntimeError(f"unsupported database dialect: {dialect}")
        result = session.execute(statement)
        inserted += int(getattr(result, "rowcount", 0) or 0)

    session.commit()
    return inserted


def mark_transfers_synced(
    session: Session,
    address: str,
    synced_through: datetime,
) -> None:
    wallet = session.get(Wallet, address)
    if wallet is None:
        raise ValueError("wallet must be tracked before updating its transfer checkpoint")
    if synced_through.tzinfo is None:
        raise ValueError("transfer checkpoint must be timezone-aware")
    checkpoint = synced_through.astimezone(UTC)
    statement = (
        update(Wallet)
        .where(Wallet.address == address)
        .values(
            transfers_synced_at=case(
                (Wallet.transfers_synced_at.is_(None), checkpoint),
                (Wallet.transfers_synced_at < checkpoint, checkpoint),
                else_=Wallet.transfers_synced_at,
            )
        )
    )
    result = session.execute(statement)
    if result.rowcount == 0:
        session.rollback()
        raise ValueError("wallet must be tracked before updating its transfer checkpoint")
    session.commit()


def query_transfers_for_analytics(
    session: Session,
    address: str,
    from_date: datetime | None,
    to_date: datetime | None,
) -> list[WalletTransfer]:
    filters = [WalletTransfer.wallet_address == address]
    if from_date is not None:
        filters.append(WalletTransfer.block_timestamp >= from_date)
    if to_date is not None:
        filters.append(WalletTransfer.block_timestamp <= to_date)
    statement = (
        select(WalletTransfer)
        .where(*filters)
        .order_by(WalletTransfer.block_timestamp.desc(), WalletTransfer.event_key)
    )
    return list(session.scalars(statement))


def get_transaction(
    session: Session,
    address: str,
    tx_hash: str,
) -> WalletTransaction | None:
    statement = select(WalletTransaction).where(
        WalletTransaction.wallet_address == address,
        WalletTransaction.tx_hash == tx_hash,
    )
    return session.scalar(statement)


def save_transaction_details(
    session: Session,
    transaction: WalletTransaction,
    details: dict[str, object],
) -> None:
    transaction.details_data = details
    session.commit()


def query_transfers(
    session: Session,
    address: str,
    limit: int,
    offset: int,
    from_date: datetime | None,
    to_date: datetime | None,
    asset_type: str | None,
) -> tuple[list[WalletTransfer], int]:
    filters = [WalletTransfer.wallet_address == address]
    if from_date is not None:
        filters.append(WalletTransfer.block_timestamp >= from_date)
    if to_date is not None:
        filters.append(WalletTransfer.block_timestamp <= to_date)
    if asset_type is not None:
        filters.append(WalletTransfer.asset_type == asset_type)

    count_statement = select(func.count()).select_from(WalletTransfer).where(*filters)
    statement = (
        select(WalletTransfer)
        .where(*filters)
        .order_by(
            WalletTransfer.block_timestamp.desc(),
            WalletTransfer.tx_hash,
            WalletTransfer.event_key,
        )
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(statement)), session.scalar(count_statement) or 0
