from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.config import Settings
from app.database import SessionLocal
from app.models import Wallet, WalletTransfer
from app.transfer_sync import (
    ASSET_TRX,
    NATIVE_ASSET_ID,
    NATIVE_ASSET_NAME,
    _expand_internal_record,
    _normalize_transfer,
    _optional_count,
    sync_wallet_transfers,
)
from app.tronscan import TronScanClient

ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
BASE_URL = "https://apilist.tronscanapi.com"
TX_HASH = "a" * 64


def _mock_empty_trc1155_page() -> None:
    respx.get(f"{BASE_URL}/api/token_trc1155/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"total": 0, "rangeTotal": 0, "token_transfers": []},
        )
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [("0", 0), (" 42 ", 42), (42, 42), (None, None)],
)
def test_optional_count_accepts_integer_strings(value: object, expected: int | None) -> None:
    assert _optional_count(value, "rangeTotal") == expected


@pytest.mark.parametrize("value", ["", "unknown", "1.5", "-1", True, 1.5])
def test_optional_count_rejects_invalid_values(value: object) -> None:
    with pytest.raises(ValueError, match="invalid rangeTotal"):
        _optional_count(value, "rangeTotal")


@pytest.mark.asyncio
@respx.mock
async def test_transfer_sync_rejects_short_page_when_provider_count_disagrees() -> None:
    respx.get(f"{BASE_URL}/api/transfer").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 2,
                "rangeTotal": 2,
                "data": [_trx_transfer_record(TX_HASH, 10, 1_791_547_200_000)],
            },
        )
    )
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(RuntimeError, match="pagination ended early"):
                await sync_wallet_transfers(
                    session,
                    TronScanClient(Settings(), http_client),
                    Settings(),
                    ADDRESS,
                    start,
                    end,
                    10,
                )
            wallet = session.get(Wallet, ADDRESS)

    assert wallet is not None
    assert wallet.transfers_synced_at is None


