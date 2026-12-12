from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.config import Settings
from app.repository import mark_wallet_synced, save_transactions, track_wallet
from app.tronscan import TronScanClient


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

    track_wallet(session, address)
    fetched = 0
    inserted = 0
    offset = 0

    page_count_limit = min(
        settings.max_sync_pages,
        (10_000 + page_size - 1) // page_size,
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
        normalized = [record for record in records if isinstance(record, dict)]
        fetched += len(normalized)
        inserted += save_transactions(session, address, normalized)
        reported_total = page.get("total")
        if len(normalized) < page_size:
            break
        if isinstance(reported_total, int) and offset + len(normalized) >= reported_total:
            break
        offset += len(normalized)
    else:
        raise RuntimeError("sync page limit reached; narrow the requested time range")

    mark_wallet_synced(session, address, to_date)
    return fetched, inserted


def default_sync_window(
    last_synced_at: datetime | None,
    lookback_days: int,
) -> tuple[datetime, datetime]:
    now = datetime.now(UTC)
    if last_synced_at is None:
        start = now - timedelta(days=lookback_days)
    else:
        if last_synced_at.tzinfo is None:
            last_synced_at = last_synced_at.replace(tzinfo=timezone.utc)
        start = last_synced_at - timedelta(minutes=5)
    return start, now
