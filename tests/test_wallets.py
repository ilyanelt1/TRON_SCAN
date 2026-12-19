from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.config import Settings
from app.database import SessionLocal
from app.main import app
from app.models import Wallet
from app.repository import save_contract_events, save_transactions, save_transfers
from app.sync import default_sync_window
from app.tronscan import TronScanClient, TronScanError
from fastapi.testclient import TestClient

USDT_SYMBOL = bytes.fromhex("55534454").decode()
client = TestClient(app)
USDT_CONTRACT = "".join(("TR7NHqje", "KQxGTCi8", "q8ZY4pL8", "otSzgjLj6t"))
VALID_ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
BASE_URL = "https://apilist.tronscanapi.com"


def mock_empty_transfer_endpoints() -> None:
    respx.get(f"{BASE_URL}/api/asset/transfer").mock(
        return_value=httpx.Response(200, json={"Data": [], "total": 0, "rangeTotal": 0})
    )
    respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"token_transfers": [], "total": 0, "rangeTotal": 0},
        )
    )
    respx.get(f"{BASE_URL}/api/token_trc1155/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"token_transfers": [], "total": 0, "rangeTotal": 0},
        )
    )
    respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(200, json={"data": [], "total": 0, "rangeTotal": 0})
    )


def test_rejects_invalid_wallet_address() -> None:
    response = client.get("/api/v1/wallets/not-an-address/transactions")
    assert response.status_code == 422


def test_rejects_invalid_pagination() -> None:
    response = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/transactions?limit=0")
    assert response.status_code == 422


def test_tracks_wallet_and_lists_it() -> None:
    tracked = client.post(f"/api/v1/wallets/{VALID_ADDRESS}/track")
    listed = client.get("/api/v1/wallets")
    assert tracked.status_code == 200
    assert tracked.json()["address"] == VALID_ADDRESS
    assert listed.status_code == 200
    assert listed.json()[0]["address"] == VALID_ADDRESS


def test_filters_saved_transactions_by_inclusive_time_range() -> None:
    with SessionLocal() as session:
        session.add(Wallet(address=VALID_ADDRESS))
        session.commit()
        save_transactions(
            session,
            VALID_ADDRESS,
            [
                {"hash": "older", "timestamp": 1791547199000},
                {"hash": "inside", "timestamp": 1791547200000},
                {"hash": "newer", "timestamp": 1791547201000},
            ],
        )
    response = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transactions",
        params={
            "from_date": "2026-10-09T12:00:00Z",
            "to_date": "2026-10-09T12:00:00Z",
        },
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["transactions"][0]["tx_hash"] == "inside"


def test_rejects_naive_datetime_filter() -> None:
    response = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transactions?from_date=2026-12-01T00:00:00"
    )
    assert response.status_code == 422


def test_rejects_reversed_datetime_filter() -> None:
    response = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transactions",
        params={
            "from_date": "2026-12-12T00:00:00Z",
            "to_date": "2026-12-01T00:00:00Z",
        },
    )
    assert response.status_code == 422


@respx.mock
def test_sync_endpoint_saves_transactions_for_requested_time_window() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 1,
                "data": [
                    {
                        "hash": "tx-001",
                        "timestamp": 1791547200000,
                        "ownerAddress": VALID_ADDRESS,
                        "toAddress": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "amount": "2500000",
                    }
                ],
            },
        )
    )
    mock_empty_transfer_endpoints()
    response = client.post(
        f"/api/v1/wallets/{VALID_ADDRESS}/sync",
        json={"from_date": "2026-10-09T12:00:00Z", "to_date": "2026-10-09T13:00:00Z"},
    )
    assert response.status_code == 200
    assert response.json()["fetched"] == 1
    assert response.json()["inserted"] == 1
    assert route.called
    assert route.calls[0].request.url.params["start_timestamp"] == "1791547200000"
    query = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/transactions")
    assert query.json()["total"] == 1


