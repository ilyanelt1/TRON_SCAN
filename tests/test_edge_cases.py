from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"


def test_rejects_address_with_invalid_base58check_checksum() -> None:
    response = client.get(
        "/api/v1/wallets/T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwXb/transactions"
    )
    assert response.status_code == 422


def test_sync_rejects_timezone_naive_datetimes() -> None:
    response = client.post(
        f"/api/v1/wallets/{ADDRESS}/sync",
        json={"from_date": "2026-12-01T00:00:00", "to_date": "2026-12-02T00:00:00Z"},
    )
    assert response.status_code == 422


def test_sync_rejects_invalid_page_size() -> None:
    response = client.post(
        f"/api/v1/wallets/{ADDRESS}/sync",
        json={"page_size": 0},
    )
    assert response.status_code == 422


def test_transactions_returns_empty_list_for_untracked_wallet() -> None:
    response = client.get(f"/api/v1/wallets/{ADDRESS}/transactions")
    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert response.json()["transactions"] == []
