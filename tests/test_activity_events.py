from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Wallet
from app.repository import save_wallet_activity_events

client = TestClient(app)
ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
SPENDER = "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8"
CONTRACT = "TExampleTokenContract111111"
BASE_TIME = datetime(2026, 12, 19, 12, tzinfo=UTC)


def make_event(
    *,
    source: str = "tronscan_approval",
    category: str = "approval",
    activity_type: str = "trc20_approval",
    event_key: str = "approval:0",
    tx_hash: str = "a" * 64,
    timestamp: datetime = BASE_TIME,
    status: str = "success",
    is_confirmed: bool | None = True,
    is_reverted: bool | None = False,
) -> dict[str, object]:
    return {
        "source": source,
        "activity_category": category,
        "activity_type": activity_type,
        "event_key": event_key,
        "tx_hash": tx_hash,
        "block_timestamp": timestamp,
        "event_index": 0,
        "provider_event_id": event_key,
        "contract_address": CONTRACT,
        "actor_address": ADDRESS,
        "counterparty_address": SPENDER,
        "status": status,
        "is_confirmed": is_confirmed,
        "is_reverted": is_reverted,
        "value_raw": "1000000",
        "value_unit": "USDT allowance",
        "normalized_data": {"spender": SPENDER, "allowance_raw": "1000000"},
        "raw_data": {"event": "Approval", "owner": ADDRESS, "spender": SPENDER},
    }


def test_save_activity_events_is_idempotent_per_source_and_event_key() -> None:
    with SessionLocal() as session:
        inserted = save_wallet_activity_events(
            session,
            ADDRESS,
            [
                make_event(),
                make_event(
                    source="transaction_contract",
                    category="staking",
                    activity_type="delegate_resource",
                    event_key="delegate:0",
                    tx_hash="b" * 64,
                ),
                make_event(
                    source="alternate_provider",
                    event_key="approval:0",
                    tx_hash="c" * 64,
                ),
            ],
        )
        repeated = save_wallet_activity_events(
            session,
            ADDRESS,
            [
                make_event(),
                make_event(category="staking", activity_type="delegate_resource"),
                make_event(source="alternate_provider"),
            ],
        )

    assert inserted == 3
    assert repeated == 0


def test_save_activity_events_rejects_missing_timezone() -> None:
    event = make_event(timestamp=datetime(2026, 12, 19, 12))
    with SessionLocal() as session:
        try:
            save_wallet_activity_events(session, ADDRESS, [event])
        except ValueError as exc:
            assert "timezone-aware" in str(exc)
        else:
            raise AssertionError("naive activity event timestamp must be rejected")


def test_activity_events_api_filters_by_category_source_status_and_date() -> None:
    with SessionLocal() as session:
        session.add(Wallet(address=ADDRESS))
        session.commit()
        save_wallet_activity_events(
            session,
            ADDRESS,
            [
                make_event(event_key="approval:success", tx_hash="a" * 64),
                make_event(
                    event_key="approval:reverted",
                    tx_hash="b" * 64,
                    status="reverted",
                    is_confirmed=True,
                    is_reverted=True,
                    timestamp=BASE_TIME + timedelta(minutes=1),
                ),
                make_event(
                    source="transaction_contract",
                    category="staking",
                    activity_type="delegate_resource",
                    event_key="staking:delegate",
                    tx_hash="c" * 64,
                    timestamp=BASE_TIME + timedelta(minutes=2),
                    status="success",
                ),
                make_event(
                    event_key="approval:outside",
                    tx_hash="d" * 64,
                    timestamp=BASE_TIME + timedelta(days=1),
                ),
            ],
        )

    response = client.get(
        f"/api/v1/wallets/{ADDRESS}/activity-events",
        params={
            "category": "approval",
            "source": "tronscan_approval",
            "status": "success",
            "from_date": "2026-12-19T12:00:00Z",
            "to_date": "2026-12-19T12:30:00Z",
            "limit": 10,
            "offset": 0,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert payload["category"] == "approval"
    assert payload["source"] == "tronscan_approval"
    assert payload["status"] == "success"
    event = payload["events"][0]
    assert event["activity_type"] == "trc20_approval"
    assert event["tx_hash"] == "a" * 64
    assert event["counterparty_address"] == SPENDER
    assert event["value_raw"] == "1000000"
    assert event["normalized_data"]["spender"] == SPENDER
    assert "raw_data" not in event


def test_activity_events_api_paginates_and_does_not_change_transfer_analytics() -> None:
    with SessionLocal() as session:
        session.add(Wallet(address=ADDRESS))
        session.commit()
        save_wallet_activity_events(
            session,
            ADDRESS,
            [
                make_event(event_key="event:one", tx_hash="1" * 64),
                make_event(
                    event_key="event:two",
                    tx_hash="2" * 64,
                    timestamp=BASE_TIME + timedelta(minutes=1),
                ),
            ],
        )

    page = client.get(
        f"/api/v1/wallets/{ADDRESS}/activity-events",
        params={"limit": 1, "offset": 1},
    )
    analytics = client.get(
        f"/api/v1/wallets/{ADDRESS}/analytics",
        params={
            "from_date": "2026-12-19T00:00:00Z",
            "to_date": "2026-12-20T00:00:00Z",
        },
    )

    assert page.status_code == 200
    assert page.json()["total"] == 2
    assert len(page.json()["events"]) == 1
    assert page.json()["events"][0]["tx_hash"] == "1" * 64
    assert analytics.status_code == 200
    assert analytics.json()["total_events"] == 0
    assert analytics.json()["ordinary_events"] == 0
    assert analytics.json()["internal_events"] == 0


def test_activity_events_api_rejects_invalid_date_ranges_and_page_sizes() -> None:
    naive = client.get(
        f"/api/v1/wallets/{ADDRESS}/activity-events",
        params={"from_date": "2026-12-19T12:00:00"},
    )
    reversed_range = client.get(
        f"/api/v1/wallets/{ADDRESS}/activity-events",
        params={
            "from_date": "2026-12-20T00:00:00Z",
            "to_date": "2026-12-19T00:00:00Z",
        },
    )
    invalid_page = client.get(
        f"/api/v1/wallets/{ADDRESS}/activity-events",
        params={"limit": 0},
    )

    assert naive.status_code == 422
    assert reversed_range.status_code == 422
    assert invalid_page.status_code == 422
