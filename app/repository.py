from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import Wallet, WalletActivityEvent, WalletTransaction, WalletTransfer

ORDINARY_TRANSFER_SOURCES = ("trx_trc10", "trc20_trc721", "trc1155")
KNOWN_TRANSFER_SOURCES = (*ORDINARY_TRANSFER_SOURCES, "internal")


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


def _checkpoint_is_behind(current: datetime | None, candidate: datetime) -> bool:
    if current is None:
        return True
    current_utc = current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
    candidate_utc = (
        candidate.replace(tzinfo=UTC) if candidate.tzinfo is None else candidate.astimezone(UTC)
    )
    return candidate_utc > current_utc


def mark_wallet_synced(session: Session, address: str, synced_through: datetime) -> None:
    wallet = session.get(Wallet, address)
    if wallet is None:
        raise ValueError("wallet must be tracked before updating its synchronization checkpoint")
    if _checkpoint_is_behind(wallet.last_synced_at, synced_through):
        wallet.last_synced_at = synced_through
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
    if _checkpoint_is_behind(wallet.transfers_synced_at, synced_through):
        wallet.transfers_synced_at = synced_through
        session.commit()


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
    source: str | None = None,
) -> tuple[list[WalletTransfer], int]:
    filters = [WalletTransfer.wallet_address == address]
    if from_date is not None:
        filters.append(WalletTransfer.block_timestamp >= from_date)
    if to_date is not None:
        filters.append(WalletTransfer.block_timestamp <= to_date)
    if asset_type is not None:
        filters.append(WalletTransfer.asset_type == asset_type)
    if source == "ordinary":
        filters.append(WalletTransfer.source.in_(ORDINARY_TRANSFER_SOURCES))
    elif source == "other":
        filters.append(WalletTransfer.source.not_in(KNOWN_TRANSFER_SOURCES))
    elif source is not None:
        filters.append(WalletTransfer.source == source)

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


def query_wallet_analytics(
    session: Session,
    address: str,
    from_date: datetime,
    to_date: datetime,
) -> dict[str, object]:
    statement = (
        select(WalletTransfer)
        .where(
            WalletTransfer.wallet_address == address,
            WalletTransfer.block_timestamp >= from_date,
            WalletTransfer.block_timestamp <= to_date,
        )
        .order_by(WalletTransfer.block_timestamp, WalletTransfer.id)
    )

    assets: dict[
        tuple[str, str, str | None, str | None, str | None, str | None, int | None],
        dict[str, Any],
    ] = {}
    counterparties: dict[str, dict[str, int]] = {}
    source_summaries: dict[str, dict[str, Any]] = {}
    source_counterparties: dict[str, set[str]] = {}
    ordinary_events = 0
    internal_events = 0
    other_events = 0
    total_events = 0
    incoming_events = 0
    outgoing_events = 0
    self_transfer_events = 0

    for transfer in session.scalars(statement).yield_per(1000):
        total_events += 1
        source = transfer.source
        category = (
            "ordinary"
            if source in ORDINARY_TRANSFER_SOURCES
            else "internal"
            if source == "internal"
            else "other"
        )
        if category == "ordinary":
            ordinary_events += 1
        elif category == "internal":
            internal_events += 1
        else:
            other_events += 1

        source_summary = source_summaries.setdefault(
            source,
            {
                "source": source,
                "category": category,
                "events": 0,
                "incoming_events": 0,
                "outgoing_events": 0,
                "self_transfer_events": 0,
            },
        )
        source_summary["events"] += 1
        is_incoming = transfer.to_address == address and transfer.from_address != address
        is_outgoing = transfer.from_address == address and transfer.to_address != address
        is_self_transfer = transfer.from_address == address and transfer.to_address == address

        key = (
            source,
            transfer.asset_type,
            transfer.contract_address,
            transfer.token_id,
            transfer.token_symbol,
            transfer.token_name,
            transfer.decimals,
        )
        asset = assets.setdefault(
            key,
            {
                "source": source,
                "source_category": category,
                "asset_type": transfer.asset_type,
                "contract_address": transfer.contract_address,
                "token_id": transfer.token_id,
                "token_symbol": transfer.token_symbol,
                "token_name": transfer.token_name,
                "decimals": transfer.decimals,
                "incoming_amount_raw": 0,
                "outgoing_amount_raw": 0,
                "incoming_events": 0,
                "outgoing_events": 0,
                "self_transfer_events": 0,
                "amounts_complete": True,
            },
        )

        amount_raw = transfer.amount_raw
        amount: int | None = None
        if amount_raw is not None:
            try:
                amount = int(amount_raw)
            except ValueError:
                asset["amounts_complete"] = False
        else:
            asset["amounts_complete"] = False

        if is_incoming:
            incoming_events += 1
            source_summary["incoming_events"] += 1
            asset["incoming_events"] += 1
            if amount is not None:
                asset["incoming_amount_raw"] += amount
            counterparty = transfer.from_address
            if counterparty:
                counts = counterparties.setdefault(
                    counterparty,
                    {"events": 0, "incoming_events": 0, "outgoing_events": 0},
                )
                counts["events"] += 1
                counts["incoming_events"] += 1
                source_counterparties.setdefault(source, set()).add(counterparty)
        elif is_outgoing:
            outgoing_events += 1
            source_summary["outgoing_events"] += 1
            asset["outgoing_events"] += 1
            if amount is not None:
                asset["outgoing_amount_raw"] += amount
            counterparty = transfer.to_address
            if counterparty:
                counts = counterparties.setdefault(
                    counterparty,
                    {"events": 0, "incoming_events": 0, "outgoing_events": 0},
                )
                counts["events"] += 1
                counts["outgoing_events"] += 1
                source_counterparties.setdefault(source, set()).add(counterparty)
        elif is_self_transfer:
            self_transfer_events += 1
            source_summary["self_transfer_events"] += 1
            asset["self_transfer_events"] += 1

    source_rows = [
        {
            **summary,
            "unique_counterparties": len(source_counterparties.get(source, set())),
        }
        for source, summary in sorted(source_summaries.items())
    ]

    asset_rows = sorted(
        assets.values(),
        key=lambda item: (
            str(item["source"]),
            str(item["asset_type"]),
            str(item["token_symbol"] or ""),
            str(item["contract_address"] or ""),
            str(item["token_id"] or ""),
        ),
    )
    counterparty_rows = [
        {"address": counterparty, **counts}
        for counterparty, counts in sorted(
            counterparties.items(),
            key=lambda item: (-item[1]["events"], item[0]),
        )[:20]
    ]

    return {
        "address": address,
        "from_date": from_date,
        "to_date": to_date,
        "total_events": total_events,
        "ordinary_events": ordinary_events,
        "internal_events": internal_events,
        "other_events": other_events,
        "incoming_events": incoming_events,
        "outgoing_events": outgoing_events,
        "self_transfer_events": self_transfer_events,
        "unique_counterparties": len(counterparties),
        "source_breakdown": source_rows,
        "assets": [
            {
                **asset,
                "incoming_amount_raw": str(asset["incoming_amount_raw"]),
                "outgoing_amount_raw": str(asset["outgoing_amount_raw"]),
            }
            for asset in asset_rows
        ],
        "counterparties": counterparty_rows,
    }


