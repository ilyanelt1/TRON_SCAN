from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from app.config import Settings
from app.database import SessionLocal
from app.transfer_sync import (
    ASSET_TRC10,
    ASSET_TRX,
    NATIVE_ASSET_ID,
    _expand_internal_record,
    _normalize_transfer,
    _optional_int,
    _required_amount,
    _required_decimals,
    _required_string,
    _sync_source,
    _timestamp,
    sync_wallet_transfers,
)

ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
OTHER_ADDRESS = "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8"
NOW_MS = 1_791_547_200_000


def trx_record() -> dict[str, object]:
    return {
        "transactionHash": "a" * 64,
        "timestamp": NOW_MS,
        "transferFromAddress": ADDRESS,
        "transferToAddress": OTHER_ADDRESS,
        "amount": 1_000,
        "tokenName": NATIVE_ASSET_ID,
        "tokenInfo": {
            "tokenId": NATIVE_ASSET_ID,
            "tokenAbbr": "trx",
            "tokenName": "tron",
            "tokenDecimal": 6,
            "tokenType": ASSET_TRC10,
        },
    }


def internal_record() -> dict[str, object]:
    return {
        "hash": "b" * 64,
        "internal_hash": "internal-hash",
        "timestamp": NOW_MS,
        "from": ADDRESS,
        "to": OTHER_ADDRESS,
        "token_id": NATIVE_ASSET_ID,
        "token_list": {
            "token_id": NATIVE_ASSET_ID,
            "call_value": 1_000,
            "tokenInfo": {
                "tokenId": NATIVE_ASSET_ID,
                "tokenAbbr": "trx",
                "tokenName": "tron",
                "tokenDecimal": 6,
                "tokenType": ASSET_TRC10,
            },
        },
        "valueInfoList": [
            {
                "callValue": 1_000,
                "tokenInfo": {
                    "tokenId": NATIVE_ASSET_ID,
                    "tokenAbbr": "trx",
                    "tokenName": "tron",
                    "tokenDecimal": 6,
                    "tokenType": ASSET_TRC10,
                },
            }
        ],
    }


@pytest.mark.parametrize("value", [None, "", "   ", 42])
def test_required_string_rejects_invalid_values(value: object) -> None:
    with pytest.raises(ValueError, match="no valid field"):
        _required_string({"field": value}, "field", 0)


@pytest.mark.parametrize("value", [True, "not-a-timestamp", 0, -1, float("inf"), float("nan")])
def test_timestamp_rejects_invalid_values(value: object) -> None:
    with pytest.raises(ValueError, match="no valid timestamp"):
        _timestamp({"timestamp": value}, "timestamp", 0)


def test_timestamp_rejects_out_of_platform_range() -> None:
    with pytest.raises(ValueError, match="invalid timestamp"):
        _timestamp({"timestamp": 1e300}, "timestamp", 0)


@pytest.mark.parametrize("value", [True, None, "not-an-integer", "-1"])
def test_required_amount_rejects_invalid_values(value: object) -> None:
    with pytest.raises(ValueError, match="no valid amount"):
        _required_amount({"amount": value}, "amount", 0)


@pytest.mark.parametrize("value", [True, -1, "6", None])
def test_required_decimals_rejects_invalid_values(value: object) -> None:
    with pytest.raises(ValueError, match="no valid decimals"):
        _required_decimals({"decimals": value}, "decimals", 0)


@pytest.mark.parametrize("value", [None, True, "6", -1])
def test_optional_int_returns_none_for_invalid_values(value: object) -> None:
    assert _optional_int({"value": value}, "value") is None


def test_optional_int_returns_non_negative_integer() -> None:
    assert _optional_int({"value": 6}, "value") == 6


def test_expand_internal_record_requires_value_info_list() -> None:
    with pytest.raises(ValueError, match="no valid valueInfoList"):
        _expand_internal_record({"hash": "a" * 64})


def test_expand_internal_record_returns_empty_for_no_events() -> None:
    assert _expand_internal_record({"valueInfoList": []}) == []


def test_expand_internal_record_builds_fallback_event_identity() -> None:
    record = internal_record()
    record.pop("internal_hash")
    expanded = _expand_internal_record(record)
    assert len(expanded) == 1
    assert expanded[0]["internal_event_id"].endswith(":value:0")


