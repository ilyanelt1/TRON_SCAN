from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.config import Settings
from app.database import SessionLocal
from app.models import Wallet
from app.sync import _optional_count, sync_wallet
from app.tronscan import TronScanClient

ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
BASE_URL = "https://apilist.tronscanapi.com"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("0", 0), (" 7 ", 7), (7, 7), (None, None)],
)
def test_sync_optional_count_accepts_integer_strings(value: object, expected: int | None) -> None:
    assert _optional_count(value, "total") == expected


@pytest.mark.parametrize("value", ["invalid", "1.5", "-1", True, 1.5])
def test_sync_optional_count_rejects_invalid_values(value: object) -> None:
    with pytest.raises(ValueError, match="invalid total"):
        _optional_count(value, "total")


@pytest.mark.asyncio
@respx.mock
async def test_sync_wallet_fetches_multiple_pages_and_advances_checkpoint() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "data": [
                    {"hash": "one", "timestamp": 1791547200000},
                    {"hash": "two", "timestamp": 1791547201000},
                ],
            },
        ),
        httpx.Response(200, json={"data": [{"hash": "three", "timestamp": 1791547202000}]}),
    ]
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet(
                session,
                TronScanClient(Settings(), http_client),
                Settings(),
                ADDRESS,
                start,
                end,
                2,
            )
            wallet = session.get(Wallet, ADDRESS)
            assert wallet is not None
            assert wallet.last_synced_at is not None
            assert wallet.last_synced_at.replace(tzinfo=UTC) == end
    assert fetched == 3
    assert inserted == 3
    assert route.call_count == 2


@pytest.mark.asyncio
@respx.mock
async def test_sync_completes_when_reported_total_reached_at_page_limit() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 2,
                "data": [
                    {"hash": "one", "timestamp": 1791547200000},
                    {"hash": "two", "timestamp": 1791547201000},
                ],
            },
        )
    )
    settings = Settings(max_sync_pages=1)
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet(
                session,
                TronScanClient(settings, http_client),
                settings,
                ADDRESS,
                start,
                end,
                2,
            )
    assert fetched == 2
    assert inserted == 2


@pytest.mark.asyncio
@respx.mock
async def test_incomplete_sync_does_not_advance_checkpoint() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {"hash": "full-one", "timestamp": 1791547200000},
                    {"hash": "full-two", "timestamp": 1791547201000},
                ],
            },
        )
    )
    settings = Settings(max_sync_pages=1)
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(RuntimeError, match="page limit reached"):
                await sync_wallet(
                    session,
                    TronScanClient(settings, http_client),
                    settings,
                    ADDRESS,
                    start,
                    end,
                    2,
                )
            wallet = session.get(Wallet, ADDRESS)
            assert wallet is not None
            assert wallet.last_synced_at is None


@pytest.mark.asyncio
async def test_sync_wallet_rejects_naive_datetime() -> None:
    now = datetime.now(UTC)
    with SessionLocal() as session, pytest.raises(ValueError, match="timezone-aware"):
        await sync_wallet(
            session,
            TronScanClient(Settings()),
            Settings(),
            ADDRESS,
            now.replace(tzinfo=None),
            now,
            10,
        )


@pytest.mark.asyncio
async def test_sync_wallet_rejects_reversed_range() -> None:
    now = datetime.now(UTC)
    with SessionLocal() as session, pytest.raises(ValueError, match="from_date"):
        await sync_wallet(
            session,
            TronScanClient(Settings()),
            Settings(),
            ADDRESS,
            now,
            now - timedelta(seconds=1),
            10,
        )


@pytest.mark.asyncio
async def test_sync_wallet_rejects_page_size_above_configuration() -> None:
    now = datetime.now(UTC)
    settings = Settings(max_page_size=5)
    with SessionLocal() as session, pytest.raises(ValueError, match="page_size"):
        await sync_wallet(
            session,
            TronScanClient(settings),
            settings,
            ADDRESS,
            now,
            now + timedelta(seconds=1),
            6,
        )


@pytest.mark.asyncio
@respx.mock
async def test_range_total_above_provider_window_is_split_into_smaller_ranges() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction")
    route.side_effect = [
        httpx.Response(200, json={"rangeTotal": 10_001, "total": 10_000, "data": []}),
        httpx.Response(
            200,
            json={"rangeTotal": 1, "data": [{"hash": "left", "timestamp": 1791547200000}]},
        ),
        httpx.Response(
            200,
            json={"rangeTotal": 1, "data": [{"hash": "right", "timestamp": 1791547201000}]},
        ),
    ]
    settings = Settings(max_sync_pages=1)
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet(
                session,
                TronScanClient(settings, http_client),
                settings,
                ADDRESS,
                start,
                end,
                2,
            )
            wallet = session.get(Wallet, ADDRESS)
            assert wallet is not None
            assert wallet.last_synced_at is not None

    assert fetched == 2
    assert inserted == 2
    assert route.call_count == 3


