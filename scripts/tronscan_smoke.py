"""Opt-in live contract smoke checks for the public TronScan API."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any

import httpx
from app.config import Settings
from app.tronscan import TronScanClient
from app.validation import validate_tron_address


def _is_positive_timestamp(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
        and value > 0
    )


def _require_string(record: dict[str, Any], key: str, source: str, index: int) -> None:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{source}[{index}] has no valid {key}")


def _require_token_info(
    record: dict[str, Any],
    source: str,
    index: int,
    parent_key: str = "tokenInfo",
    require_token_id: bool = True,
) -> None:
    token_info = record.get(parent_key)
    if not isinstance(token_info, dict):
        raise ValueError(f"{source}[{index}] has no valid {parent_key}")
    keys = ("tokenId", "tokenAbbr", "tokenName", "tokenType")
    required_keys = keys if require_token_id else keys[1:]
    for key in required_keys:
        _require_string(token_info, key, source, index)
    decimals = token_info.get("tokenDecimal")
    if isinstance(decimals, bool) or not isinstance(decimals, int) or decimals < 0:
        raise ValueError(f"{source}[{index}] has no valid tokenDecimal")


def _validate_record(source: str, record: dict[str, Any], index: int) -> None:
    if source == "transactions":
        _require_string(record, "hash", source, index)
        if not _is_positive_timestamp(record.get("timestamp")):
            raise ValueError(f"{source}[{index}] has no valid timestamp")
        return

    if source == "trx_trc10":
        for key in ("transactionHash", "transferFromAddress", "transferToAddress", "tokenName"):
            _require_string(record, key, source, index)
        if not _is_positive_timestamp(record.get("timestamp")):
            raise ValueError(f"{source}[{index}] has no valid timestamp")
        amount = record.get("amount")
        if isinstance(amount, bool) or not isinstance(amount, (int, str)):
            raise ValueError(f"{source}[{index}] has no valid amount")
        # Native TRX uses tokenName "_" and may have an empty optional tokenInfo.
        if record.get("tokenName") != "_":
            _require_token_info(record, source, index)
        return

    if source == "trc20_trc721":
        for key in (
            "transaction_id",
            "from_address",
            "to_address",
            "contract_address",
            "contract_type",
            "event_type",
            "quant",
        ):
            _require_string(record, key, source, index)
        if not _is_positive_timestamp(record.get("block_ts")):
            raise ValueError(f"{source}[{index}] has no valid block_ts")
        _require_token_info(record, source, index)
        return

    if source == "trc1155":
        for key in (
            "transaction_id",
            "from_address",
            "to_address",
            "contract_address",
            "contract_type",
            "event_type",
            "quant",
            "token_id",
        ):
            _require_string(record, key, source, index)
        if record["contract_type"] != "trc1155":
            raise ValueError(f"{source}[{index}] has an unexpected contract_type")
        if record["event_type"] not in {"Transfer", "Approval"}:
            raise ValueError(f"{source}[{index}] has an unknown event_type")
        if not _is_positive_timestamp(record.get("block_ts")):
            raise ValueError(f"{source}[{index}] has no valid block_ts")
        _require_token_info(record, source, index)
        return

    if source == "internal":
        for key in ("hash", "internal_hash", "from", "to"):
            _require_string(record, key, source, index)
        if not _is_positive_timestamp(record.get("timestamp")):
            raise ValueError(f"{source}[{index}] has no valid timestamp")
        token_list = record.get("token_list")
        if not isinstance(token_list, dict):
            raise ValueError(f"{source}[{index}] has no valid token_list")
        _require_token_info(token_list, source, index, require_token_id=False)
        call_value = token_list.get("call_value")
        if isinstance(call_value, bool) or not isinstance(call_value, (int, str)):
            raise ValueError(f"{source}[{index}] has no valid token_list.call_value")
        token_info = token_list.get("tokenInfo")
        token_info_id = token_info.get("tokenId") if isinstance(token_info, dict) else None
        token_id = token_list.get("token_id") or record.get("token_id") or token_info_id
        if not isinstance(token_id, str) or not token_id.strip():
            raise ValueError(f"{source}[{index}] has no valid token ID")
        values = record.get("valueInfoList")
        if not isinstance(values, list):
            raise ValueError(f"{source}[{index}] has no valid valueInfoList")
        for value_index, value_info in enumerate(values):
            if not isinstance(value_info, dict):
                raise ValueError(f"{source}[{index}].valueInfoList[{value_index}] is not an object")
            _require_token_info(
                value_info,
                source,
                value_index,
                parent_key="tokenInfo",
                require_token_id=False,
            )
            value_info_token_id = value_info["tokenInfo"].get("tokenId") or token_id
            if not isinstance(value_info_token_id, str) or not value_info_token_id.strip():
                raise ValueError(f"{source}[{index}].valueInfoList[{value_index}] has no token ID")
            call_amount = value_info.get("callValue")
            if isinstance(call_amount, bool) or not isinstance(call_amount, (int, str)):
                raise ValueError(
                    f"{source}[{index}].valueInfoList[{value_index}] has no valid callValue"
                )
        return

    raise ValueError(f"Unknown TronScan response type: {source}")


def _optional_count(value: object, source: str, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{source} response has invalid {field}")
    return value


def _validate_page(
    source: str,
    payload: dict[str, Any],
    records_key: str,
) -> tuple[list[dict[str, Any]], int | None, int | None]:
    records = payload.get(records_key)
    if not isinstance(records, list):
        raise ValueError(f"{source} response has no {records_key} array")

    if payload.get("totalHitsAccurate") is False:
        total = None
        range_total = None
    else:
        total = _optional_count(payload.get("total"), source, "total")
        range_total = _optional_count(payload.get("rangeTotal"), source, "rangeTotal")
        if total is None and range_total is None:
            raise ValueError(f"{source} response has no usable pagination counters")
        for label, count in (("total", total), ("rangeTotal", range_total)):
            if count is not None and len(records) > count:
                raise ValueError(f"{source} response has inconsistent {label} metadata")

    validated: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"{source}[{index}] is not an object")
        _validate_record(source, record, index)
        validated.append(record)

    return validated, total, range_total


async def run_smoke(address: str, days: int, limit: int) -> dict[str, Any]:
    settings = Settings()
    if limit > min(settings.max_page_size, 50):
        raise ValueError("limit must not exceed the configured maximum or TronScan's limit of 50")

    end = datetime.now(UTC)
    start = end - timedelta(days=days)
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)

    report: dict[str, Any] = {
        "checked_at": end.isoformat(),
        "window_days": days,
        "results": {},
    }
    async with httpx.AsyncClient(
        base_url=settings.api_base_url,
        timeout=settings.request_timeout_seconds,
    ) as http_client:
        client = TronScanClient(settings, http_client)
        pages = (
            (
                "transactions",
                await client.get_transactions(
                    address, limit, 0, start_timestamp=start_ms, end_timestamp=end_ms
                ),
                "data",
            ),
            (
                "trx_trc10",
                await client.get_transfers(address, limit, 0, start_ms, end_ms),
                "data",
            ),
            (
                "trc20_trc721",
                await client.get_token_transfers(address, limit, 0, start_ms, end_ms),
                "token_transfers",
            ),
            (
                "trc1155",
                await client.get_trc1155_transfers(address, limit, 0, start_ms, end_ms),
                "token_transfers",
            ),
            (
                "internal",
                await client.get_internal_transactions(address, limit, 0, start_ms, end_ms),
                "data",
            ),
        )

        first_transaction_hash: str | None = None
        for source, payload, records_key in pages:
            records, total, range_total = _validate_page(source, payload, records_key)
            report["results"][source] = {
                "records_returned": len(records),
                "total": total,
                "range_total": range_total,
                "sample_validated": bool(records),
            }
            if source == "transactions" and records:
                first_transaction_hash = str(records[0]["hash"])

        if first_transaction_hash is not None:
            details = await client.get_transaction_info(first_transaction_hash)
            report["results"]["transaction_details"] = {
                "hash_matches": details.get("hash") == first_transaction_hash,
            }

    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Check live TronScan API response contracts without writing to the database."
    )
    parser.add_argument("address", help="Public TRON Base58Check address to inspect")
    parser.add_argument("--days", type=int, default=30, help="Look-back window (1-365 days)")
    parser.add_argument("--limit", type=int, default=5, help="Page sample size (1-50)")
    args = parser.parse_args()

    if not 1 <= args.days <= 365:
        parser.error("--days must be between 1 and 365")
    if not 1 <= args.limit <= 50:
        parser.error("--limit must be between 1 and 50")
    try:
        validate_tron_address(args.address)
        report = asyncio.run(run_smoke(args.address, args.days, args.limit))
    except Exception as exc:
        parser.exit(1, f"Smoke check failed: {exc}\n")

    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
