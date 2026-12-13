import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from hashlib import sha256
from math import isfinite
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.repository import mark_transfers_synced, save_transfers, track_wallet
from app.tronscan import TronScanClient

PROVIDER_MAX_OFFSET = 10_000
ASSET_TRX = "trx"
ASSET_TRC10 = "trc10"
ASSET_TRC20 = "trc20"
ASSET_TRC721 = "trc721"
NATIVE_ASSET_ID = chr(95)
NATIVE_ASSET_NAME = bytes.fromhex("54524f4e").decode()

TransferFetcher = Callable[[str, int, int, int, int], Awaitable[dict[str, Any]]]


def _required_string(record: dict[str, Any], key: str, index: int) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"TronScan transfer at index {index} has no valid {key}")
    return value


def _timestamp(record: dict[str, Any], key: str, index: int) -> datetime:
    value = record.get(key)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"TronScan transfer at index {index} has no valid {key}")
    try:
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError(f"TronScan transfer at index {index} has an invalid {key}") from exc


def _nested_dict(record: dict[str, Any], key: str) -> dict[str, Any]:
    value = record.get(key)
    return value if isinstance(value, dict) else {}


def _optional_string(record: dict[str, Any], key: str) -> str | None:
    value = record.get(key)
    return str(value) if value is not None else None


def _required_amount(record: dict[str, Any], key: str, index: int) -> str:
    value = record.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"TronScan transfer at index {index} has no valid {key}")
    amount = str(value)
    try:
        numeric_amount = int(amount)
    except ValueError as exc:
        raise ValueError(f"TronScan transfer at index {index} has no valid {key}") from exc
    if numeric_amount < 0:
        raise ValueError(f"TronScan transfer at index {index} has no valid {key}")
    return amount


def _required_decimals(record: dict[str, Any], key: str, index: int) -> int:
    value = record.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"TronScan transfer at index {index} has no valid {key}")
    return value


def _optional_int(record: dict[str, Any], key: str) -> int | None:
    value = record.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _provider_event_id(record: dict[str, Any]) -> str | None:
    for key in ("id", "event_id", "eventId", "event_index", "eventIndex", "log_index", "logIndex"):
        value = record.get(key)
        if value is not None and str(value).strip():
            return str(value)
    return None


def _successful_confirmed_record(record: dict[str, Any], index: int, source: str) -> bool:
    confirmed = record.get("confirmed")
    reverted = record.get("revert")
    rejected = record.get("rejected")
    contract_result = record.get("contractRet")
    final_result = record.get("finalResult")
    result = record.get("result")

    for key, value in (("confirmed", confirmed), ("revert", reverted), ("rejected", rejected)):
        if value is not None and not isinstance(value, bool):
            raise ValueError(f"TronScan {source} record at index {index} has an invalid {key} flag")
    for key, value in (("contractRet", contract_result), ("finalResult", final_result)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"TronScan {source} record at index {index} has an invalid {key}")
    if confirmed is False or reverted is True or rejected is True:
        return False
    if contract_result is not None and contract_result != "SUCCESS":
        return False
    if final_result is not None and final_result != "SUCCESS":
        return False
    if isinstance(result, str) and result.upper() != "SUCCESS":
        return False
    return True


def _event_key(
    source: str,
    tx_hash: str,
    unique_id: str | None,
    timestamp: datetime,
    from_address: str | None,
    to_address: str | None,
    asset_type: str,
    contract_address: str | None,
    token_id: str | None,
    amount_raw: str | None,
    fallback_ordinal: int = 0,
) -> str:
    fallback_identity = "|".join(
        (
            tx_hash,
            timestamp.isoformat(),
            from_address or "",
            to_address or "",
            asset_type,
            contract_address or "",
            token_id or "",
            amount_raw or "",
            f"occurrence:{fallback_ordinal}",
        )
    )
    identity = unique_id or fallback_identity
    return sha256(f"{source}|{identity}".encode()).hexdigest()