def test_expand_internal_record_rejects_non_object_event() -> None:
    with pytest.raises(ValueError, match="malformed valueInfoList item"):
        _expand_internal_record(
            {
                "hash": "a" * 64,
                "timestamp": NOW_MS,
                "from": ADDRESS,
                "to": OTHER_ADDRESS,
                "valueInfoList": [None],
            }
        )


def test_expand_internal_record_rejects_missing_token_info() -> None:
    with pytest.raises(ValueError, match="no tokenInfo"):
        _expand_internal_record(
            {
                "hash": "a" * 64,
                "timestamp": NOW_MS,
                "from": ADDRESS,
                "to": OTHER_ADDRESS,
                "valueInfoList": [{"callValue": 1}],
            }
        )


def test_expand_internal_record_rejects_invalid_call_value() -> None:
    record = internal_record()
    record["valueInfoList"] = [
        {
            "callValue": True,
            "tokenInfo": {
                "tokenId": NATIVE_ASSET_ID,
                "tokenAbbr": "trx",
                "tokenName": "tron",
                "tokenDecimal": 6,
                "tokenType": ASSET_TRC10,
            },
        }
    ]
    with pytest.raises(ValueError, match="invalid callValue"):
        _expand_internal_record(record)


def test_normalize_trx_transfer_accepts_missing_optional_token_info() -> None:
    record = trx_record()
    record.pop("tokenInfo")

    normalized = _normalize_transfer("trx_trc10", record, 0)

    assert normalized["asset_type"] == "trx"
    assert normalized["decimals"] == 6
    assert normalized["token_symbol"] == ASSET_TRX.upper()
    assert normalized["amount_raw"] == "1000"


def test_normalize_trx_transfer_rejects_unsupported_token_type() -> None:
    record = trx_record()
    record["tokenName"] = "Example Token"
    info = record["tokenInfo"]
    assert isinstance(info, dict)
    info["tokenType"] = "unexpected"
    with pytest.raises(ValueError, match="unsupported token type"):
        _normalize_transfer("trx_trc10", record, 0)


def test_normalize_token_transfer_rejects_unsupported_contract_type() -> None:
    record = {
        "transaction_id": "c" * 64,
        "block_ts": NOW_MS,
        "from_address": ADDRESS,
        "to_address": OTHER_ADDRESS,
        "contract_type": "unknown",
    }
    with pytest.raises(ValueError, match="unsupported contract_type"):
        _normalize_transfer("trc20_trc721", record, 0)


def test_normalize_token_transfer_rejects_missing_token_info() -> None:
    record = {
        "transaction_id": "c" * 64,
        "block_ts": NOW_MS,
        "from_address": ADDRESS,
        "to_address": OTHER_ADDRESS,
        "contract_type": "trc20",
    }
    with pytest.raises(ValueError, match="no tokenInfo"):
        _normalize_transfer("trc20_trc721", record, 0)


def test_normalize_token_transfer_rejects_contract_id_mismatch() -> None:
    record = {
        "transaction_id": "c" * 64,
        "block_ts": NOW_MS,
        "from_address": ADDRESS,
        "to_address": OTHER_ADDRESS,
        "contract_type": "trc20",
        "quant": "100",
        "contract_address": "contract-a",
        "tokenInfo": {
            "tokenId": "contract-b",
            "tokenAbbr": "foo",
            "tokenName": "foo token",
            "tokenDecimal": 6,
            "tokenType": "trc20",
        },
    }
    with pytest.raises(ValueError, match="inconsistent token contract IDs"):
        _normalize_transfer("trc20_trc721", record, 0)


@pytest.mark.asyncio
async def test_sync_source_rejects_non_list_page() -> None:
    fetcher = AsyncMock(return_value={"data": {}, "total": 0, "rangeTotal": 0})
    with SessionLocal() as session, pytest.raises(ValueError, match="invalid trx_trc10 page"):
        await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            10,
            2,
            "trx_trc10",
            fetcher,
            "data",
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "page",
    [
        {"data": [], "total": True, "rangeTotal": 0},
        {"data": [], "total": 0, "rangeTotal": -1},
        {"data": [], "total": -1, "rangeTotal": 0},
    ],
)
async def test_sync_source_rejects_invalid_pagination_metadata(page: dict[str, object]) -> None:
    fetcher = AsyncMock(return_value=page)
    with SessionLocal() as session, pytest.raises(ValueError, match="invalid trx_trc10"):
        await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            10,
            2,
            "trx_trc10",
            fetcher,
            "data",
        )


