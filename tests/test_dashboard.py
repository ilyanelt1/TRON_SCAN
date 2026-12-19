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
    assert "buttons.forEach((button) => { button.disabled = true; });" in response.text
    assert r"\n        cell(row, asset.amounts_complete" not in response.text


def test_dashboard_displays_source_filter_and_activity_categories() -> None:
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert 'id="source"' in response.text
    assert 'value="ordinary"' in response.text
    assert 'value="internal"' in response.text
    assert 'value="trc1155"' in response.text
    assert "analytics.ordinary_events" in response.text
    assert "analytics.internal_events" in response.text
    assert "sourceLabel(transfer.source)" in response.text
    assert "cell(row, sourceLabel(asset.source))" in response.text
    assert "Сводка операций" in response.text
    assert 'transferParams.set("source", source)' in response.text


def test_dashboard_displays_top_level_transaction_activity_separately() -> None:
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert 'id="transactions"' in response.text
    assert "contract_type_name" in response.text
    assert "activity_category" in response.text
    assert '"/transactions?" + transactionParams.toString()' in response.text
    assert "Последние операции" in response.text


def test_dashboard_displays_decoded_operation_parameters_separately() -> None:
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "Параметры операции" in response.text
    assert "transaction.operation_summary" in response.text
    assert "transaction.operation_details" in response.text
    assert "Параметры недоступны" in response.text
    assert "empty.colSpan = 7" in response.text


def test_dashboard_displays_contract_events_separately() -> None:
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert 'id="contract-events"' in response.text
    assert 'id="contract-event-type"' in response.text
    assert "/contract-events?" in response.text
    assert "разрешение тратить токены" in response.text
    assert "TRONSCAN_TRONGRID_API_KEY" in response.text


def test_dashboard_has_prominent_but_consistent_csv_export_action() -> None:
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert 'id="export" class="button-export"' in response.text
    assert "min-height: 46px;" in response.text
    assert "min-width: 188px;" in response.text
    assert '"/export.csv"' in response.text
    assert "window.location.assign(url)" in response.text
    assert '["track", "sync", "refresh", "export"]' in response.text
