import httpx
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.tronscan import TronScanClient, TronScanError

client = TestClient(app)
ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
BASE_URL = "https://apilist.tronscanapi.com"


def test_wallet_endpoint_enforces_configured_page_limit(monkeypatch) -> None:
    monkeypatch.setattr("app.main.get_settings", lambda: Settings(max_page_size=10))
    response = client.get(f"/api/v1/wallets/{ADDRESS}/transactions?limit=20")
    assert response.status_code == 422


@respx.mock
def test_wallet_endpoint_falls_back_when_total_is_not_an_integer() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(200, json={"total": "unknown", "data": [{"hash": "abc"}]})
    )
    response = client.get(f"/api/v1/wallets/{ADDRESS}/transactions")
    assert response.status_code == 200
    assert response.json()["total"] == 1


async def test_tronscan_client_rejects_invalid_json() -> None:
    route = respx.mock
    with route:
        route.get(f"{BASE_URL}/api/transaction").mock(
            return_value=httpx.Response(200, content=b"not-json")
        )
        async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
            try:
                await TronScanClient(Settings(), http_client).get_transactions(ADDRESS, 10, 0)
            except TronScanError:
                return
    raise AssertionError("Expected malformed JSON to be rejected")