@pytest.mark.asyncio
async def test_sync_source_rejects_range_over_provider_cap() -> None:
    fetcher = AsyncMock(return_value={"data": [], "total": 10_000, "rangeTotal": 10_001})
    with (
        SessionLocal() as session,
        pytest.raises(RuntimeError, match="exceed the 10,000-record"),
    ):
        await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            10,
            2,
            "trx_trc10",
            fetcher,
            "data",
        )


@pytest.mark.asyncio
async def test_sync_source_rejects_capped_total_without_range_total() -> None:
    fetcher = AsyncMock(return_value={"data": [], "total": 10_000})
    with SessionLocal() as session, pytest.raises(RuntimeError, match="10,000-record cap"):
        await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            10,
            2,
            "trx_trc10",
            fetcher,
            "data",
        )


@pytest.mark.asyncio
async def test_sync_source_accepts_a_single_pagination_total() -> None:
    fetcher = AsyncMock(return_value={"data": [], "total": 0})
    with SessionLocal() as session:
        result = await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            10,
            2,
            "trx_trc10",
            fetcher,
            "data",
        )

    assert result == (0, 0, 0)
    fetcher.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_source_rejects_malformed_records() -> None:
    fetcher = AsyncMock(return_value={"data": [None], "total": 1, "rangeTotal": 1})
    with (
        SessionLocal() as session,
        pytest.raises(ValueError, match="malformed trx_trc10 record"),
    ):
        await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            10,
            2,
            "trx_trc10",
            fetcher,
            "data",
        )


@pytest.mark.asyncio
async def test_sync_source_rejects_inconsistent_provider_count() -> None:
    record = trx_record()
    record["contractRet"] = "SUCCESS"
    record["revert"] = False
    fetcher = AsyncMock(return_value={"data": [record], "total": 0, "rangeTotal": 0})
    with (
        SessionLocal() as session,
        pytest.raises(ValueError, match="inconsistent trx_trc10 pagination"),
    ):
        await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            10,
            2,
            "trx_trc10",
            fetcher,
            "data",
        )


@pytest.mark.asyncio
async def test_sync_source_rejects_short_page_when_provider_count_disagrees() -> None:
    fetcher = AsyncMock(return_value={"data": [], "total": 2, "rangeTotal": 2})
    with (
        SessionLocal() as session,
        pytest.raises(RuntimeError, match="pagination ended early"),
    ):
        await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            10,
            2,
            "trx_trc10",
            fetcher,
            "data",
        )

    fetcher.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_source_stops_after_page_limit() -> None:
    record = trx_record()
    record["contractRet"] = "SUCCESS"
    record["revert"] = False
    fetcher = AsyncMock(return_value={"data": [record], "total": 2, "rangeTotal": 2})
    with (
        SessionLocal() as session,
        pytest.raises(RuntimeError, match="synchronization page limit"),
    ):
        await _sync_source(
            session,
            ADDRESS,
            NOW_MS,
            NOW_MS + 1_000,
            1,
            1,
            "trx_trc10",
            fetcher,
            "data",
        )


@pytest.mark.asyncio
async def test_sync_wallet_transfers_rejects_invalid_arguments() -> None:
    now = datetime.now(UTC)
    with SessionLocal() as session, pytest.raises(ValueError, match="timezone-aware"):
        await sync_wallet_transfers(
            session,
            None,  # type: ignore[arg-type]
            Settings(),
            ADDRESS,
            now.replace(tzinfo=None),
            now,
            10,
        )
    with SessionLocal() as session, pytest.raises(ValueError, match="from_date"):
        await sync_wallet_transfers(
            session,
            None,  # type: ignore[arg-type]
            Settings(),
            ADDRESS,
            now,
            now - timedelta(seconds=1),
            10,
        )
    with SessionLocal() as session, pytest.raises(ValueError, match="page_size"):
        await sync_wallet_transfers(
            session,
            None,  # type: ignore[arg-type]
            Settings(max_page_size=5),
            ADDRESS,
            now,
            now,
            6,
        )
