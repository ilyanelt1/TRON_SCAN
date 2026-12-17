from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_dashboard_shows_raw_amount_completeness_indicator() -> None:
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "Полнота сумм" in response.text
    assert 'asset.amounts_complete ? "Полные" : "Неполные"' in response.text


def test_dashboard_validates_date_range_and_serializes_requests() -> None:
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "const selectedPeriod = () =>" in response.text
    assert "if (from && to && from > to)" in response.text
    assert "if (to && to > new Date())" in response.text
    assert "Выполняется запрос..." in response.text
    assert 'buttons.forEach((button) => { button.disabled = true; });' in response.text
    assert r"\n        cell(row, asset.amounts_complete" not in response.text
