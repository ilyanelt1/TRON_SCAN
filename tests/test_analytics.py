from datetime import UTC, datetime, timedelta

from app.database import SessionLocal
from app.main import app
from app.repository import save_transfers, track_wallet
from fastapi.testclient import TestClient

ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
INCOMING_ADDRESS = "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8"
OUTGOING_ADDRESS = "TAUNrn5aH3L7u9W7aT7h8z9x9v6y5w4x3"


def test_wallet_analytics_summarizes_exact_raw_amounts() -> None:
    start = datetime(2026, 12, 10, tzinfo=UTC)
    end = start + timedelta(days=1)
    with SessionLocal() as session:
        track_wallet(session, ADDRESS)
        save_transfers(
            session,
            ADDRESS,
            [
                {
                    "source": "trc20_trc721",
                    "asset_type": "trc20",
                    "event_key": "incoming-usdt",
                    "tx_hash": "1" * 64,
                    "block_timestamp": start + timedelta(hours=1),
                    "from_address": INCOMING_ADDRESS,
                    "to_address": ADDRESS,
                    "contract_address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                    "token_id": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                    "token_symbol": "USDT",
                    "token_name": "Tether USD",
                    "decimals": 6,
                    "amount_raw": "2500000",
                    "raw_data": {},
                },
                {
                    "source": "trc20_trc721",
                    "asset_type": "trc20",
                    "event_key": "outgoing-usdt",
                    "tx_hash": "2" * 64,
                    "block_timestamp": start + timedelta(hours=2),
                    "from_address": ADDRESS,
                    "to_address": OUTGOING_ADDRESS,
                    "contract_address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                    "token_id": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                    "token_symbol": "USDT",
                    "token_name": "Tether USD",
                    "decimals": 6,
                    "amount_raw": "500000",
                    "raw_data": {},
                },
                {
                    "source": "trx_trc10",
                    "asset_type": "trx",
                    "event_key": "self-trx",
                    "tx_hash": "3" * 64,
                    "block_timestamp": start + timedelta(hours=3),
                    "from_address": ADDRESS,
                    "to_address": ADDRESS,
                    "contract_address": None,
                    "token_id": "_",
                    "token_symbol": "TRX",
                    "token_name": "TRON",
                    "decimals": 6,
                    "amount_raw": "1000",
                    "raw_data": {},
                },
                {
                    "source": "internal",
                    "asset_type": "trx",
                    "event_key": "internal-trx",
                    "tx_hash": "4" * 64,
                    "block_timestamp": start + timedelta(hours=4),
                    "from_address": INCOMING_ADDRESS,
                    "to_address": ADDRESS,
                    "contract_address": None,
                    "token_id": "_",
                    "token_symbol": "TRX",
                    "token_name": "TRON",
                    "decimals": 6,
                    "amount_raw": "2500",
                    "raw_data": {},
                },
                {
                    "source": "trc1155",
                    "asset_type": "trc1155",
                    "event_key": "trc1155-transfer",
                    "tx_hash": "6" * 64,
                    "block_timestamp": start + timedelta(hours=6),
                    "from_address": INCOMING_ADDRESS,
                    "to_address": ADDRESS,
                    "contract_address": "TTrc1155ContractExample111111",
                    "token_id": "42",
                    "token_symbol": "ART",
                    "token_name": "Example Multi Token",
                    "decimals": 0,
                    "amount_raw": "3",
                    "raw_data": {},
                },
                {
                    "source": "future_provider",
                    "asset_type": "trc20",
                    "event_key": "unknown-source",
                    "tx_hash": "5" * 64,
                    "block_timestamp": start + timedelta(hours=5),
                    "from_address": None,
                    "to_address": None,
                    "contract_address": "TUnknownContractAddress123456",
                    "token_id": "TUnknownContractAddress123456",
                    "token_symbol": "UNKNOWN",
                    "token_name": "Unknown Token",
                    "decimals": 6,
                    "amount_raw": "1",
                    "raw_data": {},
                },
            ],
        )

    client = TestClient(app)
    response = client.get(
        f"/api/v1/wallets/{ADDRESS}/analytics",
        params={"from_date": start.isoformat(), "to_date": end.isoformat()},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 6
    assert payload["ordinary_events"] == 4
    assert payload["internal_events"] == 1
    assert payload["other_events"] == 1
    assert payload["incoming_events"] == 3
    assert payload["outgoing_events"] == 1
    assert payload["self_transfer_events"] == 1
    assert payload["unique_counterparties"] == 2
    assert payload["source_breakdown"] == [
        {
            "source": "future_provider",
            "category": "other",
            "events": 1,
            "incoming_events": 0,
            "outgoing_events": 0,
            "self_transfer_events": 0,
            "unique_counterparties": 0,
        },
        {
            "source": "internal",
            "category": "internal",
            "events": 1,
            "incoming_events": 1,
            "outgoing_events": 0,
            "self_transfer_events": 0,
            "unique_counterparties": 1,
        },
        {
            "source": "trc1155",
            "category": "ordinary",
            "events": 1,
            "incoming_events": 1,
            "outgoing_events": 0,
            "self_transfer_events": 0,
            "unique_counterparties": 1,
        },
        {
            "source": "trc20_trc721",
            "category": "ordinary",
            "events": 2,
            "incoming_events": 1,
            "outgoing_events": 1,
            "self_transfer_events": 0,
            "unique_counterparties": 2,
        },
        {
            "source": "trx_trc10",
            "category": "ordinary",
            "events": 1,
            "incoming_events": 0,
            "outgoing_events": 0,
            "self_transfer_events": 1,
            "unique_counterparties": 0,
        },
    ]

    usdt = next(
        asset
        for asset in payload["assets"]
        if asset["asset_type"] == "trc20" and asset["source"] == "trc20_trc721"
    )
    internal_trx = next(
        asset for asset in payload["assets"] if asset["source"] == "internal"
    )
    assert internal_trx["source_category"] == "internal"
    assert internal_trx["incoming_amount_raw"] == "2500"
    trc1155_asset = next(
        asset for asset in payload["assets"] if asset["source"] == "trc1155"
    )
    assert trc1155_asset["token_id"] == str(42)
    assert trc1155_asset["incoming_amount_raw"] == "3"
    assert usdt["incoming_amount_raw"] == "2500000"
    assert usdt["outgoing_amount_raw"] == "500000"
    assert usdt["amounts_complete"] is True


def test_wallet_analytics_rejects_future_date() -> None:
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    client = TestClient(app)
    response = client.get(
        f"/api/v1/wallets/{ADDRESS}/analytics",
        params={"to_date": future},
    )
    assert response.status_code == 422


def test_dashboard_page_is_served() -> None:
    response = TestClient(app).get("/dashboard")
    assert response.status_code == 200
    assert "TRON_SCAN" in response.text
    assert 'id="address"' in response.text
