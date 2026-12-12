import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.tronscan import TronScanClient, TronScanError

client = TestClient(app)
VALID_ADDRESS = "TJRabPrwbZy45sbavfc8b1D6A9K4g5e1"


def test_rejects_invalid_wallet_address() -> None:
    response = client.get("/api/v1/wallets/not-an-address/transactions")
    assert response.status_code == 422


def test_rejects_invalid_pagination() -> None:
    response = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/transactions?limit=0")
    assert response.status_code == 422


@pytest.mark.asyncio
@respx.mock
async def test_tronscan_client_parses_transaction_payload() -> None:
    route = respx.get("https://apilist.tronscanapi.com/api/transaction").mock(
        return_value=httpx.Response(200, json={"total": 1, "data": [{"hash": "abc"}]})
    )
    async with httpx.AsyncClient(base_url="https://apilist.tronscanapi.com") as http_client:
        tron_client = TronScanClient(Settings(), http_client)
        result = await tron_client.get_transactions(VALID_ADDRESS, 10, 0)
    assert route.called
    assert result["data"] == [{"hash": "abc"}]


@pytest.mark.asyncio
@respx.mock
async def test_tronscan_client_maps_http_error() -> None:
    respx.get("https://apilist.tronscanapi.com/api/transaction").mock(return_value=httpx.Response(503))
    async with httpx.AsyncClient(base_url="https://apilist.tronscanapi.com") as http_client:
        tron_client = TronScanClient(Settings(), http_client)
        with pytest.raises(TronScanError):
            await tron_client.get_transactions(VALID_ADDRESS, 10, 0)
