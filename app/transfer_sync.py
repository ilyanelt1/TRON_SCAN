import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from hashlib import sha256
from math import isfinite
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.repository import mark_transfers_synced, save_transfers, track_wallet
from app.status import is_confirmed_successful
from app.sync_status import record_source_sync_status
from app.tronscan import TronScanClient

PROVIDER_MAX_OFFSET = 10_000
ASSET_TRX = "trx"
ASSET_TRC10 = "trc10"
ASSET_TRC20 = "trc20"
ASSET_TRC721 = "trc721"
ASSET_TRC1155 = "trc1155"
NATIVE_ASSET_ID = chr(95)
NATIVE_ASSET_NAME = bytes.fromhex("54524f4e").decode()

TransferFetcher = Callable[[str, int, int, int, int], Awaitable[dict[str, Any]]]
logger = logging.getLogger(__name__)


def _optional_count(value: object, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"TronScan returned invalid {field_name} pagination metadata")
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError as exc:
            raise ValueError(f"TronScan returned invalid {field_name} pagination metadata") from exc
    if not isinstance(value, int) or value < 0:
        raise ValueError(f"TronScan returned invalid {field_name} pagination metadata")
    return value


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
) -> str:
    identity = unique_id or "|".join(
        (
            tx_hash,
            timestamp.isoformat(),
            from_address or "",
            to_address or "",
            asset_type,
            contract_address or "",
            token_id or "",
            amount_raw or "",
        )
    )
    return sha256(f"{source}|{identity}".encode()).hexdigest()