@respx.mock
def test_sync_is_idempotent_for_duplicate_transaction_hash() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"hash": "repeat", "timestamp": 1791547200000}]},
        )
    )
    payload = {"from_date": "2026-10-09T12:00:00Z", "to_date": "2026-10-09T13:00:00Z"}
    mock_empty_transfer_endpoints()
    first = client.post(f"/api/v1/wallets/{VALID_ADDRESS}/sync", json=payload)
    second = client.post(f"/api/v1/wallets/{VALID_ADDRESS}/sync", json=payload)
    assert first.json()["inserted"] == 1
    assert second.json()["inserted"] == 0


@respx.mock
def test_sync_maps_upstream_failure_to_gateway_error() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(return_value=httpx.Response(503))
    response = client.post(
        f"/api/v1/wallets/{VALID_ADDRESS}/sync",
        json={"from_date": "2026-10-09T12:00:00Z", "to_date": "2026-10-09T13:00:00Z"},
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "Wallet synchronization failed"


@pytest.mark.asyncio
@respx.mock
async def test_tronscan_client_sends_api_key_and_time_range() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    settings = Settings(api_key="test-secret")
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        await TronScanClient(settings, http_client).get_transactions(
            VALID_ADDRESS,
            10,
            0,
            start_timestamp=1000,
            end_timestamp=2000,
        )
    assert route.calls[0].request.headers["TRON-PRO-API-KEY"] == "test-secret"
    assert route.calls[0].request.url.params["start_timestamp"] == "1000"
    assert route.calls[0].request.url.params["end_timestamp"] == "2000"


@pytest.mark.asyncio
@respx.mock
async def test_tronscan_client_rejects_invalid_json() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(200, content=b"not-json")
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronScanError):
            await TronScanClient(Settings(), http_client).get_transactions(VALID_ADDRESS, 10, 0)


def test_default_sync_window_uses_lookback_for_new_wallet() -> None:
    start, end = default_sync_window(None, 7)
    assert round((end - start).total_seconds()) == 7 * 24 * 60 * 60


def test_default_sync_window_rewinds_existing_checkpoint() -> None:
    checkpoint = datetime.now(UTC)
    start, end = default_sync_window(checkpoint, 30)
    assert start == checkpoint - timedelta(minutes=5)
    assert end >= checkpoint


@respx.mock
def test_transaction_details_are_fetched_and_cached() -> None:
    tx_hash = "e" * 64
    route = respx.get(f"{BASE_URL}/api/transaction-info").mock(
        return_value=httpx.Response(
            200,
            json={"hash": tx_hash, "confirmed": True, "contractRet": "SUCCESS"},
        )
    )
    with SessionLocal() as session:
        session.add(Wallet(address=VALID_ADDRESS))
        session.commit()
        save_transactions(
            session,
            VALID_ADDRESS,
            [{"hash": tx_hash, "timestamp": 1791547200000}],
        )

    path = f"/api/v1/wallets/{VALID_ADDRESS}/transactions/{tx_hash}/details"
    first = client.get(path)
    second = client.get(path)

    assert first.status_code == 200
    assert first.json()["details"]["confirmed"] is True
    assert second.json() == first.json()
    assert route.call_count == 1


