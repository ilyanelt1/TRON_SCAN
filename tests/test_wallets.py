import httpx
import pytest
import respx

from app.config import Settings
from app.main import app
from app.tronscan import TronScanClient, TronScanError
from fastapi.testclient import TestClient

client = TestClient(app)
VALID_ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
BASE_URL = "https://apilist.tronscanapi.com"


def test_rejects_invalid_wallet_address() -> None:
    response = client.get("/api/v1/wallets/not-an-address/transactions")
    assert response.status_code == 422


def test_rejects_invalid_pagination() -> None:
    response = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/transactions?limit=0")
    assert response.status_code == 422


@respx.mock
def test_wallet_transactions_endpoint_returns_public_data() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(
            200,
            json={"total": 1, "data": [{"hash": "transaction-hash"}]},
        )
    )
    response = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/transactions")
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["transactions"][0]["hash"] == "transaction-hash"
    assert route.called


@respx.mock
def test_wallet_endpoint_hides_upstream_error_details() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(return_value=httpx.Response(503))
    response = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/transactions")
    assert response.status_code == 502
    assert response.json()["detail"] == "Unable to retrieve wallet transactions"


@pytest.mark.asyncio
@respx.mock
async def test_tronscan_client_parses_transaction_payload() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(200, json={"total": 1, "data": [{"hash": "abc"}]})
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        tron_client = TronScanClient(Settings(), http_client)
        result = await tron_client.get_transactions(VALID_ADDRESS, 10, 0)
    assert route.called
    assert result["data"] == [{"hash": "abc"}]


@pytest.mark.asyncio
@respx.mock
async def test_tronscan_client_sends_api_key() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    settings = Settings(api_key="test-secret")
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        await TronScanClient(settings, http_client).get_transactions(VALID_ADDRESS, 10, 0)
    assert route.calls[0].request.headers["TRON-PRO-API-KEY"] == "test-secret"


@pytest.mark.asyncio
@respx.mock
async def test_tronscan_client_maps_http_error() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(return_value=httpx.Response(503))
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        tron_client = TronScanClient(Settings(), http_client)
        with pytest.raises(TronScanError):
            await tron_client.get_transactions(VALID_ADDRESS, 10, 0)


@pytest.mark.asyncio
@respx.mock
async def test_tronscan_client_rejects_unexpected_payload() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(200, json={"data": "not-a-list"})
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronScanError):
            await TronScanClient(settings=Settings(), client=http_client).get_transactions(
                VALID_ADDRESS,
                10,
                0,
            )