def _normalize_transfer(
    source: str,
    record: dict[str, Any],
    index: int,
    fallback_ordinal: int = 0,
) -> dict[str, object]:
    token_id: str | None = None
    token_symbol: str | None = None
    token_name: str | None = None
    contract_address: str | None = None
    decimals: int | None = None
    unique_id: str | None = None

    if source == "trx_trc10":
        tx_hash = _required_string(record, "transactionHash", index)
        timestamp = _timestamp(record, "timestamp", index)
        from_address = _required_string(record, "transferFromAddress", index)
        to_address = _required_string(record, "transferToAddress", index)
        token_info = _nested_dict(record, "tokenInfo")
        if not token_info:
            raise ValueError(f"TronScan transfer at index {index} has no tokenInfo")
        token_id = _required_string(token_info, "tokenId", index)
        decimals = _required_decimals(token_info, "tokenDecimal", index)
        token_type = _required_string(token_info, "tokenType", index).lower()
        if token_type != ASSET_TRC10:
            raise ValueError(f"TronScan transfer at index {index} has an unsupported token type")
        raw_token_name = _required_string(record, "tokenName", index)
        token_name = _required_string(token_info, "tokenName", index)
        asset_type = (
            ASSET_TRX
            if raw_token_name == NATIVE_ASSET_ID or token_type == ASSET_TRX
            else ASSET_TRC10
        )
        amount_raw = _required_amount(record, "amount", index)
        contract_address = None
        token_symbol = _required_string(token_info, "tokenAbbr", index)
        unique_id = _provider_event_id(record)
    elif source == "trc20_trc721":
        tx_hash = _required_string(record, "transaction_id", index)
        timestamp = _timestamp(record, "block_ts", index)
        from_address = _required_string(record, "from_address", index)
        to_address = _required_string(record, "to_address", index)
        token_info = _nested_dict(record, "tokenInfo")
        token_type = _required_string(record, "contract_type", index).lower()
        if token_type not in {ASSET_TRC20, ASSET_TRC721}:
            raise ValueError(f"TronScan transfer at index {index} has an unsupported contract_type")
        if not token_info:
            raise ValueError(f"TronScan transfer at index {index} has no tokenInfo")
        asset_type = ASSET_TRC721 if token_type == ASSET_TRC721 else ASSET_TRC20
        amount_raw = _required_string(record, "quant", index)
        contract_address = _required_string(record, "contract_address", index)
        token_contract_id = _required_string(token_info, "tokenId", index)
        if token_contract_id != contract_address:
            raise ValueError(
                f"TronScan transfer at index {index} has inconsistent token contract IDs"
            )
        token_id = (
            _optional_string(record, "token_id")
            if asset_type == ASSET_TRC721
            else token_contract_id
        )
        token_symbol = _required_string(token_info, "tokenAbbr", index)
        token_name = _required_string(token_info, "tokenName", index)
        unique_id = _optional_string(record, "id")
        decimals = _required_decimals(token_info, "tokenDecimal", index)
    else:
        tx_hash = _required_string(record, "hash", index)
        timestamp = _timestamp(record, "timestamp", index)
        from_address = _required_string(record, "from", index)
        to_address = _required_string(record, "to", index)
        token_list = _nested_dict(record, "token_list")
        token_info = _nested_dict(token_list, "tokenInfo")
        token_id = _optional_string(record, "token_id") or _optional_string(token_list, "token_id")
        if token_id is None:
            raise ValueError(f"TronScan internal transaction at index {index} has no token_id")
        if not token_info:
            raise ValueError(f"TronScan internal transaction at index {index} has no tokenInfo")
        token_info_token_id = _required_string(token_info, "tokenId", index)
        if token_info_token_id != token_id:
            raise ValueError(
                f"TronScan internal transaction at index {index} has inconsistent token IDs"
            )
        token_type = _required_string(token_info, "tokenType", index).lower()
        if token_type not in {ASSET_TRC10, ASSET_TRC20, ASSET_TRC721}:
            raise ValueError(
                f"TronScan internal transaction at index {index} has an unsupported token type"
            )
        asset_type = ASSET_TRX if token_id == NATIVE_ASSET_ID else token_type
        amount_value = token_list.get("call_value")
        if amount_value is None:
            amount_value = record.get("call_value")
        if isinstance(amount_value, bool) or not isinstance(amount_value, (int, str)):
            raise ValueError(
                f"TronScan internal transaction at index {index} has no valid call_value"
            )
        amount_raw = str(amount_value)
        if not amount_raw.strip():
            raise ValueError(
                f"TronScan internal transaction at index {index} has no valid call_value"
            )
        contract_address = (
            token_id if asset_type in {ASSET_TRC20, ASSET_TRC721} and token_id else None
        )
        token_symbol = _required_string(token_info, "tokenAbbr", index)
        token_name = _required_string(token_info, "tokenName", index)
        unique_id = (
            _optional_string(record, "internal_event_id")
            or _optional_string(record, "internal_hash")
            or _provider_event_id(record)
        )
        decimals = _required_decimals(token_info, "tokenDecimal", index)

    if asset_type == ASSET_TRX:
        token_id = NATIVE_ASSET_ID
        contract_address = None
        token_symbol = ASSET_TRX.upper()
        token_name = NATIVE_ASSET_NAME

    event_key = _event_key(
        source,
        tx_hash,
        unique_id,
        timestamp,
        from_address,
        to_address,
        asset_type,
        contract_address,
        token_id,
        amount_raw,
        fallback_ordinal,
    )
    return {
        "source": source,
        "asset_type": asset_type,
        "event_key": event_key,
        "tx_hash": tx_hash,
        "block_timestamp": timestamp,
        "from_address": from_address,
        "to_address": to_address,
        "contract_address": contract_address,
        "token_id": token_id,
        "token_symbol": token_symbol,
        "token_name": token_name,
        "decimals": decimals,
        "amount_raw": amount_raw,
        "raw_data": record,
    }


