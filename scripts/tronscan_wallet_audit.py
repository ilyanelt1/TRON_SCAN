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
EXPECTED_TOTALS = {
    "total_events": 313,
    "incoming_events": 224,
    "outgoing_events": 89,
    "unique_counterparties": 183,
}
EXPECTED_ASSETS: dict[tuple[str, str], dict[str, int | str]] = {
    ("trc10", "1005196"): {
        "label": "KS6.ME / trc10",
        "events": 1,
        "incoming_raw": 88888888,
        "outgoing_raw": 0,
    },
    ("trc10", "1005223"): {
        "label": "Telegram@cha110 / trc10",
        "events": 1,
        "incoming_raw": 8888088,
        "outgoing_raw": 0,
    },
    ("trc10", "1005208"): {
        "label": "U212com / trc10",
        "events": 1,
        "incoming_raw": 6666666,
        "outgoing_raw": 0,
    },
    ("trc10", "1005190"): {
        "label": "ha138com / trc10",
        "events": 5,
        "incoming_raw": 1765310000,
        "outgoing_raw": 0,
    },
    ("trc10", "1005182"): {
        "label": "swapgo.io / trc10",
        "events": 4,
        "incoming_raw": 2050000,
        "outgoing_raw": 0,
    },
    ("trc10", "1005224"): {
        "label": "yh28.ai / trc10",
        "events": 1,
        "incoming_raw": 8888168,
        "outgoing_raw": 0,
    },
    ("trc20", "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"): {
        "label": "USDT / trc20",
        "events": 143,
        "incoming_raw": 846256000000,
        "outgoing_raw": 916654060000,
    },
    ("trx", "_"): {
        "label": "TRX / trx",
        "events": 157,
        "incoming_raw": 22000445,
        "outgoing_raw": 20000000,
    },
}
EXPECTED_HASHES = (
    "7a0746a82be8a210c5e653246bc33369aa7150ebd597d4caa78eac8aa746c5e4",
    "50326e937627159799fb616d2347b81f587e04627b5231f9f027e2b1ff419fc5",
    "8608f345279e07b01378e5ea9d953f42cb1c4b2daa20922ea3c4660867f36a9d",
    "9c084bbd7f521f12d61311d5a6e56faef9ac98da8eb28943c7bbeb22f3eb3681",
    "064d87efffe9908e9617c4728290d146ab2826f1a22f981b69a5350101e49278",
)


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

    print("\n=== DASHBOARD TOTALS ===")
    for key, expected in EXPECTED_TOTALS.items():
        actual = int(analytics[key])
        status = "MATCH" if actual == expected else f"DIFF (expected {expected})"
        print(f"{key:24} {actual:>8}  {status}")
    print(f"self_transfer_events:    {analytics['self_transfer_events']}")

    print("\n=== ASSET COMPARISON ===")
    print("Asset | Events | Incoming raw | Outgoing raw | Amounts | Result")
    for key, expected in EXPECTED_ASSETS.items():
        actual = result["assets"].get(key)
        events = (
            0
            if actual is None
            else sum(
                int(actual[field])
                for field in ("incoming_events", "outgoing_events", "self_transfer_events")
            )
        )
        incoming = 0 if actual is None else int(actual["incoming_amount_raw"])
        outgoing = 0 if actual is None else int(actual["outgoing_amount_raw"])
        complete = actual is not None and bool(actual["amounts_complete"])
        matches = (
            events == int(expected["events"])
            and incoming == int(expected["incoming_raw"])
            and outgoing == int(expected["outgoing_raw"])
            and complete
        )
        print(
            f"{expected['label']} | {events} | {incoming} | {outgoing} | "
            f"{'complete' if complete else 'incomplete'} | {'MATCH' if matches else 'MISMATCH'}"
        )

    extras = [asset for key, asset in result["assets"].items() if key not in EXPECTED_ASSETS]
    if extras:
        print("\nAdditional assets returned by TronScan:")
        for asset in extras:
            events = sum(
                int(asset[field])
                for field in ("incoming_events", "outgoing_events", "self_transfer_events")
            )
            print(
                f"{asset['token_name']} / {asset['asset_type']} | events={events} | "
                f"token_id={asset['token_id']} | contract={asset['contract_address']}"
            )

    print("\n=== DASHBOARD HASH CHECK ===")
    hash_results = []
    for tx_hash in EXPECTED_HASHES:
        found = tx_hash in result["hashes"]
        hash_results.append({"hash": tx_hash, "found": found})
        print(f"{tx_hash}: {'FOUND' if found else 'NOT FOUND'}")

    export_csv(analytics, result["transfers"])
    report = {
        "address_suffix": result["address_suffix"],
        "start": result["start"],
        "end": result["end"],
        "fetched": result["fetched"],
        "inserted_into_temporary_sqlite": result["inserted"],
        "dashboard_totals": {key: analytics[key] for key in EXPECTED_TOTALS},
        "hash_results": hash_results,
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
