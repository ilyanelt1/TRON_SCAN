from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.config import Settings
from app.contract_event_sync import (
    _normalize_event,
    _optional_decimals,
    _optional_raw_value,
    _required_string,
    _required_timestamp,
    sync_wallet_contract_events,
)
from app.database import SessionLocal
from app.models import Wallet, WalletContractEvent, WalletTransfer
from app.trongrid import TronGridClient, TronGridError

BASE_URL = "https://api.trongrid.io"
ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
SPENDER = "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8"
CONTRACT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TX_HASH = "a" * 64
START = datetime(2026, 10, 9, 12, tzinfo=UTC)
END = START + timedelta(hours=1)
START_MS = 1_791_547_200_000
END_MS = START_MS + 3_600_000


def event_record(
    event_type: str,
    *,
    tx_hash: str = TX_HASH,
    value: str = "1000000",
    timestamp: int = START_MS,
) -> dict[str, object]:
    return {
        "transaction_id": tx_hash,
        "token_info": {
            "address": CONTRACT,
            "symbol": "USDT",
            "name": "Tether USD",
            "decimals": 6,
        },
        "block_timestamp": timestamp,
        "from": ADDRESS,
        "to": SPENDER,
        "type": event_type,
        "value": value,
        "success": True,
    }


@pytest.mark.asyncio
@respx.mock
async def test_contract_event_sync_keeps_approval_separate_and_skips_transfer() -> None:
    route = respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": [
                    event_record("Approval"),
                    event_record("Transfer", tx_hash="b" * 64),
                    event_record("Permit", tx_hash="c" * 64, value="7"),
                ],
                "meta": {"fingerprint": None},
            },
        )
    )
    settings = Settings(trongrid_api_key="test-key", trongrid_page_size=10)

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            client = TronGridClient(settings, http_client)
            first = await sync_wallet_contract_events(
                session, client, settings, ADDRESS, START, END
            )
            second = await sync_wallet_contract_events(
                session, client, settings, ADDRESS, START, END
            )
            events = list(
                session.query(WalletContractEvent).order_by(WalletContractEvent.event_type)
            )
            transfers_count = session.query(WalletTransfer).count()
            wallet = session.get(Wallet, ADDRESS)

    assert first == (2, 2)
    assert second == (2, 0)
    assert len(events) == 2
    approval = next(item for item in events if item.event_type == "Approval")
    unknown = next(item for item in events if item.event_type == "Permit")
    assert approval.value_raw == "1000000"
    assert approval.from_address == ADDRESS
    assert approval.to_address == SPENDER
    assert unknown.value_raw == "7"
    assert transfers_count == 0
    assert route.call_count == 2
    assert wallet is not None
    assert wallet.contract_events_synced_at is not None
    assert wallet.contract_events_synced_at.replace(tzinfo=UTC) == END
    assert wallet.source_sync_status["contract_events"]["state"] == "success"
    assert wallet.source_sync_status["contract_events"]["fetched"] == 3
    assert wallet.source_sync_status["contract_events"]["normalized"] == 2


@pytest.mark.asyncio
@respx.mock
async def test_contract_event_sync_uses_fingerprint_and_preserves_filters() -> None:
    route = respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "success": True,
                "data": [event_record("Approval")],
                "meta": {"fingerprint": "cursor-two"},
            },
        ),
        httpx.Response(
            200,
            json={
                "success": True,
                "data": [event_record("IncreaseAllowance", tx_hash="d" * 64)],
                "meta": {},
            },
        ),
    ]
    settings = Settings(trongrid_api_key="test-key", trongrid_page_size=1)

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            result = await sync_wallet_contract_events(
                session, TronGridClient(settings, http_client), settings, ADDRESS, START, END
            )
            events_count = session.query(WalletContractEvent).count()

    assert result == (2, 2)
    assert events_count == 2
    assert route.call_count == 2
    first_params = dict(route.calls[0].request.url.params)
    second_params = dict(route.calls[1].request.url.params)
    assert "fingerprint" not in first_params
    assert second_params["fingerprint"] == "cursor-two"
    for key in ("only_confirmed", "limit", "order_by", "min_timestamp", "max_timestamp"):
        assert first_params[key] == second_params[key]


@pytest.mark.asyncio
@respx.mock
async def test_repeated_fingerprint_does_not_advance_event_checkpoint() -> None:
    route = respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "success": True,
                "data": [event_record("Approval")],
                "meta": {"fingerprint": "repeated-cursor"},
            },
        ),
        httpx.Response(
            200,
            json={
                "success": True,
                "data": [],
                "meta": {"fingerprint": "repeated-cursor"},
            },
        ),
    ]
    settings = Settings(trongrid_api_key="test-key", trongrid_page_size=1, max_sync_pages=5)

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(TronGridError, match="repeated a pagination fingerprint"):
                await sync_wallet_contract_events(
                    session, TronGridClient(settings, http_client), settings, ADDRESS, START, END
                )
            wallet = session.get(Wallet, ADDRESS)
            event_count = session.query(WalletContractEvent).count()

    assert route.call_count == 2
    assert event_count == 1
    assert wallet is not None
    assert wallet.contract_events_synced_at is None