def _expand_internal_record(record: dict[str, Any]) -> list[dict[str, Any]]:
    value_info_list = record.get("valueInfoList")
    if not isinstance(value_info_list, list):
        raise ValueError("TronScan internal transaction has no valid valueInfoList")
    if not value_info_list:
        return []

    base_hash = _optional_string(record, "internal_hash")
    if base_hash is None:
        base_hash = "|".join(
            (
                _required_string(record, "hash", 0),
                str(record.get("timestamp", "")),
                str(record.get("from", "")),
                str(record.get("to", "")),
            )
        )

    original_token_list = _nested_dict(record, "token_list")
    expanded: list[dict[str, Any]] = []
    for index, value_info in enumerate(value_info_list):
        if not isinstance(value_info, dict):
            raise ValueError(
                f"TronScan internal transaction has malformed valueInfoList item {index}"
            )
        token_info = _nested_dict(value_info, "tokenInfo")
        if not token_info:
            raise ValueError(
                f"TronScan internal transaction has no tokenInfo at value index {index}"
            )
        token_id = (
            _optional_string(token_info, "tokenId")
            or _optional_string(original_token_list, "token_id")
            or _optional_string(record, "token_id")
        )
        call_value = value_info.get("callValue")
        if isinstance(call_value, bool) or not isinstance(call_value, (int, str)):
            raise ValueError(
                f"TronScan internal transaction has invalid callValue at index {index}"
            )

        expanded_record = dict(record)
        expanded_record["internal_event_id"] = f"{base_hash}:value:{index}"
        expanded_record["token_id"] = token_id
        expanded_record["token_list"] = {
            "token_id": token_id,
            "call_value": call_value,
            "tokenInfo": token_info,
        }
        expanded_record["selected_value_info"] = value_info
        expanded.append(expanded_record)

    return expanded