@pytest.mark.asyncio
@respx.mock
async def test_sync_wallet_transfers_ingests_all_supported_sources() -> None:
    respx.get(f"{BASE_URL}/api/transfer").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 1,
                "rangeTotal": 1,
                "data": [
                    {
                        "id": "",
                        "transactionHash": TX_HASH,
                        "timestamp": 1791547200000,
                        "transferFromAddress": ADDRESS,
                        "transferToAddress": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "amount": 1_500_000,
                        "tokenName": "_",
                        "contractRet": "SUCCESS",
                        "revert": False,
                        "tokenInfo": {
                            "tokenId": "_",
                            "tokenAbbr": "TRX",
                            "tokenName": "TRON",
                            "tokenDecimal": 6,
                            "tokenType": "trc10",
                        },
                    }
                ],
            },
        )
    )
    respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 4,
                "rangeTotal": 4,
                "token_transfers": [
                    {
                        "transaction_id": "b" * 64,
                        "block_ts": 1791547201000,
                        "from_address": ADDRESS,
                        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "contract_address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                        "quant": "2500000",
                        "contract_type": "trc20",
                        "event_type": "Transfer",
                        "finalResult": "SUCCESS",
                        "contractRet": "SUCCESS",
                        "revert": False,
                        "tokenInfo": {
                            "tokenId": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                            "tokenAbbr": "USDT",
                            "tokenName": "Tether USD",
                            "tokenDecimal": 6,
                            "tokenType": "trc20",
                        },
                    },
                    {
                        "id": "approval-event",
                        "transaction_id": "f" * 64,
                        "block_ts": 1791547201100,
                        "from_address": ADDRESS,
                        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "contract_address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                        "quant": "999999",
                        "contract_type": "trc20",
                        "event_type": "Approval",
                        "finalResult": "SUCCESS",
                        "contractRet": "SUCCESS",
                        "revert": False,
                        "tokenInfo": {
                            "tokenId": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                            "tokenAbbr": "USDT",
                            "tokenName": "Tether USD",
                            "tokenDecimal": 6,
                            "tokenType": "trc20",
                        },
                    },
                    {
                        "id": "failed-transfer",
                        "transaction_id": "e" * 64,
                        "block_ts": 1791547201200,
                        "from_address": ADDRESS,
                        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "contract_address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                        "quant": "1000",
                        "contract_type": "trc20",
                        "event_type": "Transfer",
                        "finalResult": "FAIL",
                        "contractRet": "REVERT",
                        "revert": True,
                        "tokenInfo": {
                            "tokenId": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                            "tokenAbbr": "USDT",
                            "tokenName": "Tether USD",
                            "tokenDecimal": 6,
                            "tokenType": "trc20",
                        },
                    },
                    {
                        "id": "nft-transfer",
                        "transaction_id": "d" * 64,
                        "block_ts": 1791547201300,
                        "from_address": ADDRESS,
                        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "contract_address": "TXLAQ63Xg1NAzckPwKHvzw7CSEmLMEqcdj",
                        "quant": "1",
                        "contract_type": "trc721",
                        "token_id": "965650",
                        "event_type": "Transfer",
                        "finalResult": "SUCCESS",
                        "contractRet": "SUCCESS",
                        "revert": False,
                        "tokenInfo": {
                            "tokenId": "TXLAQ63Xg1NAzckPwKHvzw7CSEmLMEqcdj",
                            "tokenAbbr": "NFT",
                            "tokenName": "Sample NFT",
                            "tokenDecimal": 0,
                            "tokenType": "trc721",
                        },
                    },
                ],
            },
        )
    )
    respx.get(f"{BASE_URL}/api/token_trc1155/transfers").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 3,
                "rangeTotal": 3,
                "token_transfers": [
                    {
                        "transaction_id": "9" * 64,
                        "block_ts": 1791547203000,
                        "from_address": "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb",
                        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "contract_address": "TExample1155Contract111111",
                        "quant": "3",
                        "approval_amount": "0",
                        "event_type": "Transfer",
                        "contract_type": "trc1155",
                        "token_id": "42",
                        "confirmed": True,
                        "contractRet": "SUCCESS",
                        "finalResult": "SUCCESS",
                        "revert": False,
                        "tokenInfo": {
                            "tokenId": "TExample1155Contract111111",
                            "tokenAbbr": "ART",
                            "tokenName": "Example Multi Token",
                            "tokenDecimal": 0,
                            "tokenType": "trc721",
                        },
                    },
                    {
                        "transaction_id": "8" * 64,
                        "block_ts": 1791547203100,
                        "from_address": "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb",
                        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "contract_address": "TExample1155Contract111111",
                        "quant": "0",
                        "approval_amount": "1000",
                        "event_type": "Approval",
                        "contract_type": "trc1155",
                        "token_id": "42",
                        "confirmed": True,
                        "contractRet": "SUCCESS",
                        "finalResult": "SUCCESS",
                        "revert": False,
                        "tokenInfo": {
                            "tokenId": "TExample1155Contract111111",
                            "tokenAbbr": "ART",
                            "tokenName": "Example Multi Token",
                            "tokenDecimal": 0,
                            "tokenType": "trc721",
                        },
                    },
                    {
                        "transaction_id": "7" * 64,
                        "block_ts": 1791547203200,
                        "from_address": "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb",
                        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "contract_address": "TExample1155Contract111111",
                        "quant": "5",
                        "approval_amount": "0",
                        "event_type": "Transfer",
                        "contract_type": "trc1155",
                        "token_id": "42",
                        "confirmed": False,
                        "contractRet": "SUCCESS",
                        "finalResult": "SUCCESS",
                        "revert": False,
                        "tokenInfo": {
                            "tokenId": "TExample1155Contract111111",
                            "tokenAbbr": "ART",
                            "tokenName": "Example Multi Token",
                            "tokenDecimal": 0,
                            "tokenType": "trc721",
                        },
                    },
                ],
            },
        )
    )
    respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 1,
                "rangeTotal": 1,
                "data": [
                    {
                        "hash": "c" * 64,
                        "internal_hash": "d" * 64,
                        "timestamp": 1791547202000,
                        "from": ADDRESS,
                        "to": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "token_id": "_",
                        "call_value": 750_000,
                        "token_list": {
                            "token_id": "_",
                            "call_value": 750_000,
                            "tokenInfo": {
                                "tokenAbbr": "trx",
                                "tokenName": "trx",
                                "tokenDecimal": 6,
                                "tokenType": "trc10",
                            },
                        },
                        "valueInfoList": [
                            {
                                "callValue": 750_000,
                                "tokenInfo": {
                                    "tokenId": "_",
                                    "tokenAbbr": "trx",
                                    "tokenName": "trx",
                                    "tokenDecimal": 6,
                                    "tokenType": "trc10",
                                },
                            },
                            {
                                "callValue": 1200,
                                "tokenInfo": {
                                    "tokenId": "1002000",
                                    "tokenAbbr": "FOO",
                                    "tokenName": "Foo Token",
                                    "tokenDecimal": 0,
                                    "tokenType": "trc10",
                                },
                            },
                        ],
                    }
                ],
            },
        )
    )

    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet_transfers(
                session,
                TronScanClient(Settings(), http_client),
                Settings(),
                ADDRESS,
                start,
                end,
                10,
            )
            transfers = list(session.query(WalletTransfer).all())
            wallet = session.get(Wallet, ADDRESS)

    assert fetched == 6
    assert inserted == 6
    assert len(transfers) == 6
    assert {transfer.asset_type for transfer in transfers} == {
        "trx",
        "trc10",
        "trc20",
        "trc721",
        "trc1155",
    }
    native_transfer = next(transfer for transfer in transfers if transfer.asset_type == "trx")
    assert native_transfer.decimals == 6
    assert native_transfer.token_symbol == ASSET_TRX.upper()
    assert native_transfer.token_name == NATIVE_ASSET_NAME
    assert native_transfer.token_id == NATIVE_ASSET_ID
    internal_trc10 = next(
        transfer
        for transfer in transfers
        if transfer.source == "internal" and transfer.asset_type == "trc10"
    )
    assert internal_trc10.amount_raw == "1200"
    assert internal_trc10.token_id == str(1002000)
    assert internal_trc10.contract_address is None
    nft_transfer = next(transfer for transfer in transfers if transfer.asset_type == "trc721")
    assert nft_transfer.amount_raw == "1"
    assert nft_transfer.decimals == 0
    assert nft_transfer.token_id == str(965_650)
    assert nft_transfer.contract_address == "TXLAQ63Xg1NAzckPwKHvzw7CSEmLMEqcdj"
    trc1155_transfer = next(transfer for transfer in transfers if transfer.source == "trc1155")
    assert trc1155_transfer.asset_type == "trc1155"
    assert trc1155_transfer.token_id == str(42)
    assert trc1155_transfer.amount_raw == "3"
    assert trc1155_transfer.decimals == 0
    assert trc1155_transfer.raw_data["event_type"] == "Transfer"
    assert wallet is not None
    assert wallet.transfers_synced_at is not None
    assert wallet.transfers_synced_at.replace(tzinfo=UTC) == end
    assert wallet.source_sync_status["trx_trc10"]["state"] == "success"
    assert wallet.source_sync_status["trc20_trc721"]["fetched"] == 4
    assert wallet.source_sync_status["trc20_trc721"]["normalized"] == 2
    assert wallet.source_sync_status["trc1155"]["fetched"] == 3
    assert wallet.source_sync_status["trc1155"]["normalized"] == 1
    assert wallet.source_sync_status["internal"]["fetched"] == 1
    assert wallet.source_sync_status["internal"]["normalized"] == 2


