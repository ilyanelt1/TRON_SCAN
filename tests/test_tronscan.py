import httpx
import pytest
import respx
from app.config import Settings
from app.tronscan import TronScanClient, TronScanError
from pydantic import SecretStr

BASE_URL = "https://apilist.tronscanapi.com"
ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
TX_HASH = "a" * 64


@pytest.mark.asyncio
@respx.mock
async def test_empty_api_key_is_not_sent_as_header() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    settings = Settings(api_key=SecretStr(""))
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        await TronScanClient(settings, http_client).get_transactions(ADDRESS, 10, 0)

    assert "TRON-PRO-API-KEY" not in route.calls[0].request.headers


@pytest.mark.asyncio
@respx.mock
async def test_get_transactions_requests_confirmed_records() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        await TronScanClient(Settings(), http_client).get_transactions(ADDRESS, 20, 0)
    assert route.calls[0].request.url.params["confirm"] == "0"


@pytest.mark.asyncio
@respx.mock
async def test_get_transfers_uses_current_asset_transfer_endpoint_and_api_key() -> None:
    route = respx.get(f"{BASE_URL}/api/asset/transfer").mock(
        return_value=httpx.Response(200, json={"Data": [], "rangeTotal": 0, "total": 0})
    )
    settings = Settings(api_key=SecretStr("server-secret"))
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        payload = await TronScanClient(settings, http_client).get_transfers(
            ADDRESS, 50, 0, 1_800_000_000_000, 1_800_086_400_000
        )

    assert payload["data"] == []
    assert route.called
    request = route.calls[0].request
    assert request.headers["TRON-PRO-API-KEY"] == "server-secret"
    assert request.url.params["address"] == ADDRESS
    assert request.url.params["start_timestamp"] == "1800000000000"
    assert request.url.params["end_timestamp"] == "1800086400000"
    assert request.url.params["limit"] == "50"
    assert request.url.params["start"] == "0"
    assert request.url.params["confirm"] == "0"
    assert request.url.path == "/api/asset/transfer"


@pytest.mark.asyncio
@respx.mock
async def test_get_token_transfers_uses_related_address_filter() -> None:
    route = respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(200, json={"token_transfers": [], "rangeTotal": 0})
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        payload = await TronScanClient(Settings(), http_client).get_token_transfers(
            ADDRESS, 25, 50, 1_800_000_000_000, 1_800_086_400_000
        )

    assert payload["token_transfers"] == []
    assert route.calls[0].request.url.params["relatedAddress"] == ADDRESS
    assert route.calls[0].request.url.params["start"] == "50"
    assert route.calls[0].request.url.params["confirm"] == "0"


@pytest.mark.asyncio
@respx.mock
async def test_get_internal_transactions_accepts_data_response() -> None:
    route = respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(200, json={"data": [{"hash": TX_HASH}]})
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        payload = await TronScanClient(Settings(), http_client).get_internal_transactions(
            ADDRESS, 20, 0, 1_800_000_000_000, 1_800_086_400_000
        )

    assert payload["data"] == [{"hash": TX_HASH}]
    params = route.calls[0].request.url.params
    assert params["confirm"] == "0"
    assert params["ret"] == "SUCCESS"