def test_lists_saved_transfers_with_asset_filter() -> None:
    with SessionLocal() as session:
        session.add(Wallet(address=VALID_ADDRESS))
        session.commit()
        save_transfers(
            session,
            VALID_ADDRESS,
            [
                {
                    "source": "trx_trc10",
                    "asset_type": "trx",
                    "event_key": "trx-event",
                    "tx_hash": "a" * 64,
                    "block_timestamp": datetime(2026, 10, 9, 12, tzinfo=UTC),
                    "from_address": VALID_ADDRESS,
                    "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                    "contract_address": None,
                    "token_id": "_",
                    "token_symbol": "TRX",
                    "token_name": "TRON",
                    "decimals": 6,
                    "amount_raw": "1000000",
                    "raw_data": {"amount": 1_000_000},
                },
                {
                    "source": "trc20_trc721",
                    "asset_type": "trc20",
                    "event_key": "usdt-event",
                    "tx_hash": "b" * 64,
                    "block_timestamp": datetime(2026, 10, 9, 12, tzinfo=UTC),
                    "from_address": VALID_ADDRESS,
                    "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                    "contract_address": USDT_CONTRACT,
                    "token_id": USDT_CONTRACT,
                    "token_symbol": "USDT",
                    "token_name": "Tether USD",
                    "decimals": 6,
                    "amount_raw": "5000000",
                    "raw_data": {"quant": "5000000"},
                },
                {
                    "source": "internal",
                    "asset_type": "trx",
                    "event_key": "internal-event",
                    "tx_hash": "c" * 64,
                    "block_timestamp": datetime(2026, 10, 9, 12, tzinfo=UTC),
                    "from_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                    "to_address": VALID_ADDRESS,
                    "contract_address": None,
                    "token_id": "_",
                    "token_symbol": "TRX",
                    "token_name": "TRON",
                    "decimals": 6,
                    "amount_raw": "2500000",
                    "raw_data": {"call_value": "2500000"},
                },
                {
                    "source": "trc1155",
                    "asset_type": "trc1155",
                    "event_key": "trc1155-event",
                    "tx_hash": "d" * 64,
                    "block_timestamp": datetime(2026, 10, 9, 12, tzinfo=UTC),
                    "from_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                    "to_address": VALID_ADDRESS,
                    "contract_address": "TExample1155Contract111111",
                    "token_id": "42",
                    "token_symbol": "ART",
                    "token_name": "Example Multi Token",
                    "decimals": 0,
                    "amount_raw": "3",
                    "raw_data": {"event_type": "Transfer"},
                },
                {
                    "source": "future_provider",
                    "asset_type": "trc721",
                    "event_key": "other-provider-event",
                    "tx_hash": "e" * 64,
                    "block_timestamp": datetime(2026, 10, 9, 12, tzinfo=UTC),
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

    response = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={"asset_type": "trc20"},
    )
    trc1155_asset = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={"asset_type": "trc1155"},
    )

    ordinary = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={"source": "ordinary"},
    )
    internal = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={"source": "internal"},
    )
    trc1155_source = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={"source": "trc1155"},
    )
    exact_source = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={"source": "trc20_trc721"},
    )
    other = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={"source": "other"},
    )
    ordinary_page = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={
            "source": "ordinary",
            "from_date": "2026-10-09T12:00:00Z",
            "to_date": "2026-10-09T12:00:00Z",
            "limit": 1,
            "offset": 1,
        },
    )
    invalid_source = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/transfers",
        params={"source": "not-a-source"},
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["transfers"][0]["token_symbol"] == USDT_SYMBOL
    assert trc1155_asset.status_code == 200
    assert trc1155_asset.json()["total"] == 1
    assert trc1155_asset.json()["transfers"][0]["asset_type"] == "trc1155"
    assert ordinary.status_code == 200
    assert ordinary.json()["total"] == 3
    assert ordinary.json()["source"] == "ordinary"
    assert internal.status_code == 200
    assert internal.json()["total"] == 1
    assert internal.json()["transfers"][0]["source"] == "internal"
    assert exact_source.json()["total"] == 1
    assert trc1155_source.status_code == 200
    assert trc1155_source.json()["total"] == 1
    assert trc1155_source.json()["transfers"][0]["asset_type"] == "trc1155"
    assert other.status_code == 200
    assert other.json()["total"] == 1
    assert other.json()["transfers"][0]["source"] == "future_provider"
    assert ordinary_page.status_code == 200
    assert ordinary_page.json()["total"] == 3
    assert len(ordinary_page.json()["transfers"]) == 1
    assert ordinary_page.json()["transfers"][0]["source"] in {
        "trx_trc10",
        "trc20_trc721",
        "trc1155",
    }
    assert invalid_source.status_code == 422