async def _sync_source(
    session: Session,
    address: str,
    start_timestamp: int,
    end_timestamp: int,
    page_size: int,
    max_pages: int,
    source: str,
    fetcher: TransferFetcher,
    records_key: str,
) -> tuple[int, int]:
    fetched = 0
    inserted = 0
    offset = 0
    fallback_occurrences: dict[str, int] = {}
    page_limit = min(max_pages, (PROVIDER_MAX_OFFSET + page_size - 1) // page_size)

    for _ in range(page_limit):
        page = await fetcher(
            address,
            page_size,
            offset,
            start_timestamp,
            end_timestamp,
        )
        records = page.get(records_key, [])
        if not isinstance(records, list):
            raise ValueError(f"TronScan returned an invalid {source} page")

        range_total = page.get("rangeTotal")
        total = page.get("total")
        if range_total is not None and (
            isinstance(range_total, bool) or not isinstance(range_total, int) or range_total < 0
        ):
            raise ValueError(f"TronScan returned invalid {source} rangeTotal")
        if total is not None and (
            isinstance(total, bool) or not isinstance(total, int) or total < 0
        ):
            raise ValueError(f"TronScan returned invalid {source} total")
        reported_total = range_total if range_total is not None else total

        if range_total is not None and range_total > PROVIDER_MAX_OFFSET:
            raise RuntimeError(
                f"{source} results exceed the 10,000-record provider window; "
                "split the requested time range"
            )
        if range_total is None and total == PROVIDER_MAX_OFFSET:
            raise RuntimeError(
                f"{source} total reached the 10,000-record cap; "
                "split the requested time range to verify completeness"
            )
        if range_total is None or total is None:
            raise ValueError(f"TronScan returned incomplete {source} pagination metadata")

        normalized: list[dict[str, object]] = []
        for index, item in enumerate(records):
            if not isinstance(item, dict):
                raise ValueError(f"TronScan returned a malformed {source} record")
            if not _successful_confirmed_record(item, index, source):
                continue
            if source == "trx_trc10":
                contract_result = _required_string(item, "contractRet", index)
                reverted = item.get("revert")
                if not isinstance(reverted, bool):
                    raise ValueError(f"TronScan transfer at index {index} has no valid revert flag")
                if contract_result != "SUCCESS" or reverted:
                    continue
            if source == "trc20_trc721":
                event_type = _required_string(item, "event_type", index)
                final_result = _required_string(item, "finalResult", index)
                contract_result = _required_string(item, "contractRet", index)
                reverted = item.get("revert")
                if not isinstance(reverted, bool):
                    raise ValueError(f"TronScan transfer at index {index} has no valid revert flag")
                if (
                    event_type != "Transfer"
                    or final_result != "SUCCESS"
                    or contract_result != "SUCCESS"
                    or reverted
                ):
                    continue
            source_records = _expand_internal_record(item) if source == "internal" else [item]
            for source_record in source_records:
                if _provider_event_id(source_record) is not None:
                    fallback_ordinal = 0
                else:
                    fingerprint = sha256(
                        json.dumps(
                            source_record,
                            sort_keys=True,
                            separators=(",", ":"),
                            default=str,
                        ).encode()
                    ).hexdigest()
                    fallback_ordinal = fallback_occurrences.get(fingerprint, 0)
                    fallback_occurrences[fingerprint] = fallback_ordinal + 1
                normalized.append(
                    _normalize_transfer(source, source_record, index, fallback_ordinal)
                )

        page_record_count = len(records)
        if isinstance(reported_total, int) and page_record_count > reported_total:
            raise ValueError(f"TronScan returned inconsistent {source} pagination metadata")

        fetched += len(normalized)
        inserted += save_transfers(session, address, normalized)
        next_offset = offset + page_record_count

        if page_record_count < page_size:
            if isinstance(reported_total, int) and next_offset < reported_total:
                raise RuntimeError(f"TronScan returned an incomplete {source} page")
            break
        if isinstance(reported_total, int) and next_offset >= reported_total:
            break
        if next_offset >= PROVIDER_MAX_OFFSET:
            raise RuntimeError(
                f"{source} pagination reached the 10,000-record provider offset limit"
            )
        offset = next_offset
    else:
        raise RuntimeError(f"{source} synchronization page limit reached")

    return fetched, inserted


async def sync_wallet_transfers(
    session: Session,
    client: TronScanClient,
    settings: Settings,
    address: str,
    from_date: datetime,
    to_date: datetime,
    page_size: int,
) -> tuple[int, int]:
    if from_date.tzinfo is None or to_date.tzinfo is None:
        raise ValueError("sync date range must be timezone-aware")
    if from_date > to_date:
        raise ValueError("from_date must not be later than to_date")
    if to_date.astimezone(UTC) > datetime.now(UTC):
        raise ValueError("to_date must not be in the future")
    if page_size < 1 or page_size > settings.max_page_size:
        raise ValueError("page_size is outside the configured bounds")

    track_wallet(session, address)
    start_timestamp = int(from_date.timestamp() * 1000)
    end_timestamp = int(to_date.timestamp() * 1000)
    sources: list[tuple[str, TransferFetcher, str]] = [
        ("trx_trc10", client.get_transfers, "data"),
        ("trc20_trc721", client.get_token_transfers, "token_transfers"),
        ("internal", client.get_internal_transactions, "data"),
    ]

    fetched = 0
    inserted = 0
    for source, fetcher, records_key in sources:
        source_fetched, source_inserted = await _sync_source(
            session,
            address,
            start_timestamp,
            end_timestamp,
            page_size,
            settings.max_sync_pages,
            source,
            fetcher,
            records_key,
        )
        fetched += source_fetched
        inserted += source_inserted

    mark_transfers_synced(session, address, to_date)
    return fetched, inserted
