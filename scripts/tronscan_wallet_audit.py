"""Compare wallet analytics with TronScan using TRON_SCAN's own sync pipeline.

Uses a temporary in-memory SQLite database and never touches configured PostgreSQL.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from app.config import Settings
from app.models import Base, WalletTransfer
from app.repository import query_wallet_analytics
from app.transfer_sync import sync_wallet_transfers
from app.tronscan import TronScanClient
from app.validation import is_valid_tron_address
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

DEFAULT_ADDRESS = "TF7iL6mj17cMV6PefnAHLdz5uj8AXebU8p"


def parse_datetime(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("datetime must include a timezone")
    return parsed.astimezone(UTC)


def asset_identity(asset: dict[str, Any]) -> tuple[str, str]:
    asset_type = str(asset.get("asset_type") or "")
    token_id = asset.get("contract_address") if asset_type == "trc20" else asset.get("token_id")
    return asset_type, str(token_id or "")


def export_csv(analytics: dict[str, Any], transfers: list[WalletTransfer]) -> None:
    assets_path = Path("tronscan_audit_assets.csv")
    transfers_path = Path("tronscan_audit_transfers.csv")

    assets = analytics["assets"]
    with assets_path.open("w", encoding="utf-8-sig", newline="") as file:
        if assets:
            writer = csv.DictWriter(file, fieldnames=list(assets[0]))
            writer.writeheader()
            writer.writerows(assets)

    transfer_fields = (
        "source",
        "asset_type",
        "tx_hash",
        "block_timestamp",
        "from_address",
        "to_address",
        "contract_address",
        "token_id",
        "token_symbol",
        "token_name",
        "decimals",
        "amount_raw",
    )
    with transfers_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=transfer_fields)
        writer.writeheader()
        for item in transfers:
            writer.writerow({field: getattr(item, field) for field in transfer_fields})


async def run_audit(
    address: str,
    start: datetime | None,
    end: datetime,
    page_size: int | None,
) -> dict[str, Any]:
    settings = Settings()
    start = start or end - timedelta(days=30)  # same default window as the dashboard
    selected_page_size = settings.max_page_size if page_size is None else page_size
    if not 1 <= selected_page_size <= settings.max_page_size:
        raise ValueError(f"page size must be 1..{settings.max_page_size}")
    if start > end or end > datetime.now(UTC):
        raise ValueError(
            "invalid time range: start must precede end, and end cannot be in the future"
        )
    if settings.api_key is None or not settings.api_key.get_secret_value():
        print(
            "WARNING: TRONSCAN_API_KEY is not configured; anonymous requests may be rate-limited.",
            file=sys.stderr,
        )

    # The manual audit gets more retry attempts than the background worker.
    settings.request_max_retries = max(settings.request_max_retries, 5)
    settings.retry_backoff_seconds = max(settings.retry_backoff_seconds, 1.0)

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
                fetched, inserted = await sync_wallet_transfers(
                    session, client, settings, address, start, end, selected_page_size
                )
                analytics = query_wallet_analytics(session, address, start, end)
                transfers = list(
                    session.scalars(
                        select(WalletTransfer)
                        .where(
                            WalletTransfer.wallet_address == address,
                            WalletTransfer.block_timestamp >= start,
                            WalletTransfer.block_timestamp <= end,
                        )
                        .order_by(
                            WalletTransfer.block_timestamp.desc(),
                            WalletTransfer.tx_hash,
                            WalletTransfer.event_key,
                        )
                    )
                )
                return {
                    "address_suffix": address[-6:],
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "fetched": fetched,
                    "inserted": inserted,
                    "analytics": analytics,
                    "assets": {asset_identity(asset): asset for asset in analytics["assets"]},
                    "hashes": {item.tx_hash for item in transfers},
                    "transfers": transfers,
                }
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Audit a public TRON address against TronScan with TRON_SCAN's own sync logic."
    )
    parser.add_argument(
        "--address", default=DEFAULT_ADDRESS, help="public TRON Base58Check address"
    )
    parser.add_argument(
        "--start",
        default=None,
        help="ISO-8601 datetime; defaults to 30 days before the end time, like the dashboard",
    )
    parser.add_argument(
        "--end", default=None, help="ISO-8601 datetime; defaults to current UTC time"
    )
    parser.add_argument(
        "--page-size", type=int, default=None, help="defaults to the project setting"
    )
    args = parser.parse_args()

    if not is_valid_tron_address(args.address):
        parser.error("--address must be a valid public TRON Base58Check address")

    try:
        start = parse_datetime(args.start) if args.start else None
        end = parse_datetime(args.end) if args.end else datetime.now(UTC)
        result = asyncio.run(run_audit(args.address, start, end, args.page_size))
    except Exception as exc:
        parser.exit(1, f"TronScan audit failed: {exc}\n")

    analytics = result["analytics"]
    print("\n=== LIVE TRONSCAN AUDIT ===")
    print(f"Address suffix: {result['address_suffix']}")
    print(f"UTC interval: {result['start']} .. {result['end']}")
    print(
        f"Fetched events: {result['fetched']}; inserted into temporary SQLite: {result['inserted']}"
    )
    print("Configured PostgreSQL: not used")

    print("\n=== LIVE SOURCE TOTALS ===")
    for key in (
        "total_events",
        "ordinary_events",
        "internal_events",
        "other_events",
        "incoming_events",
        "outgoing_events",
        "self_transfer_events",
        "unique_counterparties",
    ):
        print(f"{key:24} {int(analytics[key]):>8}")

    print("\n=== LIVE ASSET TOTALS ===")
    for asset in analytics["assets"]:
        events = sum(
            int(asset[field])
            for field in ("incoming_events", "outgoing_events", "self_transfer_events")
        )
        print(
            f"{asset['token_symbol'] or asset['asset_type']} | {events} events | "
            f"in={asset['incoming_amount_raw']} raw | "
            f"out={asset['outgoing_amount_raw']} raw | "
            f"amounts={'complete' if asset['amounts_complete'] else 'incomplete'}"
        )

    hashes = [item.tx_hash for item in result["transfers"]]
    invalid_hashes = [
        tx_hash
        for tx_hash in hashes
        if len(tx_hash) != 64
        or any(character not in "0123456789abcdefABCDEF" for character in tx_hash)
    ]
    duplicate_event_keys = len(result["transfers"]) - len(
        {(item.source, item.event_key) for item in result["transfers"]}
    )
    print("\n=== LOCAL CONSISTENCY ===")
    print(f"Unique transaction hashes: {len(result['hashes'])}")
    print(f"Malformed transaction hashes: {len(invalid_hashes)}")
    print(f"Duplicate source event keys: {duplicate_event_keys}")

    export_csv(analytics, result["transfers"])
    report = {
        "address_suffix": result["address_suffix"],
        "start": result["start"],
        "end": result["end"],
        "fetched": result["fetched"],
        "inserted_into_temporary_sqlite": result["inserted"],
        "live_totals": {
            key: analytics[key]
            for key in (
                "total_events",
                "ordinary_events",
                "internal_events",
                "other_events",
                "incoming_events",
                "outgoing_events",
                "self_transfer_events",
                "unique_counterparties",
            )
        },
        "integrity": {
            "unique_transaction_hashes": len(result["hashes"]),
            "malformed_transaction_hashes": len(invalid_hashes),
            "duplicate_source_event_keys": duplicate_event_keys,
        },
        "source_breakdown": analytics["source_breakdown"],
        "assets": analytics["assets"],
        "csv_files": ["tronscan_audit_assets.csv", "tronscan_audit_transfers.csv"],
    }
    Path("tronscan_audit_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("\nCreated: tronscan_audit_assets.csv")
    print("Created: tronscan_audit_transfers.csv")
    print("Created: tronscan_audit_report.json")


if __name__ == "__main__":
    main()