@pytest.mark.asyncio
@respx.mock
async def test_transfer_sync_is_idempotent_for_overlapping_ranges() -> None:
    _mock_empty_trc1155_page()
    respx.get(f"{BASE_URL}/api/transfer").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 1,
                "rangeTotal": 1,
                "data": [
                    {
                        "transactionHash": TX_HASH,
                        "timestamp": 1791547200000,
                        "transferFromAddress": ADDRESS,
                        "transferToAddress": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
                        "amount": 10,
                        "tokenName": "_",
                        "contractRet": "SUCCESS",
                        "revert": False,
                        "tokenInfo": {
                            "tokenId": "_",
                            "tokenAbbr": "trx",
                            "tokenName": "trx",
                            "tokenDecimal": 6,
                            "tokenType": "trc10",
                        },
                    }
                ],
            },
        )
    )
    respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(200, json={"rangeTotal": 0, "total": 0, "token_transfers": []})
    )
    respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(200, json={"rangeTotal": 0, "total": 0, "data": []})
    )

    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            client = TronScanClient(Settings(), http_client)
            first = await sync_wallet_transfers(
                session, client, Settings(), ADDRESS, start, end, 10
            )
            second = await sync_wallet_transfers(
                session, client, Settings(), ADDRESS, start, end, 10
            )
            count = session.query(WalletTransfer).count()

    assert first == (1, 1)
    assert second == (1, 0)
    assert count == 1


