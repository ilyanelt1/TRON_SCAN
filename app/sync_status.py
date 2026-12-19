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

    if state == "success":
        entry.update(
            {
                "last_success_at": now,
                "fetched": fetched or 0,
                "normalized": normalized if normalized is not None else fetched or 0,
                "inserted": inserted or 0,
            }
        )
        entry.pop("last_error_type", None)
    elif state == "failed":
        entry["last_error_type"] = type(error).__name__ if error is not None else "UnknownError"

    statuses[source] = entry
    wallet.source_sync_status = statuses
    session.commit()
