import logging
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.repository import mark_contract_events_synced, save_contract_events, track_wallet
from app.sync_status import record_source_sync_status
from app.trongrid import TronGridClient, TronGridError

SOURCE = "trongrid_trc20"
logger = logging.getLogger(__name__)


def _required_string(record: dict[str, Any], key: str, index: int) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"TronGrid event at index {index} has no valid {key}")
    return value.strip()


def _required_timestamp(record: dict[str, Any], index: int) -> datetime:
    value = record.get("block_timestamp")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"TronGrid event at index {index} has no valid block_timestamp")
    try:
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError(f"TronGrid event at index {index} has invalid block_timestamp") from exc


def _optional_decimals(token_info: dict[str, Any]) -> int | None:
    value = token_info.get("decimals")
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _optional_raw_value(record: dict[str, Any], event_type: str, index: int) -> str | None:
    value = record.get("value")
    if value is None and event_type != "Approval":
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"TronGrid event at index {index} has no valid value")
    raw_value = str(value)
    try:
        amount = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"TronGrid event at index {index} has no valid value") from exc
    if amount < 0:
        raise ValueError(f"TronGrid event at index {index} has no valid value")
    return raw_value


def _normalize_event(
    record: dict[str, Any],
    index: int,
    occurrence_counts: dict[str, int],
) -> dict[str, object] | None:
    event_type = _required_string(record, "type", index)
    if event_type == "Transfer":
        return None
    if record.get("success") is False:
        return None

    tx_hash = _required_string(record, "transaction_id", index)
    timestamp = _required_timestamp(record, index)
    from_address = _required_string(record, "from", index)
    to_address = _required_string(record, "to", index)
    token_info = record.get("token_info")
    if not isinstance(token_info, dict):
        raise ValueError(f"TronGrid event at index {index} has no valid token_info")
    contract_address = _required_string(token_info, "address", index)
    token_symbol = token_info.get("symbol")
    token_name = token_info.get("name")
    if token_symbol is not None and not isinstance(token_symbol, str):
        raise ValueError(f"TronGrid event at index {index} has invalid token symbol")
    if token_name is not None and not isinstance(token_name, str):
        raise ValueError(f"TronGrid event at index {index} has invalid token name")
    value_raw = _optional_raw_value(record, event_type, index)

    provider_event_id: str | None = None
    for key in ("event_index", "eventIndex", "log_index", "logIndex", "event_id", "id"):
        candidate = record.get(key)
        if isinstance(candidate, (str, int)) and not isinstance(candidate, bool):
            provider_event_id = str(candidate)
            break
    if provider_event_id is not None:
        event_identity = f"{tx_hash}|{contract_address}|{provider_event_id}"
        event_key = sha256(f"{SOURCE}|{event_identity}".encode()).hexdigest()
    else:
        identity = "|".join(
            (
                tx_hash,
                event_type,
                contract_address,
                timestamp.isoformat(),
                from_address,
                to_address,
                value_raw or "",
            )
        )
        base_key = sha256(f"{SOURCE}|{identity}".encode()).hexdigest()
        occurrence = occurrence_counts.get(base_key, 0)
        occurrence_counts[base_key] = occurrence + 1
        event_key = sha256(f"{base_key}|occurrence:{occurrence}".encode()).hexdigest()

    return {
        "source": SOURCE,
        "event_key": event_key,
        "event_type": event_type,
        "tx_hash": tx_hash,
        "block_timestamp": timestamp,
        "from_address": from_address,
        "to_address": to_address,
        "contract_address": contract_address,
        "token_symbol": token_symbol,
        "token_name": token_name,
        "decimals": _optional_decimals(token_info),
        "value_raw": value_raw,
        "raw_data": record,
    }


async def sync_wallet_contract_events(
    session: Session,
    client: TronGridClient,
    settings: Settings,
    address: str,
    from_date: datetime,
    to_date: datetime,
) -> tuple[int, int]:
    if from_date.tzinfo is None or to_date.tzinfo is None:
        raise ValueError("contract event sync dates must be timezone-aware")
    if from_date > to_date:
        raise ValueError("contract event sync start must precede end")
    if to_date.astimezone(UTC) > datetime.now(UTC):
        raise ValueError("contract event sync end must not be in the future")
    if settings.trongrid_api_key is None or not settings.trongrid_api_key.get_secret_value():
        raise TronGridError("TronGrid API key is not configured")

    track_wallet(session, address)
    min_timestamp = int(from_date.timestamp() * 1000)
    max_timestamp = int(to_date.timestamp() * 1000)
    record_source_sync_status(
        session,
        address,
        "contract_events",
        "running",
        from_timestamp=min_timestamp,
        to_timestamp=max_timestamp,
    )
    try:
        fingerprint: str | None = None
        seen_fingerprints: set[str] = set()
        occurrence_counts: dict[str, int] = {}
        fetched = 0
        provider_records = 0
        inserted = 0

        for page_number in range(settings.max_sync_pages):
            page = await client.get_trc20_account_events(
                address,
                settings.trongrid_page_size,
                min_timestamp,
                max_timestamp,
                fingerprint,
            )
            records = page["data"]
            if len(records) > settings.trongrid_page_size:
                raise TronGridError("TronGrid returned more records than the requested page size")

            provider_records += len(records)
            normalized: list[dict[str, object]] = []
            for index, item in enumerate(records):
                if not isinstance(item, dict):
                    raise ValueError(f"TronGrid event at index {index} is not an object")
                event = _normalize_event(item, index, occurrence_counts)
                if event is not None:
                    normalized.append(event)

            fetched += len(normalized)
            inserted += save_contract_events(session, address, normalized)

            meta = page["meta"]
            next_fingerprint = meta.get("fingerprint")
            if next_fingerprint is None:
                break
            if not isinstance(next_fingerprint, str) or not next_fingerprint.strip():
                raise TronGridError("TronGrid returned invalid pagination fingerprint")
            if next_fingerprint in seen_fingerprints or next_fingerprint == fingerprint:
                raise TronGridError("TronGrid repeated a pagination fingerprint")
            seen_fingerprints.add(next_fingerprint)
            if page_number == settings.max_sync_pages - 1:
                raise RuntimeError("TronGrid contract event synchronization page limit reached")
            fingerprint = next_fingerprint
        else:
            raise RuntimeError("TronGrid contract event synchronization page limit reached")

        mark_contract_events_synced(session, address, to_date)
        logger.info(
            "contract_event_sync_complete address=%s fetched=%s inserted=%s",
            address,
            fetched,
            inserted,
        )
        record_source_sync_status(
            session,
            address,
            "contract_events",
            "success",
            from_timestamp=min_timestamp,
            to_timestamp=max_timestamp,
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
            "contract_events",
            "failed",
            from_timestamp=min_timestamp,
            to_timestamp=max_timestamp,
            error=exc,
        )
        raise