@pytest.mark.asyncio
@respx.mock
async def test_transfer_sync_does_not_advance_checkpoint_on_capped_total() -> None:
    respx.get(f"{BASE_URL}/api/transfer").mock(
        return_value=httpx.Response(
            200,
            json={"total": 10_000, "data": []},
        )
    )
    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(RuntimeError, match="10,000-record cap"):
                await sync_wallet_transfers(
                    session,
                    TronScanClient(Settings(), http_client),
                    Settings(),
                    ADDRESS,
                    start,
                    end,
                    10,
                )
            wallet = session.get(Wallet, ADDRESS)

    assert wallet is not None
    assert wallet.transfers_synced_at is None


@pytest.mark.asyncio
@respx.mock
async def test_transfer_sync_keeps_identical_events_as_distinct_rows() -> None:
    _mock_empty_trc1155_page()
    record = {
        "transactionHash": TX_HASH,
        "timestamp": 1791547200000,
        "transferFromAddress": ADDRESS,
        "transferToAddress": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
        "amount": 10,
        "tokenName": "_",
        "contractRet": "SUCCESS",
        "revert": False,
        "tokenInfo": {
            "tokenId": "_",
            "tokenAbbr": "TRX",
            "tokenName": "TRON",
            "tokenDecimal": 6,
            "tokenType": "trc10",
        },
    }
    respx.get(f"{BASE_URL}/api/transfer").mock(
        return_value=httpx.Response(
            200,
            json={"total": 2, "rangeTotal": 2, "data": [record, record]},
        )
    )
    respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"total": 0, "rangeTotal": 0, "token_transfers": []},
        )
    )
    respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(200, json={"total": 0, "rangeTotal": 0, "data": []})
    )

    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            client = TronScanClient(Settings(), http_client)
            first = await sync_wallet_transfers(
                session, client, Settings(), ADDRESS, start, end, 10
            )
            second = await sync_wallet_transfers(
                session, client, Settings(), ADDRESS, start, end, 10
            )
            count = session.query(WalletTransfer).count()

    assert first == (2, 2)
    assert second == (2, 0)
    assert count == 2


@pytest.mark.asyncio
@respx.mock
async def test_transfer_sync_skips_unconfirmed_internal_records() -> None:
    _mock_empty_trc1155_page()
    respx.get(f"{BASE_URL}/api/transfer").mock(
        return_value=httpx.Response(
            200,
            json={"total": 0, "rangeTotal": 0, "data": []},
        )
    )
    respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"total": 0, "rangeTotal": 0, "token_transfers": []},
        )
    )
    respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 1,
                "rangeTotal": 1,
                "data": [{"confirmed": False, "rejected": False, "result": "SUCCESS"}],
            },
        )
    )

    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet_transfers(
                session,
                TronScanClient(Settings(), http_client),
                Settings(),
                ADDRESS,
                start,
                end,
                10,
            )
            count = session.query(WalletTransfer).count()

    assert fetched == 0
    assert inserted == 0
    assert count == 0