def save_wallet_activity_events(
    session: Session,
    address: str,
    events: list[dict[str, object]],
) -> int:
    if session.get(Wallet, address) is None:
        session.add(Wallet(address=address, is_active=True))
        session.flush()

    inserted = 0
    dialect = session.get_bind().dialect.name
    required_fields = (
        "source",
        "activity_category",
        "activity_type",
        "event_key",
        "tx_hash",
        "block_timestamp",
        "raw_data",
    )
    string_fields = ("source", "activity_category", "activity_type", "event_key", "tx_hash")
    allowed_fields = {
        *required_fields,
        "event_index",
        "provider_event_id",
        "contract_address",
        "actor_address",
        "counterparty_address",
        "status",
        "is_confirmed",
        "is_reverted",
        "value_raw",
        "value_unit",
        "normalized_data",
    }
    for index, event in enumerate(events):
        missing = [field for field in required_fields if field not in event]
        if missing:
            raise ValueError(
                f"wallet activity event at index {index} is missing: {', '.join(missing)}"
            )
        invalid = [
            field
            for field in string_fields
            if not isinstance(event[field], str) or not event[field]
        ]
        if invalid:
            raise ValueError(
                "wallet activity event at index "
                f"wallet activity event at index {index} "
                f"has invalid string fields: {invalid!r}"
.join(invalid)}"
            )
        unsupported = set(event) - allowed_fields
        if unsupported:
            raise ValueError(
                f"wallet activity event at index {index} has unsupported fields: "
                f"{', '.join(sorted(unsupported))}"
            )
        timestamp = event["block_timestamp"]
        if (
            not isinstance(timestamp, datetime)
            or timestamp.tzinfo is None
            or timestamp.utcoffset() is None
        ):
            raise ValueError(
                f"wallet activity event at index {index} must have a timezone-aware block_timestamp"
            )
        raw_data = event["raw_data"]
        if not isinstance(raw_data, dict):
            raise ValueError(f"wallet activity event at index {index} has invalid raw_data")
        normalized_data = event.get("normalized_data")
        if normalized_data is not None and not isinstance(normalized_data, dict):
            raise ValueError(
                f"wallet activity event at index {index} has invalid normalized_data"
            )

        record = {
            "wallet_address": address,
            **event,
            "block_timestamp": timestamp.astimezone(UTC),
        }
        statement: Any
        if dialect == "postgresql":
            statement = (
                pg_insert(WalletActivityEvent)
                .values(**record)
                .on_conflict_do_nothing(
                    index_elements=["wallet_address", "source", "event_key"]
                )
            )
        elif dialect == "sqlite":
            statement = (
                sqlite_insert(WalletActivityEvent)
                .values(**record)
                .on_conflict_do_nothing(
                    index_elements=["wallet_address", "source", "event_key"]
                )
            )
        else:
            raise RuntimeError(f"unsupported database dialect: {dialect}")
        result = session.execute(statement)
        inserted += int(getattr(result, "rowcount", 0) or 0)

    session.commit()
    return inserted


def query_wallet_activity_events(
    session: Session,
    address: str,
    limit: int,
    offset: int,
    from_date: datetime | None,
    to_date: datetime | None,
    category: str | None = None,
    source: str | None = None,
    status: str | None = None,
) -> tuple[list[WalletActivityEvent], int]:
    filters = [WalletActivityEvent.wallet_address == address]
    if from_date is not None:
        filters.append(WalletActivityEvent.block_timestamp >= from_date)
    if to_date is not None:
        filters.append(WalletActivityEvent.block_timestamp <= to_date)
    if category is not None:
        filters.append(WalletActivityEvent.activity_category == category)
    if source is not None:
        filters.append(WalletActivityEvent.source == source)
    if status is not None:
        filters.append(WalletActivityEvent.status == status)

    count_statement = select(func.count()).select_from(WalletActivityEvent).where(*filters)
    statement = (
        select(WalletActivityEvent)
        .where(*filters)
        .order_by(
            WalletActivityEvent.block_timestamp.desc(),
            WalletActivityEvent.tx_hash,
            WalletActivityEvent.event_key,
        )
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(statement)), session.scalar(count_statement) or 0
