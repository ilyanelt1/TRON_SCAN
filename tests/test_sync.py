from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from app.config import Settings
from app.database import SessionLocal
from app.sync import sync_wallet
from app.tronscan import TronScanClient

ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
BASE_URL = "https://apilist.tronscanapi.com"


@pytest.mark.asyncio
@respx.mock
async def test_sync_wallet_fetches_multiple_pages() -> None:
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
    start = datetime(2026, 10, 9, tzinfo=timezone.utc)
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
    assert fetched == 3
    assert inserted == 3
    assert route.call_count == 2


@pytest.mark.asyncio
@respx.mock
async def test_sync_wallet_stops_at_configured_page_cap() -> None:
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
    start = datetime(2026, 10, 9, tzinfo=timezone.utc)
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


@pytest.mark.asyncio
async def test_sync_wallet_rejects_naive_datetime() -> None:
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        with pytest.raises(ValueError, match="timezone-aware"):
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
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        with pytest.raises(ValueError, match="from_date"):
            await sync_wallet(
                session,
                TronScanClient(Settings()),
                Settings(),
                ADDRESS,
                now,
                now - timedelta(seconds=1),
                10,
            )