def test_trc20_normalization_rejects_non_integer_raw_quant() -> None:
    record = {
        "transaction_id": TX_HASH,
        "block_ts": 1_791_547_201_000,
        "from_address": ADDRESS,
        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
        "contract_address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
        "quant": "1.25",
        "contract_type": "trc20",
        "event_type": "Transfer",
        "tokenInfo": {
            "tokenId": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
            "tokenAbbr": "USDT",
            "tokenName": "Tether USD",
            "tokenDecimal": 6,
            "tokenType": "trc20",
        },
    }

    with pytest.raises(ValueError, match="no valid quant"):
        _normalize_transfer("trc20_trc721", record, 0)


@pytest.mark.parametrize("call_value", ["not-a-number", "-1", "1.5", True])
def test_internal_normalization_rejects_invalid_raw_call_value(call_value: object) -> None:
    record = {
        "hash": TX_HASH,
        "timestamp": 1_791_547_201_000,
        "from": ADDRESS,
        "to": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
        "token_id": "1002000",
        "token_list": {
            "token_id": "1002000",
            "call_value": call_value,
            "tokenInfo": {
                "tokenId": "1002000",
                "tokenAbbr": "FOO",
                "tokenName": "Foo Token",
                "tokenDecimal": 0,
                "tokenType": "trc10",
            },
        },
    }

    with pytest.raises(ValueError, match="no valid call_value"):
        _normalize_transfer("internal", record, 0)


def _trx_transfer_record(tx_hash: str, amount: int, timestamp: int) -> dict[str, object]:
    return {
        "transactionHash": tx_hash,
        "timestamp": timestamp,
        "transferFromAddress": ADDRESS,
        "transferToAddress": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
        "amount": amount,
        "tokenName": "_",
        "contractRet": "SUCCESS",
        "revert": False,
        "tokenInfo": {
            "tokenId": "_",
            "tokenAbbr": "TRX",
            "tokenName": "TRON",
            "tokenDecimal": 6,
            "tokenType": "trc10",
        },
    }


@pytest.mark.asyncio
@respx.mock
async def test_transfer_sync_fetches_all_pages_and_advances_checkpoint() -> None:
    _mock_empty_trc1155_page()
    first_page = respx.get(f"{BASE_URL}/api/transfer")
    first_page.side_effect = [
        httpx.Response(
            200,
            json={
                "total": 3,
                "rangeTotal": 3,
                "data": [
                    _trx_transfer_record("page-one", 100, 1_791_547_200_000),
                    _trx_transfer_record("page-two", 200, 1_791_547_201_000),
                ],
            },
        ),
        httpx.Response(
            200,
            json={
                "total": 3,
                "rangeTotal": 3,
                "data": [_trx_transfer_record("page-three", 300, 1_791_547_202_000)],
            },
        ),
    ]
    respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"total": 0, "rangeTotal": 0, "token_transfers": []},
        )
    )
    respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(200, json={"total": 0, "rangeTotal": 0, "data": []})
    )

    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet_transfers(
                session,
                TronScanClient(Settings(), http_client),
                Settings(),
                ADDRESS,
                start,
                end,
                2,
            )
            wallet = session.get(Wallet, ADDRESS)
            count = session.query(WalletTransfer).count()

    assert first_page.call_count == 2
    assert [call.request.url.params["start"] for call in first_page.calls] == ["0", "2"]
    assert fetched == 3
    assert inserted == 3
    assert count == 3
    assert wallet is not None
    assert wallet.transfers_synced_at is not None
    assert wallet.transfers_synced_at.replace(tzinfo=UTC) == end


