from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.repository import mark_wallet_synced, save_transactions, track_wallet
from app.status import is_confirmed_successful
from app.sync_status import record_source_sync_status
from app.tronscan import TronScanClient

PROVIDER_MAX_OFFSET = 10_000
MAX_TRANSACTION_RANGE_SPLITS = 128


class _SplitTransactionRange(Exception):
    """Signal that a TronScan time range must be fetched in smaller pieces."""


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


def _reported_total(page: dict[str, Any]) -> int | None:
    if page.get("totalHitsAccurate") is False:
        return None
    range_total = _optional_count(page.get("rangeTotal"), "rangeTotal")
    total = _optional_count(page.get("total"), "total")
    return range_total if range_total is not None else total


def _validate_records(records: list[Any]) -> list[dict[str, object]]:
    normalized: list[dict[str, object]] = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"TronScan returned a malformed transaction at index {index}")
        if not is_confirmed_successful(record):
            continue
        tx_hash = record.get("hash")
        timestamp = record.get("timestamp")
        if not isinstance(tx_hash, str) or not tx_hash.strip():
            raise ValueError(f"TronScan transaction at index {index} has no valid hash")
        if (
            isinstance(timestamp, bool)
            or not isinstance(timestamp, (int, float))
            or not isfinite(timestamp)
            or timestamp <= 0
        ):
            raise ValueError(f"TronScan transaction at index {index} has no valid timestamp")
        try:
            datetime.fromtimestamp(timestamp / 1000, tz=UTC)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError(
                f"TronScan transaction at index {index} has an invalid timestamp"
            ) from exc
        normalized.append(record)
    return normalized


async def _fetch_transaction_range(
    client: TronScanClient,
    settings: Settings,
    address: str,
    start_timestamp: int,
    end_timestamp: int,
    page_size: int,
    split_budget: list[int],
) -> tuple[list[dict[str, object]], int]:
    """Fetch one verifiable time range, splitting it when TronScan pagination is unreliable."""
    page_count_limit = min(
        settings.max_sync_pages,
        PROVIDER_MAX_OFFSET // page_size,
    )
    records: list[Any] = []
    provider_records = 0
    offset = 0
    reported_total: int | None = None

    try:
        for page_number in range(page_count_limit):
            page = await client.get_transactions(
                address=address,
                limit=page_size,
                start=offset,
                start_timestamp=start_timestamp,
                end_timestamp=end_timestamp,
            )
            page_records = page.get("data", [])
            if not isinstance(page_records, list):
                raise ValueError("TronScan returned an invalid transaction page")

            if page_number == 0:
                reported_total = _reported_total(page)
                # TronScan caps offset pagination at 10,000. Treat a total at
                # the cap as potentially truncated and split it proactively.
                if reported_total is not None and reported_total >= PROVIDER_MAX_OFFSET:
                    raise _SplitTransactionRange

            elif page.get("totalHitsAccurate") is False:
                # The provider explicitly says its count is approximate.
                reported_total = None

            records.extend(page_records)
            provider_records += len(page_records)
            next_offset = offset + len(page_records)

            if len(page_records) < page_size:
                if reported_total is not None and next_offset < reported_total:
                    # Counts and returned rows sometimes disagree. Smaller time
                    # windows are more reliable than trusting the stale count.
                    raise _SplitTransactionRange
                break

            if reported_total is not None and next_offset >= reported_total:
                break

            if next_offset + page_size > PROVIDER_MAX_OFFSET:
                raise _SplitTransactionRange

            if page_number + 1 == page_count_limit:
                raise RuntimeError(
                    "sync page limit reached; narrow the requested time range"
                )

            offset = next_offset
        else:
            raise RuntimeError("sync page limit reached; narrow the requested time range")

    except _SplitTransactionRange:
        split_budget[0] += 1
        if split_budget[0] > MAX_TRANSACTION_RANGE_SPLITS:
            raise RuntimeError(
                "TronScan pagination stayed inconsistent after "
                f"{MAX_TRANSACTION_RANGE_SPLITS} time-range splits"
            ) from None
        if start_timestamp >= end_timestamp:
            raise RuntimeError(
                "TronScan pagination remained inconsistent in a 1 ms interval; "
                "the provider cannot expose this range completely with offset pagination"
            ) from None

        midpoint = (start_timestamp + end_timestamp) // 2
        left = await _fetch_transaction_range(
            client,
            settings,
            address,
            start_timestamp,
            midpoint,
            page_size,
            split_budget,
        )
        right = await _fetch_transaction_range(
            client,
            settings,
            address,
            midpoint + 1,
            end_timestamp,
            page_size,
            split_budget,
        )
        return left[0] + right[0], left[1] + right[1]

    return _validate_records(records), provider_records


async def sync_wallet(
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

    start_timestamp = int(from_date.timestamp() * 1000)
    end_timestamp = int(to_date.timestamp() * 1000)

    track_wallet(session, address)
    record_source_sync_status(
        session,
        address,
        "transactions",
        "running",
        from_timestamp=start_timestamp,
        to_timestamp=end_timestamp,
    )
    try:
        normalized, provider_records = await _fetch_transaction_range(
            client,
            settings,
            address,
            start_timestamp,
            end_timestamp,
            page_size,
            [0],
        )
        fetched = len(normalized)
        inserted = save_transactions(session, address, normalized)

        mark_wallet_synced(session, address, to_date)
        record_source_sync_status(
            session,
            address,
            "transactions",
            "success",
            from_timestamp=start_timestamp,
            to_timestamp=end_timestamp,
            fetched=provider_records,
            normalized=fetched,
            inserted=inserted,
        )
        return fetched, inserted
    except Exception as exc:
        session.rollback()
        record_source_sync_status(
            session,
            address,
            "transactions",
            "failed",
            from_timestamp=start_timestamp,
            to_timestamp=end_timestamp,
            error=exc,
        )
        raise


def default_sync_window(
    last_synced_at: datetime | None,
    lookback_days: int,
) -> tuple[datetime, datetime]:
    now = datetime.now(UTC)
    if last_synced_at is None:
        start = now - timedelta(days=lookback_days)
    else:
        if last_synced_at.tzinfo is None:
            last_synced_at = last_synced_at.replace(tzinfo=UTC)
        start = last_synced_at - timedelta(minutes=5)
    return start, now
