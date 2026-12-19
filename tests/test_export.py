import csv
from datetime import UTC, datetime
from io import StringIO

from app.database import SessionLocal
from app.main import app
from app.models import Wallet
from app.repository import save_contract_events, save_transactions, save_transfers
from fastapi.testclient import TestClient

client = TestClient(app)
VALID_ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
COUNTERPARTY = "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8"
TRANSFER_TIME = datetime(2026, 10, 9, 12, 0, tzinfo=UTC)


def test_wallet_csv_export_includes_all_record_types_and_selected_period() -> None:
    with SessionLocal() as session:
        session.add(Wallet(address=VALID_ADDRESS))
        session.commit()
        save_transactions(
            session,
            VALID_ADDRESS,
            [
                {
                    "hash": "a" * 64,
                    "timestamp": 1791547200000,
                    "ownerAddress": VALID_ADDRESS,
                    "toAddress": COUNTERPARTY,
                    "contractType": 57,
                    "contractData": {
                        "owner_address": VALID_ADDRESS,
                        "receiver_address": COUNTERPARTY,
                        "balance": 2500000,
                        "resource": 1,
                    },
                    "contractRet": "SUCCESS",
                    "confirmed": True,
                    "revert": False,
                }
            ],
        )
        save_transfers(
            session,
            VALID_ADDRESS,
            [
                {
                    "source": "trc20_trc721",
                    "asset_type": "trc20",
                    "event_key": "inside-transfer",
                    "tx_hash": "b" * 64,
                    "block_timestamp": TRANSFER_TIME,
                    "from_address": VALID_ADDRESS,
                    "to_address": COUNTERPARTY,
                    "contract_address": "TTokenContract111111111111111111",
                    "token_id": "TTokenContract111111111111111111",
                    "token_symbol": "=SUM(1,1)",
                    "token_name": "Example Token",
                    "decimals": 6,
                    "amount_raw": "5000000",
                    "raw_data": {"value": "5000000"},
                },
                {
                    "source": "trx_trc10",
                    "asset_type": "trx",
                    "event_key": "outside-transfer",
                    "tx_hash": "c" * 64,
                    "block_timestamp": datetime(2026, 10, 10, 12, 0, tzinfo=UTC),
                    "from_address": COUNTERPARTY,
                    "to_address": VALID_ADDRESS,
                    "contract_address": None,
                    "token_id": "_",
                    "token_symbol": "TRX",
                    "token_name": "TRON",
                    "decimals": 6,
                    "amount_raw": "1000000",
                    "raw_data": {"amount": 1000000},
                },
            ],
        )
        save_contract_events(
            session,
            VALID_ADDRESS,
            [
                {
                    "source": "trongrid_trc20",
                    "event_key": "approval-event",
                    "event_type": "Approval",
                    "tx_hash": "d" * 64,
                    "block_timestamp": TRANSFER_TIME,
                    "from_address": COUNTERPARTY,
                    "to_address": VALID_ADDRESS,
                    "contract_address": "TTokenContract111111111111111111",
                    "token_symbol": "USDT",
                    "token_name": "Tether USD",
                    "decimals": 6,
                    "value_raw": "9000000",
                    "raw_data": {"type": "Approval", "value": "9000000"},
                }
            ],
        )

    response = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/export.csv",
        params={
            "from_date": "2026-10-09T12:00:00Z",
            "to_date": "2026-10-09T12:00:00Z",
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment;" in response.headers["content-disposition"]

    rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
    headers = rows[0]
    data_rows = [row for row in rows[1:] if row[0] != "sync_status"]
    records = {row[0]: row for row in data_rows}
    assert len(data_rows) == 3
    assert set(records) == {"on_chain_transaction", "transfer", "contract_event"}
    assert records["transfer"][headers.index("token_symbol")] == "'=SUM(1,1)"
    assert records["transfer"][headers.index("direction")] == "out"
    assert records["transfer"][headers.index("validation_status")] == "accepted_by_importer"
    assert records["transfer"][headers.index("status_source")] == (
        "confirm=0 query and importer validation"
    )
    assert records["contract_event"][headers.index("event_type")] == "Approval"
    assert records["on_chain_transaction"][headers.index("tx_hash")] == "a" * 64
    assert records["on_chain_transaction"][headers.index("direction")] == "operation"
    assert records["on_chain_transaction"][headers.index("operation_amount_raw")] == "2500000"
    assert records["on_chain_transaction"][headers.index("operation_amount_unit")] == "SUN"
    assert records["on_chain_transaction"][headers.index("operation_resource")] == "ENERGY"
    operation_receiver = records["on_chain_transaction"][
        headers.index("operation_receiver_address")
    ]
    assert operation_receiver == COUNTERPARTY
    status_rows = {row[headers.index("source")]: row for row in rows[1:] if row[0] == "sync_status"}
    assert status_rows["internal"][headers.index("source_status")] == "not_recorded"
    assert all(row[headers.index("tx_hash")] != "c" * 64 for row in data_rows)


def test_wallet_csv_export_rejects_invalid_date_ranges() -> None:
    response = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/export.csv",
        params={
            "from_date": "2026-10-10T12:00:00Z",
            "to_date": "2026-10-09T12:00:00Z",
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "from_date must not be later than to_date"


def test_wallet_csv_export_rejects_naive_datetime_filters() -> None:
    response = client.get(
        f"/api/v1/wallets/{VALID_ADDRESS}/export.csv",
        params={"from_date": "2026-10-09T12:00:00"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "from_date must include a timezone"


def test_wallet_sync_status_distinguishes_empty_source_from_unsynced() -> None:
    with SessionLocal() as session:
        wallet = session.get(Wallet, VALID_ADDRESS)
        if wallet is None:
            wallet = Wallet(address=VALID_ADDRESS)
            session.add(wallet)
        wallet.source_sync_status = {
            "internal": {
                "state": "success",
                "fetched": 0,
                "normalized": 0,
                "inserted": 0,
                "last_success_at": "2026-12-19T20:00:00+00:00",
            }
        }
        session.commit()

    response = client.get(f"/api/v1/wallets/{VALID_ADDRESS}/sync-status")

    assert response.status_code == 200
    assert response.json()["sources"]["internal"]["state"] == "success"
    assert response.json()["sources"]["internal"]["fetched"] == 0
    assert response.json()["sources"]["internal"]["inserted"] == 0
    assert response.json()["checkpoints"]["transfers"] is None