@pytest.mark.asyncio
@respx.mock
async def test_transfer_sync_does_not_checkpoint_after_short_page_count_mismatch() -> None:
    _mock_empty_trc1155_page()
    route = respx.get(f"{BASE_URL}/api/transfer")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "total": 3,
                "rangeTotal": 3,
                "data": [
                    _trx_transfer_record("page-one", 100, 1_791_547_200_000),
                    _trx_transfer_record("page-two", 200, 1_791_547_201_000),
                ],
            },
        ),
        httpx.Response(
            200,
            json={"total": 3, "rangeTotal": 3, "data": []},
        ),
    ]
    respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"total": 0, "rangeTotal": 0, "token_transfers": []},
        )
    )
    respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(200, json={"total": 0, "rangeTotal": 0, "data": []})
    )

    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            with pytest.raises(RuntimeError, match="pagination ended early"):
                await sync_wallet_transfers(
                    session,
                    TronScanClient(Settings(), http_client),
                    Settings(),
                    ADDRESS,
                    start,
                    end,
                    2,
                )
            wallet = session.get(Wallet, ADDRESS)
            count = session.query(WalletTransfer).count()

    assert route.call_count == 2
    assert wallet is not None
    assert wallet.transfers_synced_at is None
    assert count == 2


@pytest.mark.asyncio
@respx.mock
async def test_transfer_sync_accepts_inaccurate_internal_pagination_counts() -> None:
    _mock_empty_trc1155_page()
    respx.get(f"{BASE_URL}/api/transfer").mock(
        return_value=httpx.Response(200, json={"total": 0, "rangeTotal": 0, "data": []})
    )
    respx.get(f"{BASE_URL}/api/token_trc20/transfers").mock(
        return_value=httpx.Response(
            200,
            json={"total": 0, "rangeTotal": 0, "token_transfers": []},
        )
    )
    respx.get(f"{BASE_URL}/api/internal-transaction").mock(
        return_value=httpx.Response(
            200,
            json={
                "totalHitsAccurate": False,
                "total": -1,
                "rangeTotal": -1,
                "data": [],
            },
        )
    )

    start = datetime(2026, 10, 9, tzinfo=UTC)
    end = start + timedelta(hours=1)
    async with httpx.AsyncClient(base_url=BASE_URL) as http_client:
        with SessionLocal() as session:
            fetched, inserted = await sync_wallet_transfers(
                session,
                TronScanClient(Settings(), http_client),
                Settings(),
                ADDRESS,
                start,
                end,
                10,
            )
            wallet = session.get(Wallet, ADDRESS)
            assert wallet is not None
            assert wallet.transfers_synced_at is not None
            assert wallet.transfers_synced_at.replace(tzinfo=UTC) == end

    assert fetched == 0
    assert inserted == 0


def test_trc1155_normalization_rejects_non_integer_raw_quant() -> None:
    record = {
        "transaction_id": TX_HASH,
        "block_ts": 1_791_547_201_000,
        "from_address": ADDRESS,
        "to_address": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
        "contract_address": "TExample1155Contract111111",
        "quant": "1.5",
        "contract_type": "trc1155",
        "event_type": "Transfer",
        "token_id": "42",
        "tokenInfo": {
            "tokenId": "TExample1155Contract111111",
            "tokenAbbr": "ART",
            "tokenName": "Example Multi Token",
            "tokenDecimal": 0,
            "tokenType": "trc721",
        },
    }

    with pytest.raises(ValueError, match="no valid quant"):
        _normalize_transfer("trc1155", record, 0)


def test_internal_transaction_uses_token_list_when_value_info_list_is_empty() -> None:
    record = {
        "hash": "c" * 64,
        "internal_hash": "d" * 64,
        "timestamp": 1_791_547_202_000,
        "from": ADDRESS,
        "to": "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8",
        "token_id": "_",
        "call_value": 750_000,
        "token_list": {
            "token_id": "_",
            "call_value": 750_000,
            "tokenInfo": {
                "tokenId": "_",
                "tokenAbbr": "TRX",
                "tokenName": "TRON",
                "tokenDecimal": 6,
                "tokenType": "trc10",
            },
        },
        "valueInfoList": [],
    }

    expanded = _expand_internal_record(record)
    assert len(expanded) == 1
    normalized = _normalize_transfer("internal", expanded[0], 0)
    assert normalized["amount_raw"] == "750000"
    assert normalized["asset_type"] == ASSET_TRX
    assert normalized["token_id"] == NATIVE_ASSET_ID