@pytest.mark.asyncio
@respx.mock
async def test_capped_total_without_range_total_is_split_into_smaller_ranges() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction")
    route.side_effect = [
        httpx.Response(200, json={"total": 10_000, "data": []}),
        httpx.Response(
            200,
            json={"total": 1, "data": [{"hash": "left", "timestamp": 1791547200000}]},
        ),
        httpx.Response(
            200,
            json={"total": 1, "data": [{"hash": "right", "timestamp": 1791547201000}]},
        ),
    ]
    settings = Settings(max_sync_pages=1)
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet(
                session,
                TronScanClient(settings, http_client),
                settings,
                ADDRESS,
                start,
                end,
                2,
            )

    assert fetched == 2
    assert inserted == 2
    assert route.call_count == 3


@pytest.mark.asyncio
@respx.mock
async def test_malformed_transaction_does_not_advance_checkpoint() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"hash": "missing-timestamp"}]},
        )
    )
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(ValueError, match="valid timestamp"):
                await sync_wallet(
                    session,
                    TronScanClient(Settings(), http_client),
                    Settings(),
                    ADDRESS,
                    start,
                    end,
                    2,
                )
            wallet = session.get(Wallet, ADDRESS)
            assert wallet is not None
            assert wallet.last_synced_at is None


@pytest.mark.asyncio
@respx.mock
async def test_non_object_transaction_does_not_advance_checkpoint() -> None:
    respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(
            200,
            json={"data": [None]},
        )
    )
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(ValueError, match="malformed transaction"):
                await sync_wallet(
                    session,
                    TronScanClient(Settings(), http_client),
                    Settings(),
                    ADDRESS,
                    start,
                    end,
                    2,
                )
            wallet = session.get(Wallet, ADDRESS)
            assert wallet is not None
            assert wallet.last_synced_at is None


@pytest.mark.asyncio
@respx.mock
async def test_sync_filters_unconfirmed_and_failed_transactions() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "total": 4,
                "rangeTotal": 4,
                "data": [
                    {
                        "hash": "confirmed-one",
                        "timestamp": 1791547200000,
                        "confirmed": True,
                        "revert": False,
                        "contractRet": "SUCCESS",
                        "result": "SUCCESS",
                    },
                    {
                        "hash": "unconfirmed",
                        "timestamp": 1791547201000,
                        "confirmed": False,
                        "revert": False,
                        "contractRet": "SUCCESS",
                    },
                ],
            },
        ),
        httpx.Response(
            200,
            json={
                "total": 4,
                "rangeTotal": 4,
                "data": [
                    {
                        "hash": "reverted",
                        "timestamp": 1791547202000,
                        "confirmed": True,
                        "revert": True,
                        "contractRet": "REVERT",
                    },
                    {
                        "hash": "confirmed-two",
                        "timestamp": 1791547203000,
                        "confirmed": True,
                        "revert": False,
                        "contractRet": "SUCCESS",
                        "result": "SUCCESS",
                    },
                ],
            },
        ),
    ]
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet(
                session,
                TronScanClient(Settings(), http_client),
                Settings(),
                ADDRESS,
                start,
                end,
                2,
            )
            wallet = session.get(Wallet, ADDRESS)
            assert wallet is not None
            assert wallet.last_synced_at is not None
            assert wallet.source_sync_status["transactions"]["state"] == "success"
            assert wallet.source_sync_status["transactions"]["fetched"] == 4
            assert wallet.source_sync_status["transactions"]["normalized"] == 2

    assert fetched == 2
    assert inserted == 2
    assert route.call_count == 2


@pytest.mark.asyncio
async def test_sync_wallet_rejects_future_range() -> None:
    now = datetime.now(UTC)
    with SessionLocal() as session, pytest.raises(ValueError, match="future"):
        await sync_wallet(
            session,
            TronScanClient(Settings()),
            Settings(),
            ADDRESS,
            now - timedelta(minutes=1),
            now + timedelta(minutes=1),
            10,
        )


@pytest.mark.asyncio
@respx.mock
async def test_sync_splits_range_when_provider_count_disagrees_with_pages() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "total": 7,
                "rangeTotal": 7,
                "data": [
                    {"hash": "first-page-one", "timestamp": 1791547200000},
                    {"hash": "first-page-two", "timestamp": 1791547201000},
                ],
            },
        ),
        httpx.Response(200, json={"total": 7, "rangeTotal": 7, "data": []}),
        httpx.Response(
            200,
            json={"rangeTotal": 1, "data": [{"hash": "left", "timestamp": 1791547202000}]},
        ),
        httpx.Response(
            200,
            json={"rangeTotal": 1, "data": [{"hash": "right", "timestamp": 1791547203000}]},
        ),
    ]
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet(
                session,
                TronScanClient(Settings(), http_client),
                Settings(),
                ADDRESS,
                start,
                end,
                2,
            )

    assert fetched == 2
    assert inserted == 2
    assert route.call_count == 4