@pytest.mark.asyncio
@respx.mock
async def test_malformed_contract_event_does_not_advance_checkpoint() -> None:
    respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": [{"type": "Approval", "transaction_id": TX_HASH}],
                "meta": {},
            },
        )
    )
    settings = Settings(trongrid_api_key="test-key")

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(ValueError, match="block_timestamp"):
                await sync_wallet_contract_events(
                    session, TronGridClient(settings, http_client), settings, ADDRESS, START, END
                )
            wallet = session.get(Wallet, ADDRESS)

    assert wallet is not None
    assert wallet.contract_events_synced_at is None


@pytest.mark.asyncio
async def test_contract_event_sync_requires_timezone_and_api_key() -> None:
    settings = Settings()
    now = datetime.now(UTC)
    with SessionLocal() as session:
        with pytest.raises(TronGridError, match="API key is not configured"):
            await sync_wallet_contract_events(
                session, TronGridClient(settings), settings, ADDRESS, START, END
            )
        with pytest.raises(ValueError, match="timezone-aware"):
            await sync_wallet_contract_events(
                session,
                TronGridClient(Settings(trongrid_api_key="test-key")),
                Settings(trongrid_api_key="test-key"),
                ADDRESS,
                now.replace(tzinfo=None),
                now,
            )


@pytest.mark.asyncio
@respx.mock
async def test_contract_event_sync_deduplicates_repeated_provider_event_id() -> None:
    approval = event_record("Approval")
    approval["event_index"] = 9
    respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": [approval, dict(approval)],
                "meta": {},
            },
        )
    )
    settings = Settings(trongrid_api_key="test-key")

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            result = await sync_wallet_contract_events(
                session, TronGridClient(settings, http_client), settings, ADDRESS, START, END
            )
            event_count = session.query(WalletContractEvent).count()

    assert result == (2, 1)
    assert event_count == 1


def test_contract_event_normalization_helpers_validate_provider_values() -> None:
    assert _required_string({"value": "  TX  "}, "value", 0) == "TX"
    with pytest.raises(ValueError, match="valid value"):
        _required_string({"value": " "}, "value", 0)

    assert _required_timestamp({"block_timestamp": START_MS}, 0) == START
    with pytest.raises(ValueError, match="block_timestamp"):
        _required_timestamp({"block_timestamp": True}, 0)
    with pytest.raises(ValueError, match="invalid block_timestamp"):
        _required_timestamp({"block_timestamp": 10**30}, 0)

    assert _optional_decimals({"decimals": 6}) == 6
    assert _optional_decimals({"decimals": "18"}) == 18
    assert _optional_decimals({"decimals": True}) is None
    assert _optional_decimals({"decimals": "unknown"}) is None

    assert _optional_raw_value({}, "Permit", 0) is None
    assert _optional_raw_value({"value": "0"}, "Approval", 0) == "0"
    with pytest.raises(ValueError, match="valid value"):
        _optional_raw_value({}, "Approval", 0)
    with pytest.raises(ValueError, match="valid value"):
        _optional_raw_value({"value": True}, "Permit", 0)
    with pytest.raises(ValueError, match="valid value"):
        _optional_raw_value({"value": "-1"}, "Approval", 0)


def test_contract_event_normalization_skips_transfers_and_unsuccessful_records() -> None:
    counts: dict[str, int] = {}
    assert _normalize_event({"type": "Transfer"}, 0, counts) is None
    failed = event_record("Approval")
    failed["success"] = False
    assert _normalize_event(failed, 1, counts) is None


def test_contract_event_normalization_rejects_malformed_approval_payloads() -> None:
    counts: dict[str, int] = {}
    with pytest.raises(ValueError, match="block_timestamp"):
        _normalize_event({"type": "Approval", "transaction_id": TX_HASH}, 0, counts)

    malformed_token = event_record("Approval")
    malformed_token["token_info"] = []
    with pytest.raises(ValueError, match="token_info"):
        _normalize_event(malformed_token, 1, counts)

    malformed_symbol = event_record("Approval")
    malformed_symbol["token_info"] = {"address": CONTRACT, "symbol": 1}
    with pytest.raises(ValueError, match="token symbol"):
        _normalize_event(malformed_symbol, 2, counts)

    malformed_name = event_record("Approval")
    malformed_name["token_info"] = {"address": CONTRACT, "name": 1}
    with pytest.raises(ValueError, match="token name"):
        _normalize_event(malformed_name, 3, counts)


@pytest.mark.asyncio
@respx.mock
async def test_contract_event_sync_page_limit_does_not_advance_checkpoint() -> None:
    respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": [event_record("Approval")],
                "meta": {"fingerprint": "page-two"},
            },
        )
    )
    settings = Settings(
        trongrid_api_key="test-key",
        trongrid_page_size=1,
        max_sync_pages=1,
    )

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(RuntimeError, match="page limit reached"):
                await sync_wallet_contract_events(
                    session,
                    TronGridClient(settings, http_client),
                    settings,
                    ADDRESS,
                    START,
                    END,
                )
            wallet = session.get(Wallet, ADDRESS)
            event_count = session.query(WalletContractEvent).count()

    assert event_count == 1
    assert wallet is not None
    assert wallet.contract_events_synced_at is None
