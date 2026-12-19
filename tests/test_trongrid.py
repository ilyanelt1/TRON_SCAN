from datetime import UTC, datetime

import httpx
import pytest
import respx

from app.config import Settings
from app.trongrid import TronGridClient, TronGridError

BASE_URL = "https://api.trongrid.io"
ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"


@pytest.mark.asyncio
@respx.mock
async def test_trongrid_client_sends_confirmed_filter_api_key_and_cursor() -> None:
    route = respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20").mock(
        return_value=httpx.Response(
            200,
            json={"success": True, "data": [], "meta": {"fingerprint": "next-cursor"}},
        )
    )
    settings = Settings(trongrid_api_key="trongrid-test-key")
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        page = await TronGridClient(settings, http_client).get_trc20_account_events(
            ADDRESS,
            100,
            1_791_547_200_000,
            1_791_633_600_000,
            "previous-cursor",
        )

    request = route.calls[0].request
    assert request.headers["TRON-PRO-API-KEY"] == "trongrid-test-key"
    assert request.url.params["only_confirmed"] == "true"
    assert request.url.params["limit"] == "100"
    assert request.url.params["min_timestamp"] == "1791547200000"
    assert request.url.params["max_timestamp"] == "1791633600000"
    assert request.url.params["fingerprint"] == "previous-cursor"
    assert page["meta"]["fingerprint"] == "next-cursor"


@pytest.mark.asyncio
async def test_trongrid_client_requires_separate_api_key() -> None:
    with pytest.raises(TronGridError, match="API key is not configured"):
        await TronGridClient(Settings()).get_trc20_account_events(
            ADDRESS,
            10,
            1_791_547_200_000,
            1_791_633_600_000,
        )


@pytest.mark.asyncio
@respx.mock
async def test_trongrid_client_rejects_malformed_envelope() -> None:
    respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20").mock(
        return_value=httpx.Response(200, json={"success": True, "data": []})
    )
    settings = Settings(trongrid_api_key="trongrid-test-key")
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronGridError, match="unexpected contract event page"):
            await TronGridClient(settings, http_client).get_trc20_account_events(
                ADDRESS,
                10,
                1_791_547_200_000,
                1_791_633_600_000,
            )


@pytest.mark.asyncio
@respx.mock
async def test_trongrid_client_rejects_provider_unsuccessful_response() -> None:
    respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20").mock(
        return_value=httpx.Response(
            200,
            json={"success": False, "data": [], "meta": {}},
        )
    )
    settings = Settings(trongrid_api_key="trongrid-test-key")
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronGridError, match="unsuccessful response"):
            await TronGridClient(settings, http_client).get_trc20_account_events(
                ADDRESS,
                10,
                1_791_547_200_000,
                1_791_633_600_000,
            )



@pytest.mark.asyncio
@respx.mock
async def test_trongrid_client_retries_rate_limit_using_retry_after() -> None:
    route = respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20")
    route.side_effect = [
        httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(200, json={"success": True, "data": [], "meta": {}}),
    ]
    settings = Settings(
        trongrid_api_key="trongrid-test-key",
        request_max_retries=1,
        retry_backoff_seconds=0,
    )

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        page = await TronGridClient(settings, http_client).get_trc20_account_events(
            ADDRESS,
            10,
            1_791_547_200_000,
            1_791_633_600_000,
        )

    assert route.call_count == 2
    assert page["data"] == []


@pytest.mark.asyncio
@respx.mock
async def test_trongrid_client_rejects_empty_pagination_fingerprint() -> None:
    respx.get(f"{BASE_URL}/v1/accounts/{ADDRESS}/transactions/trc20").mock(
        return_value=httpx.Response(
            200,
            json={"success": True, "data": [], "meta": {"fingerprint": "  "}},
        )
    )
    settings = Settings(trongrid_api_key="trongrid-test-key")

    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronGridError, match="invalid pagination metadata"):
            await TronGridClient(settings, http_client).get_trc20_account_events(
                ADDRESS,
                10,
                1_791_547_200_000,
                1_791_633_600_000,
            )