@pytest.mark.asyncio
@respx.mock
async def test_get_transaction_info_checks_returned_hash() -> None:
    respx.get(f"{BASE_URL}/api/transaction-info").mock(
        return_value=httpx.Response(200, json={"hash": TX_HASH, "confirmed": True})
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        payload = await TronScanClient(Settings(), http_client).get_transaction_info(TX_HASH)

    assert payload["confirmed"] is True


@pytest.mark.asyncio
@respx.mock
async def test_get_transaction_info_rejects_mismatched_hash() -> None:
    respx.get(f"{BASE_URL}/api/transaction-info").mock(
        return_value=httpx.Response(200, json={"hash": "b" * 64})
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronScanError, match="different transaction"):
            await TronScanClient(Settings(), http_client).get_transaction_info(TX_HASH)


@pytest.mark.asyncio
@respx.mock
async def test_transfer_endpoint_rejects_non_list_payload() -> None:
    respx.get(f"{BASE_URL}/api/asset/transfer").mock(
        return_value=httpx.Response(200, json={"Data": {"unexpected": True}})
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronScanError, match="unexpected asset transfer page"):
            await TronScanClient(Settings(), http_client).get_transfers(
                ADDRESS, 10, 0, 1_800_000_000_000, 1_800_086_400_000
            )


@pytest.mark.asyncio
@respx.mock
async def test_non_object_api_response_is_rejected() -> None:
    respx.get(f"{BASE_URL}/api/transaction-info").mock(
        return_value=httpx.Response(200, json=["not", "an", "object"])
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronScanError, match="unexpected response format"):
            await TronScanClient(Settings(), http_client).get_transaction_info(TX_HASH)


@pytest.mark.asyncio
@respx.mock
async def test_get_json_retries_rate_limit_and_honors_retry_after() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction")
    route.side_effect = [
        httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "rate limited"}),
        httpx.Response(200, json={"data": []}),
    ]
    settings = Settings(request_max_retries=1, retry_backoff_seconds=0)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        payload = await TronScanClient(settings, http_client).get_transactions(ADDRESS, 10, 0)

    assert payload["data"] == []
    assert route.call_count == 2


@pytest.mark.asyncio
@respx.mock
async def test_get_json_retries_temporary_server_error() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction")
    route.side_effect = [
        httpx.Response(503),
        httpx.Response(200, json={"data": []}),
    ]
    settings = Settings(request_max_retries=1, retry_backoff_seconds=0)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        payload = await TronScanClient(settings, http_client).get_transactions(ADDRESS, 10, 0)

    assert payload["data"] == []
    assert route.call_count == 2


@pytest.mark.asyncio
@respx.mock
async def test_get_json_does_not_retry_permanent_client_error() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction").mock(return_value=httpx.Response(400))
    settings = Settings(request_max_retries=3, retry_backoff_seconds=0)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronScanError, match="request failed"):
            await TronScanClient(settings, http_client).get_transactions(ADDRESS, 10, 0)

    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_get_json_retries_transport_error() -> None:
    route = respx.get(f"{BASE_URL}/api/transaction")
    route.side_effect = [
        httpx.ReadTimeout("upstream timed out"),
        httpx.Response(200, json={"data": []}),
    ]
    settings = Settings(request_max_retries=1, retry_backoff_seconds=0)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        payload = await TronScanClient(settings, http_client).get_transactions(ADDRESS, 10, 0)

    assert payload["data"] == []
    assert route.call_count == 2


@pytest.mark.asyncio
@respx.mock
async def test_get_trc1155_transfers_uses_related_address_and_confirmed_filter() -> None:
    route = respx.get(f"{BASE_URL}/api/token_trc1155/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"token_transfers": [], "total": 0, "rangeTotal": 0},
        )
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        payload = await TronScanClient(Settings(), http_client).get_trc1155_transfers(
            ADDRESS, 25, 50, 1_800_000_000_000, 1_800_086_400_000
        )

    assert payload["token_transfers"] == []
    params = route.calls[0].request.url.params
    assert params["relatedAddress"] == ADDRESS
    assert params["start"] == "50"
    assert params["limit"] == "25"
    assert params["start_timestamp"] == "1800000000000"
    assert params["end_timestamp"] == "1800086400000"
    assert params["direction"] == "all"
    assert params["confirm"] == "0"


@pytest.mark.asyncio
@respx.mock
async def test_get_trc1155_transfers_rejects_non_list_payload() -> None:
    respx.get(f"{BASE_URL}/api/token_trc1155/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"token_transfers": {"unexpected": True}},
        )
    )
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with pytest.raises(TronScanError, match="unexpected TRC1155 transfer page"):
            await TronScanClient(Settings(), http_client).get_trc1155_transfers(
                ADDRESS, 10, 0, 1_800_000_000_000, 1_800_086_400_000
            )
