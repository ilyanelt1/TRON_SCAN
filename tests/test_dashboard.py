from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_dashboard_shows_raw_amount_completeness_indicator() -> None:
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "Полнота сумм" in response.text
    assert 'asset.amounts_complete ? "Полные" : "Неполные"' in response.text
