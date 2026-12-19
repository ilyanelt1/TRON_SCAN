"""Opt-in live-wallet end-to-end verification using an isolated SQLite database."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from app.config import Settings
from app.models import Base, Wallet, WalletTransaction, WalletTransfer
from app.repository import track_wallet
from app.sync import sync_wallet
from app.transfer_sync import sync_wallet_transfers
from app.tronscan import TronScanClient
from app.validation import validate_tron_address
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


def _report(
    address: str,
    days: int,
    transaction_result: tuple[int, int],
    transfer_result: tuple[int, int],
    repeated_transaction_result: tuple[int, int],
    repeated_transfer_result: tuple[int, int],
    transaction_count: int,
    transfer_count: int,
    wallet: Wallet | None,
) -> dict[str, Any]:
    if wallet is None:
        raise RuntimeError("wallet record was not persisted")
    if wallet.last_synced_at is None or wallet.transfers_synced_at is None:
        raise RuntimeError("one or more synchronization checkpoints were not advanced")
    if repeated_transaction_result[1] != 0:
        raise RuntimeError("repeated transaction synchronization inserted duplicate records")
    if repeated_transfer_result[1] != 0:
        raise RuntimeError("repeated transfer synchronization inserted duplicate records")

    return {
        "address_suffix": address[-6:],
        "window_days": days,
        "transactions": {
            "first_fetched": transaction_result[0],
            "first_inserted": transaction_result[1],
            "second_inserted": repeated_transaction_result[1],
            "stored": transaction_count,
            "checkpoint_advanced": True,
        },
        "transfers": {
            "first_fetched": transfer_result[0],
            "first_inserted": transfer_result[1],
            "second_inserted": repeated_transfer_result[1],
            "stored": transfer_count,
            "checkpoint_advanced": True,
        },
        "idempotency": "passed",
        "source_sync_status": wallet.source_sync_status,
        "database": "temporary SQLite database; no configured PostgreSQL database was used",
    }


async def run_e2e(address: str, days: int, page_size: int) -> dict[str, Any]:
    settings = Settings()
    if page_size < 1 or page_size > settings.max_page_size:
        raise ValueError(f"page_size must be between 1 and {settings.max_page_size}")

    now = datetime.now(UTC)
    start = now - timedelta(days=days)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    try:
        async with httpx.AsyncClient(
            base_url=settings.api_base_url,
            timeout=settings.request_timeout_seconds,
        ) as http_client:
            client = TronScanClient(settings, http_client)
            with session_factory() as session:
                track_wallet(session, address)

                first_transactions = await sync_wallet(
                    session, client, settings, address, start, now, page_size
                )
                first_transfers = await sync_wallet_transfers(
                    session, client, settings, address, start, now, page_size
                )

                repeated_transactions = await sync_wallet(
                    session, client, settings, address, start, now, page_size
                )
                repeated_transfers = await sync_wallet_transfers(
                    session, client, settings, address, start, now, page_size
                )

                transaction_count = session.query(WalletTransaction).count()
                transfer_count = session.query(WalletTransfer).count()
                wallet = session.get(Wallet, address)

                return _report(
                    address,
                    days,
                    first_transactions,
                    first_transfers,
                    repeated_transactions,
                    repeated_transfers,
                    transaction_count,
                    transfer_count,
                    wallet,
                )
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Synchronize a public TRON address twice against live TronScan endpoints, "
            "using only a temporary SQLite database."
        )
    )
    parser.add_argument("address", help="Public TRON Base58Check address")
    parser.add_argument("--days", type=int, default=30, help="Look-back interval (1-365 days)")
    parser.add_argument("--page-size", type=int, default=50, help="Page size for each API")
    args = parser.parse_args()

    if not 1 <= args.days <= 365:
        parser.error("--days must be between 1 and 365")

    try:
        validate_tron_address(args.address)
        result = asyncio.run(run_e2e(args.address, args.days, args.page_size))
    except Exception as exc:
        parser.exit(1, f"Live wallet E2E failed: {exc}\n")

    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