def test_transactions_api_exposes_contract_activity_without_changing_transfer_analytics() -> None:
    contract_hash = "f" * 64
    staking_hash = "e" * 64
    with SessionLocal() as session:
        session.add(Wallet(address=VALID_ADDRESS))
        session.commit()
        save_transactions(
            session,
            VALID_ADDRESS,
            [
                {
                    "hash": contract_hash,
                    "timestamp": 1791547200000,
                    "ownerAddress": VALID_ADDRESS,
                    "toAddress": "TContractAddress",
                    "contractType": 31,
                    "contractData": {"contract_address": "TContractAddress"},
                    "trigger_info": {"methodName": "swapExactTokensForTokens"},
                    "contractRet": "SUCCESS",
                    "confirmed": True,
                    "revert": False,
                },
                {
                    "hash": staking_hash,
                    "timestamp": 1791547201000,
                    "ownerAddress": VALID_ADDRESS,
                    "contractType": 57,
                    "contractData": {
                        "owner_address": VALID_ADDRESS,
                        "receiver_address": "TReceiverAddress",
                        "balance": 2500000,
                        "resource": 1,
                        "lock": True,
                        "lock_period": 86400,
                    },
                    "contractRet": "SUCCESS",
                    "confirmed": True,
                    "revert": False,
                },
            ],
        )

    response = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/transactions")
    analytics = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/analytics")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    contract = next(item for item in payload["transactions"] if item["tx_hash"] == contract_hash)
    staking = next(item for item in payload["transactions"] if item["tx_hash"] == staking_hash)
    assert contract["contract_type"] == 31
    assert contract["contract_type_name"] == "TriggerSmartContract"
    assert contract["activity_category"] == "contract"
    assert contract["contract_address"] == "TContractAddress"
    assert contract["method_name"] == "swapExactTokensForTokens"
    assert contract["execution_status"] == "SUCCESS"
    assert contract["is_confirmed"] is True
    assert contract["is_reverted"] is False
    assert staking["contract_type_name"] == "DelegateResourceContract"
    assert staking["activity_category"] == "staking"
    assert staking["operation_details"] == {
        "owner_address": VALID_ADDRESS,
        "receiver_address": "TReceiverAddress",
        "resource": "ENERGY",
        "amount_raw": "2500000",
        "amount_unit": "SUN",
        "amount_field": "balance",
        "lock": True,
        "lock_period_blocks": 86400,
    }
    assert staking["operation_summary"] == (
        "Делегирование 2500000 SUN (ENERGY) → TReceiverAddress, срок 86400 блоков"
    )

    assert analytics.status_code == 200
    assert analytics.json()["total_events"] == 0


def test_contract_events_api_lists_and_filters_approval_records_separately() -> None:
    with SessionLocal() as session:
        session.add(Wallet(address=VALID_ADDRESS))
        session.commit()
        save_contract_events(
            session,
            VALID_ADDRESS,
            [
                {
                    "source": "trongrid_trc20",
                    "event_key": "approval-one",
                    "event_type": "Approval",
                    "tx_hash": "a" * 64,
                    "block_timestamp": datetime(2026, 10, 9, 12, tzinfo=UTC),
                    "from_address": VALID_ADDRESS,
                    "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                    "contract_address": USDT_CONTRACT,
                    "token_symbol": "USDT",
                    "token_name": "Tether USD",
                    "decimals": 6,
                    "value_raw": "1000000",
                    "raw_data": {"type": "Approval", "value": "1000000"},
                },
                {
                    "source": "trongrid_trc20",
                    "event_key": "permit-two",
                    "event_type": "Permit",
                    "tx_hash": "b" * 64,
                    "block_timestamp": datetime(2026, 10, 9, 13, tzinfo=UTC),
                    "from_address": VALID_ADDRESS,
                    "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                    "contract_address": USDT_CONTRACT,
                    "token_symbol": "USDT",
                    "token_name": "Tether USD",
                    "decimals": 6,
                    "value_raw": "7",
                    "raw_data": {"type": "Permit", "value": "7"},
                },
            ],
        )

    all_events = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/contract-events")
    approvals = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/contract-events",
        params={
            "event_type": "Approval",
            "from_date": "2026-10-09T12:00:00Z",
            "to_date": "2026-10-09T12:00:00Z",
        },
    )
    analytics = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/analytics")

    assert all_events.status_code == 200
    assert all_events.json()["enabled"] is False
    assert all_events.json()["total"] == 2
    assert approvals.status_code == 200
    assert approvals.json()["total"] == 1
    assert approvals.json()["events"][0]["event_type"] == "Approval"
    assert approvals.json()["events"][0]["value_raw"] == "1000000"
    assert approvals.json()["events"][0]["raw_data"]["type"] == "Approval"
    assert analytics.status_code == 200
    assert analytics.json()["total_events"] == 0
