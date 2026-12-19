"""Persist concise health and progress metadata for individual wallet sources."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import Wallet


def record_source_sync_status(
    session: Session,
    address: str,
    source: str,
    state: str,
    *,
    from_timestamp: int | None = None,
    to_timestamp: int | None = None,
    fetched: int | None = None,
    normalized: int | None = None,
    inserted: int | None = None,
    error: Exception | None = None,
) -> None:
    """Store the most recent attempt while preserving the previous successful run."""
    wallet = session.get(Wallet, address)
    if wallet is None:
        wallet = Wallet(address=address, is_active=True)
        session.add(wallet)
        session.flush()

    statuses: dict[str, Any] = dict(wallet.source_sync_status or {})
    previous = statuses.get(source)
    entry = dict(previous) if isinstance(previous, dict) else {}
    now = datetime.now(UTC).isoformat()
    entry.update({"state": state, "last_attempt_at": now})

    if from_timestamp is not None:
        entry["from_timestamp"] = from_timestamp
    if to_timestamp is not None:
        entry["to_timestamp"] = to_timestamp

    if state == "running":
        entry.update({"fetched": None, "normalized": None, "inserted": None})
    elif state == "success":
        successful_fetched = fetched or 0
        successful_normalized = normalized if normalized is not None else successful_fetched
        successful_inserted = inserted or 0
        entry.update(
            {
                "last_success_at": now,
                "last_success_fetched": successful_fetched,
                "last_success_normalized": successful_normalized,
                "last_success_inserted": successful_inserted,
                "last_success_from_timestamp": from_timestamp,
                "last_success_to_timestamp": to_timestamp,
                "fetched": successful_fetched,
                "normalized": successful_normalized,
                "inserted": successful_inserted,
            }
        )
        entry.pop("last_error_type", None)
    elif state == "failed":
        entry.update({"fetched": None, "normalized": None, "inserted": None})
        entry["last_error_type"] = type(error).__name__ if error is not None else "UnknownError"

    statuses[source] = entry
    wallet.source_sync_status = statuses
    session.commit()
