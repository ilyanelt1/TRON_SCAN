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

    track_wallet(session, address)
    record_source_sync_status(
        session,
        address,
        "transactions",
        "running",
        from_timestamp=int(from_date.timestamp() * 1000),
        to_timestamp=int(to_date.timestamp() * 1000),
    )
    try:
        fetched = 0
        provider_records = 0
        inserted = 0
        offset = 0
        page_count_limit = min(
            settings.max_sync_pages,
            (PROVIDER_MAX_OFFSET + page_size - 1) // page_size,
        )

        for _ in range(page_count_limit):
            page = await client.get_transactions(
                address=address,
                limit=page_size,
                start=offset,
                start_timestamp=int(from_date.timestamp() * 1000),
                end_timestamp=int(to_date.timestamp() * 1000),
            )
            records = page.get("data", [])
            if not isinstance(records, list):
                raise ValueError("TronScan returned an invalid transaction page")

            normalized = _validate_records(records)
            if page.get("totalHitsAccurate") is False:
                range_total = None
                reported_total = None
            else:
                range_total = _optional_count(page.get("rangeTotal"), "rangeTotal")
                total = _optional_count(page.get("total"), "total")
                reported_total = range_total if range_total is not None else total

            if range_total is None and reported_total == PROVIDER_MAX_OFFSET:
                raise RuntimeError(
                    "TronScan total reached its 10,000-record cap; "
                    "split the requested time range to verify completeness"
                )

            fetched += len(normalized)
            provider_records += len(records)
            inserted += save_transactions(session, address, normalized)

            page_record_count = len(records)
            next_offset = offset + page_record_count
            if isinstance(range_total, int) and range_total > PROVIDER_MAX_OFFSET:
                raise RuntimeError(
                    "TronScan result exceeds its 10,000-record offset window; "
                    "split the requested time range into smaller intervals"
                )

            if page_record_count < page_size:
                if reported_total is not None and next_offset != reported_total:
                    raise RuntimeError(
                        "transactions pagination ended early: provider reported "
                        f"{reported_total} records but returned {next_offset}"
                    )
                break

            if isinstance(reported_total, int) and next_offset >= reported_total:
                break

            if next_offset >= PROVIDER_MAX_OFFSET:
                raise RuntimeError(
                    "TronScan pagination reached its 10,000-record offset limit; "
                    "split the requested time range"
                )
            offset = next_offset
        else:
            raise RuntimeError("sync page limit reached; narrow the requested time range")

        mark_wallet_synced(session, address, to_date)
        record_source_sync_status(
            session,
            address,
            "transactions",
            "success",
            from_timestamp=int(from_date.timestamp() * 1000),
            to_timestamp=int(to_date.timestamp() * 1000),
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
            from_timestamp=int(from_date.timestamp() * 1000),
            to_timestamp=int(to_date.timestamp() * 1000),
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