def _normalize_transfer(
    source: str,
    record: dict[str, Any],
    index: int,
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
        raw_token_name = _required_string(record, "tokenName", index)
        token_info = _nested_dict(record, "tokenInfo")
        token_type_value = token_info.get("tokenType")
        token_type = token_type_value.lower() if isinstance(token_type_value, str) else None
        amount_raw = _required_amount(record, "amount", index)
        contract_address = None
        unique_id = _optional_string(record, "id")

        if raw_token_name == NATIVE_ASSET_ID or token_type == ASSET_TRX:
            # The current asset-transfer endpoint may return an empty optional
            # tokenInfo object for native TRX. TRX uses six SUN decimals.
            asset_type = ASSET_TRX
            token_id = NATIVE_ASSET_ID
            token_symbol = ASSET_TRX.upper()
            token_name = NATIVE_ASSET_NAME
            decimals = 6
        else:
            if not token_info:
                raise ValueError(f"TronScan transfer at index {index} has no tokenInfo")
            token_id = _required_string(token_info, "tokenId", index)
            decimals = _required_decimals(token_info, "tokenDecimal", index)
            if token_type != ASSET_TRC10:
                raise ValueError(
                    f"TronScan transfer at index {index} has an unsupported token type"
                )
            asset_type = ASSET_TRC10
            token_name = _required_string(token_info, "tokenName", index)
            token_symbol = _required_string(token_info, "tokenAbbr", index)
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
        amount_raw = _required_amount(record, "quant", index)
        contract_address = _required_string(record, "contract_address", index)
        token_contract_id = _required_string(token_info, "tokenId", index)
        if token_contract_id != contract_address:
            raise ValueError(
                f"TronScan transfer at index {index} has inconsistent token contract IDs"
            )
        if asset_type == ASSET_TRC721:
            raw_nft_token_id = record.get("token_id")
            token_id = (
                str(raw_nft_token_id)
                if isinstance(raw_nft_token_id, (str, int))
                and not isinstance(raw_nft_token_id, bool)
                and str(raw_nft_token_id).strip()
                else None
            )
        else:
            token_id = token_contract_id
        token_symbol = _required_string(token_info, "tokenAbbr", index)
        token_name = _required_string(token_info, "tokenName", index)
        unique_id = _optional_string(record, "id")
        decimals = _required_decimals(token_info, "tokenDecimal", index)
    elif source == "trc1155":
        tx_hash = _required_string(record, "transaction_id", index)
        timestamp = _timestamp(record, "block_ts", index)
        from_address = _required_string(record, "from_address", index)
        to_address = _required_string(record, "to_address", index)
        contract_address = _required_string(record, "contract_address", index)
        token_id = _required_string(record, "token_id", index)
        token_info = _nested_dict(record, "tokenInfo")
        if not token_info:
            raise ValueError(f"TronScan TRC1155 transfer at index {index} has no tokenInfo")
        token_contract_id = _required_string(token_info, "tokenId", index)
        if token_contract_id != contract_address:
            raise ValueError(
                f"TronScan TRC1155 transfer at index {index} has inconsistent token contracts"
            )
        asset_type = ASSET_TRC1155
        amount_raw = _required_amount(record, "quant", index)
        token_symbol = _required_string(token_info, "tokenAbbr", index)
        token_name = _required_string(token_info, "tokenName", index)
        decimals = _required_decimals(token_info, "tokenDecimal", index)
        unique_id = _optional_string(record, "id") or _optional_string(record, "event_index")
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
        amount_raw = _required_amount({"call_value": amount_value}, "call_value", index)
        contract_address = (
            token_id if asset_type in {ASSET_TRC20, ASSET_TRC721} and token_id else None
        )
        token_symbol = _required_string(token_info, "tokenAbbr", index)
        token_name = _required_string(token_info, "tokenName", index)
        unique_id = _optional_string(record, "internal_event_id") or _optional_string(
            record, "internal_hash"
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

    original_token_list = _nested_dict(record, "token_list")
    if not value_info_list:
        # Some provider variants return an empty valueInfoList even though the
        # canonical token_list.call_value contains a non-zero internal value.
        token_info = _nested_dict(original_token_list, "tokenInfo")
        call_value = original_token_list.get("call_value", record.get("call_value"))
        if not token_info or isinstance(call_value, bool) or not isinstance(call_value, (int, str)):
            return []
        try:
            if int(str(call_value)) <= 0:
                return []
        except ValueError as exc:
            raise ValueError("TronScan internal transaction has invalid call_value") from exc
        token_id = (
            _optional_string(original_token_list, "token_id")
            or _optional_string(record, "token_id")
            or _optional_string(token_info, "tokenId")
        )
        if token_id is None:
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
        token_info = dict(token_info)
        token_info.setdefault("tokenId", token_id)
        expanded_record = dict(record)
        expanded_record["internal_event_id"] = f"{base_hash}:token_list"
        expanded_record["token_id"] = token_id
        expanded_record["token_list"] = {
            "token_id": token_id,
            "call_value": call_value,
            "tokenInfo": token_info,
        }
        expanded_record["selected_value_info"] = None
        return [expanded_record]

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
        if token_id is None:
            raise ValueError(
                f"TronScan internal transaction has no token ID at value index {index}"
            )
        token_info = dict(token_info)
        token_info.setdefault("tokenId", token_id)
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
) -> tuple[int, int, int]:
    fetched = 0
    provider_records = 0
    inserted = 0
    offset = 0
    event_occurrences: dict[str, int] = {}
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

        if page.get("totalHitsAccurate") is False:
            range_total = None
            total = None
        else:
            range_total = _optional_count(page.get("rangeTotal"), f"{source} rangeTotal")
            total = _optional_count(page.get("total"), f"{source} total")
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
        if reported_total is None:
            logger.warning(
                "provider_pagination_counts_unavailable source=%s address=%s; "
                "using returned page length",
                source,
                address,
            )

        normalized: list[dict[str, object]] = []
        for index, item in enumerate(records):
            if not isinstance(item, dict):
                raise ValueError(f"TronScan returned a malformed {source} record")
            if not is_confirmed_successful(item):
                continue
            if source in {"trc20_trc721", "trc1155"}:
                event_type = _required_string(item, "event_type", index)
                if event_type != "Transfer":
                    continue
            source_records = _expand_internal_record(item) if source == "internal" else [item]
            for source_record in source_records:
                normalized_record = _normalize_transfer(source, source_record, index)
                base_event_key = str(normalized_record["event_key"])
                occurrence = event_occurrences.get(base_event_key, 0)
                event_occurrences[base_event_key] = occurrence + 1
                if occurrence:
                    normalized_record["event_key"] = sha256(
                        f"{base_event_key}|duplicate:{occurrence}".encode()
                    ).hexdigest()
                normalized.append(normalized_record)

        page_record_count = len(records)
        provider_records += page_record_count
        if isinstance(reported_total, int) and page_record_count > reported_total:
            raise ValueError(f"TronScan returned inconsistent {source} pagination metadata")

        fetched += len(normalized)
        inserted += save_transfers(session, address, normalized)
        next_offset = offset + page_record_count

        if page_record_count < page_size:
            if reported_total is not None and next_offset != reported_total:
                raise RuntimeError(
                    f"{source} pagination ended early: provider reported "
                    f"{reported_total} records but returned {next_offset}"
                )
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

    return provider_records, fetched, inserted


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
    if page_size < 1 or page_size > settings.max_page_size:
        raise ValueError("page_size is outside the configured bounds")
    if to_date.astimezone(UTC) > datetime.now(UTC):
        raise ValueError("to_date must not be in the future")

    track_wallet(session, address)
    start_timestamp = int(from_date.timestamp() * 1000)
    end_timestamp = int(to_date.timestamp() * 1000)
    sources: list[tuple[str, TransferFetcher, str]] = [
        ("trx_trc10", client.get_transfers, "data"),
        ("trc20_trc721", client.get_token_transfers, "token_transfers"),
        ("trc1155", client.get_trc1155_transfers, "token_transfers"),
        ("internal", client.get_internal_transactions, "data"),
    ]

    fetched = 0
    inserted = 0
    for source, fetcher, records_key in sources:
        record_source_sync_status(
            session,
            address,
            source,
            "running",
            from_timestamp=start_timestamp,
            to_timestamp=end_timestamp,
        )
        try:
            source_provider_records, source_fetched, source_inserted = await _sync_source(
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
        except Exception as exc:
            session.rollback()
            record_source_sync_status(
                session,
                address,
                source,
                "failed",
                from_timestamp=start_timestamp,
                to_timestamp=end_timestamp,
                error=exc,
            )
            raise
        record_source_sync_status(
            session,
            address,
            source,
            "success",
            from_timestamp=start_timestamp,
            to_timestamp=end_timestamp,
            fetched=source_provider_records,
            normalized=source_fetched,
            inserted=source_inserted,
        )
        fetched += source_fetched
        inserted += source_inserted

    mark_transfers_synced(session, address, to_date)
    return fetched, inserted
