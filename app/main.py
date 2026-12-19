import csv
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path as FilePath
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Path, Query
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Wallet

from app.config import get_settings
from app.contract_event_sync import sync_wallet_contract_events
from app.database import get_db
from app.repository import (
    get_transaction,
    list_wallets,
    query_contract_events,
    query_transactions,
    query_transfers,
    query_wallet_analytics,
    save_transaction_details,
    track_wallet,
)
from app.schemas import (
    ContractEventListResponse,
    ContractEventResponse,
    SyncRequest,
    SyncResponse,
    TransactionDetailResponse,
    TransactionListResponse,
    TransactionResponse,
    TransferListResponse,
    TransferResponse,
    WalletAnalyticsResponse,
    WalletTrackResponse,
)
from app.sync import sync_wallet
from app.sync_lock import SyncAlreadyRunning, wallet_sync_lock
from app.transaction_activity import describe_transaction
from app.transfer_sync import sync_wallet_transfers
from app.trongrid import TronGridClient, TronGridError
from app.tronscan import TronScanClient, TronScanError
from app.validation import validate_tron_address

app = FastAPI(
    title="TRON_SCAN API",
    description="Read-only TRON wallet transaction collection and time-range analytics.",
    version="0.2.0",
)

WalletAddress = Annotated[str, Path(pattern=r"^T[1-9A-HJ-NP-Za-km-z]{33}$")]
TransactionHash = Annotated[str, Path(pattern=r"^[a-fA-F0-9]{64}$")]


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
def dashboard() -> HTMLResponse:
    dashboard_path = FilePath(__file__).parent / "static" / "dashboard.html"
    return HTMLResponse(dashboard_path.read_text(encoding="utf-8"))


@app.get(
    "/api/v1/wallets/{address}/analytics",
    response_model=WalletAnalyticsResponse,
    tags=["analytics"],
)
def wallet_analytics(
    address: WalletAddress,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    session: Session = Depends(get_db),
) -> WalletAnalyticsResponse:
    now = datetime.now(UTC)
    if from_date is not None and from_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="from_date must include a timezone")
    if to_date is not None and to_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="to_date must include a timezone")

    start = from_date.astimezone(UTC) if from_date is not None else now - timedelta(days=30)
    end = to_date.astimezone(UTC) if to_date is not None else now
    if start > end:
        raise HTTPException(status_code=422, detail="from_date must not be later than to_date")
    if end > now:
        raise HTTPException(status_code=422, detail="to_date must not be in the future")

    validate_tron_address(address)
    analytics = query_wallet_analytics(session, address, start, end)
    return WalletAnalyticsResponse.model_validate(analytics)


def _csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        text_value = "true" if value else "false"
    elif isinstance(value, (dict, list)):
        text_value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        text_value = str(value)
    if text_value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text_value
    return text_value


@app.get(
    "/api/v1/wallets/{address}/export.csv",
    response_class=Response,
    tags=["exports"],
)
def export_wallet_csv(
    address: WalletAddress,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    session: Session = Depends(get_db),
) -> Response:
    if from_date is not None and from_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="from_date must include a timezone")
    if to_date is not None and to_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="to_date must include a timezone")
    if from_date is not None:
        from_date = from_date.astimezone(UTC)
    if to_date is not None:
        to_date = to_date.astimezone(UTC)
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status_code=422, detail="from_date must not be later than to_date")

    validate_tron_address(address)

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    headers = [
            "record_type",
            "timestamp_utc",
            "source",
            "asset_type",
            "token_symbol",
            "token_name",
            "contract_address",
            "token_id",
            "decimals",
            "direction",
            "from_address",
            "to_address",
            "amount_raw",
            "event_type",
            "contract_type",
            "contract_type_name",
            "activity_category",
            "method_name",
            "execution_status",
            "is_confirmed",
            "is_reverted",
            "operation_summary",
            "tx_hash",
            "validation_status",
            "status_source",
            "source_status",
            "source_fetched",
            "source_normalized",
            "source_inserted",
            "source_from_timestamp",
            "source_to_timestamp",
            "last_attempt_at",
            "last_success_at",
            "last_success_fetched",
            "last_success_normalized",
            "last_success_inserted",
            "last_success_from_timestamp",
            "last_success_to_timestamp",
            "last_error_type",
            "operation_amount_raw",
            "operation_amount_unit",
            "operation_resource",
            "operation_owner_address",
            "operation_receiver_address",
            "operation_token_id",
            "operation_lock",
            "operation_lock_period_blocks",
        ]
    writer.writerow(headers)

    def write_record(*values: object, **extra: object) -> None:
        row = {field: value for field, value in zip(headers, values, strict=False)}
        row.update(extra)
        writer.writerow([_csv_cell(row.get(field)) for field in headers])

    wallet = session.get(Wallet, address)
    if wallet is None:
        raise HTTPException(status_code=404, detail="Wallet is not tracked")

    page_size = 1000
    offset = 0
    while True:
        transactions, total = query_transactions(
            session,
            address,
            page_size,
            offset,
            from_date,
            to_date,
        )
        for transaction in transactions:
            activity = describe_transaction(transaction.raw_data, transaction.details_data)
            contract_type = activity.get("contract_type")
            is_value_transfer = contract_type in (1, 2)
            direction = (
                "self"
                if is_value_transfer
                and transaction.from_address == address
                and transaction.to_address == address
                else "out"
                if is_value_transfer and transaction.from_address == address
                else "in"
                if is_value_transfer and transaction.to_address == address
                else "operation"
                if activity.get("activity_category") == "staking"
                else "interaction"
            )
            operation_details = activity.get("operation_details")
            if not isinstance(operation_details, dict):
                operation_details = {}
            operation_summary = (
                activity.get("operation_summary")
                or activity.get("method_name")
                or activity.get("contract_type_name")
            )
            status = (
                "REVERT"
                if activity.get("is_reverted") is True
                else "UNCONFIRMED"
                if activity.get("is_confirmed") is False
                else activity.get("execution_status")
            )
            write_record(
                "on_chain_transaction",
                transaction.block_timestamp.isoformat(),
                "tronscan",
                "",
                "",
                "",
                activity.get("contract_address"),
                "",
                "",
                direction,
                transaction.from_address,
                transaction.to_address,
                transaction.amount,
                "",
                activity.get("contract_type"),
                activity.get("contract_type_name"),
                activity.get("activity_category"),
                activity.get("method_name"),
                status,
                activity.get("is_confirmed"),
                activity.get("is_reverted"),
                operation_summary,
                transaction.tx_hash,
                operation_amount_raw=(
                    operation_details.get("amount_raw")
                    or (transaction.amount if is_value_transfer else None)
                ),
                operation_amount_unit=(
                    operation_details.get("amount_unit")
                    or (
                        "SUN"
                        if contract_type == 1
                        else "raw_token_units"
                        if contract_type == 2
                        else None
                    )
                ),
                operation_resource=operation_details.get("resource"),
                operation_owner_address=operation_details.get("owner_address"),
                operation_receiver_address=(
                    operation_details.get("receiver_address")
                    or transaction.to_address
                    if activity.get("activity_category") == "staking"
                    else operation_details.get("receiver_address")
                ),
                operation_token_id=operation_details.get("token_id"),
                operation_lock=operation_details.get("lock"),
                operation_lock_period_blocks=operation_details.get("lock_period_blocks"),
            )
        offset += len(transactions)
        if not transactions or offset >= total:
            break

    offset = 0
    while True:
        transfers, total = query_transfers(
            session,
            address,
            page_size,
            offset,
            from_date,
            to_date,
            None,
            None,
        )
        for transfer in transfers:
            direction = (
                "self"
                if transfer.from_address == address and transfer.to_address == address
                else "in"
                if transfer.to_address == address
                else "out"
                if transfer.from_address == address
                else "other"
            )
            raw_status = transfer.raw_data

            def status_flag(key: str) -> bool | None:
                value = raw_status.get(key)
                if isinstance(value, bool):
                    return value
                if isinstance(value, int) and value in (0, 1):
                    return bool(value)
                return None

            execution_status = next(
                (
                    raw_status.get(key)
                    for key in ("finalResult", "contractRet", "contract_ret", "result")
                    if isinstance(raw_status.get(key), str) and raw_status.get(key)
                ),
                None,
            )
            is_reverted = status_flag("revert")
            if execution_status is None and is_reverted is True:
                execution_status = "REVERT"
            is_confirmed = status_flag("confirmed")
            has_provider_status = any(
                key in raw_status
                for key in (
                    "confirmed",
                    "revert",
                    "finalResult",
                    "contractRet",
                    "contract_ret",
                    "result",
                )
            )
            write_record(
                "transfer",
                transfer.block_timestamp.isoformat(),
                transfer.source,
                transfer.asset_type,
                transfer.token_symbol,
                transfer.token_name,
                transfer.contract_address,
                transfer.token_id,
                transfer.decimals,
                direction,
                transfer.from_address,
                transfer.to_address,
                transfer.amount_raw,
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                transfer.tx_hash,
                validation_status="accepted_by_importer",
                status_source=(
                    "provider_response"
                    if has_provider_status
                    else "confirm=0 query and importer validation"
                ),
                execution_status=execution_status,
                is_confirmed=is_confirmed,
                is_reverted=is_reverted,
            )
        offset += len(transfers)
        if not transfers or offset >= total:
            break

    offset = 0
    while True:
        events, total = query_contract_events(
            session,
            address,
            page_size,
            offset,
            from_date,
            to_date,
            None,
        )
        for event in events:
            direction = (
                "authorization"
                if event.event_type == "Approval"
                else "interaction"
            )
            write_record(
                "contract_event",
                event.block_timestamp.isoformat(),
                event.source,
                "",
                event.token_symbol,
                event.token_name,
                event.contract_address,
                "",
                event.decimals,
                direction,
                event.from_address,
                event.to_address,
                event.value_raw,
                event.event_type,
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                event.tx_hash,
                validation_status="accepted_by_event_importer",
                status_source="trongrid_event",
            )
        offset += len(events)
        if not events or offset >= total:
            break

    source_statuses = dict(wallet.source_sync_status or {})
    settings = get_settings()
    for source in (
        "transactions",
        "trx_trc10",
        "trc20_trc721",
        "trc1155",
        "internal",
        "contract_events",
    ):
        metadata_value = source_statuses.get(source)
        metadata: dict[str, Any] = (
            dict(metadata_value) if isinstance(metadata_value, dict) else {"state": "not_recorded"}
        )
        if source == "contract_events" and (
            settings.trongrid_api_key is None
            or not settings.trongrid_api_key.get_secret_value()
        ):
            metadata.update(
                {
                    "state": "disabled_missing_api_key",
                    "fetched": None,
                    "normalized": None,
                    "inserted": None,
                }
            )
        write_record(
            "sync_status",
            source=source,
            source_status=metadata.get("state"),
            source_fetched=metadata.get("fetched"),
            source_normalized=metadata.get("normalized"),
            source_inserted=metadata.get("inserted"),
            source_from_timestamp=(
                datetime.fromtimestamp(metadata["from_timestamp"] / 1000, tz=UTC).isoformat()
                if isinstance(metadata.get("from_timestamp"), (int, float))
                else None
            ),
            source_to_timestamp=(
                datetime.fromtimestamp(metadata["to_timestamp"] / 1000, tz=UTC).isoformat()
                if isinstance(metadata.get("to_timestamp"), (int, float))
                else None
            ),
            last_attempt_at=metadata.get("last_attempt_at"),
            last_success_at=metadata.get("last_success_at"),
            last_success_fetched=metadata.get("last_success_fetched"),
            last_success_normalized=metadata.get("last_success_normalized"),
            last_success_inserted=metadata.get("last_success_inserted"),
            last_success_from_timestamp=(
                datetime.fromtimestamp(
                    metadata["last_success_from_timestamp"] / 1000,
                    tz=UTC,
                ).isoformat()
                if isinstance(metadata.get("last_success_from_timestamp"), (int, float))
                else None
            ),
            last_success_to_timestamp=(
                datetime.fromtimestamp(
                    metadata["last_success_to_timestamp"] / 1000,
                    tz=UTC,
                ).isoformat()
                if isinstance(metadata.get("last_success_to_timestamp"), (int, float))
                else None
            ),
            last_error_type=metadata.get("last_error_type"),
            validation_status="source_checkpoint",
        )

    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="tronscan-{address}.csv"'},
    )


@app.get("/health/live", tags=["health"])
async def health_live() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready", tags=["health"])
async def health_ready(session: Session = Depends(get_db)) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ready", "database": "connected"}


@app.post("/api/v1/wallets/{address}/track", response_model=WalletTrackResponse, tags=["wallets"])
def add_wallet(address: WalletAddress, session: Session = Depends(get_db)) -> WalletTrackResponse:
    validate_tron_address(address)
    wallet = track_wallet(session, address)
    return WalletTrackResponse.model_validate(wallet)


@app.get("/api/v1/wallets", response_model=list[WalletTrackResponse], tags=["wallets"])
def wallets(session: Session = Depends(get_db)) -> list[WalletTrackResponse]:
    return [WalletTrackResponse.model_validate(wallet) for wallet in list_wallets(session)]


@app.get(
    "/api/v1/wallets/{address}/sync-status",
    tags=["wallets"],
)
def wallet_sync_status(
    address: WalletAddress,
    session: Session = Depends(get_db),
) -> dict[str, object]:
    validate_tron_address(address)
    wallet = session.get(Wallet, address)
    if wallet is None:
        raise HTTPException(status_code=404, detail="Wallet is not tracked")

    settings = get_settings()
    sources = dict(wallet.source_sync_status or {})
    for source in (
        "transactions",
        "trx_trc10",
        "trc20_trc721",
        "trc1155",
        "internal",
        "contract_events",
    ):
        if source == "contract_events" and (
            settings.trongrid_api_key is None
            or not settings.trongrid_api_key.get_secret_value()
        ):
            previous = sources.get(source)
            sources[source] = (
                {
                    **previous,
                    "state": "disabled_missing_api_key",
                    "fetched": None,
                    "normalized": None,
                    "inserted": None,
                }
                if isinstance(previous, dict)
                else {"state": "disabled_missing_api_key"}
            )
        elif source not in sources:
            sources[source] = {"state": "not_recorded"}

    return {
        "address": address,
        "checkpoints": {
            "transactions": wallet.last_synced_at.isoformat()
            if wallet.last_synced_at is not None
            else None,
            "transfers": wallet.transfers_synced_at.isoformat()
            if wallet.transfers_synced_at is not None
            else None,
            "contract_events": wallet.contract_events_synced_at.isoformat()
            if wallet.contract_events_synced_at is not None
            else None,
        },
        "sources": sources,
    }


@app.get(
    "/api/v1/wallets/{address}/transactions",
    response_model=TransactionListResponse,
    tags=["transactions"],
)
def wallet_transactions(
    address: WalletAddress,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    session: Session = Depends(get_db),
) -> TransactionListResponse:
    if from_date is not None and from_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="from_date must include a timezone")
    if to_date is not None and to_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="to_date must include a timezone")
    if from_date is not None:
        from_date = from_date.astimezone(UTC)
    if to_date is not None:
        to_date = to_date.astimezone(UTC)
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status_code=422, detail="from_date must not be later than to_date")

    validate_tron_address(address)
    settings = get_settings()
    if limit > settings.max_page_size:
        raise HTTPException(
            status_code=422,
            detail="Requested page size exceeds configured maximum",
        )

    records, total = query_transactions(session, address, limit, offset, from_date, to_date)
    return TransactionListResponse(
        address=address,
        total=total,
        limit=limit,
        offset=offset,
        from_date=from_date,
        to_date=to_date,
        transactions=[
            TransactionResponse.model_validate(
                {
                    **TransactionResponse.model_validate(record).model_dump(),
                    **describe_transaction(record.raw_data, record.details_data),
                }
            )
            for record in records
        ],
    )


@app.post(
    "/api/v1/wallets/{address}/sync",
    response_model=SyncResponse,
    tags=["transactions"],
)
async def synchronize_wallet(
    address: WalletAddress,
    request: SyncRequest,
    session: Session = Depends(get_db),
) -> SyncResponse:
    validate_tron_address(address)
    settings = get_settings()
    end = request.to_date or datetime.now(UTC)
    start = request.from_date or end - timedelta(days=settings.initial_sync_lookback_days)
    if start > end:
        raise HTTPException(status_code=422, detail="from_date must not be later than to_date")
    if end > datetime.now(UTC):
        raise HTTPException(status_code=422, detail="to_date must not be in the future")

    contract_events_enabled = settings.trongrid_api_key is not None and bool(
        settings.trongrid_api_key.get_secret_value()
    )
    contract_events_fetched = 0
    contract_events_inserted = 0

    try:
        with wallet_sync_lock(session.get_bind(), address):
            async with httpx.AsyncClient(
                base_url=settings.api_base_url,
                timeout=settings.request_timeout_seconds,
            ) as http_client:
                client = TronScanClient(settings, http_client)
                fetched, inserted = await sync_wallet(
                    session,
                    client,
                    settings,
                    address,
                    start,
                    end,
                    min(request.page_size, settings.max_page_size),
                )
                transfer_fetched, transfer_inserted = await sync_wallet_transfers(
                    session,
                    client,
                    settings,
                    address,
                    start,
                    end,
                    min(request.page_size, settings.max_page_size),
                )
            if contract_events_enabled:
                async with httpx.AsyncClient(
                    base_url=settings.trongrid_api_base_url,
                    timeout=settings.request_timeout_seconds,
                ) as trongrid_http_client:
                    (
                        contract_events_fetched,
                        contract_events_inserted,
                    ) = await sync_wallet_contract_events(
                        session,
                        TronGridClient(settings, trongrid_http_client),
                        settings,
                        address,
                        start,
                        end,
                    )
    except SyncAlreadyRunning as exc:
        raise HTTPException(
            status_code=409,
            detail="Wallet synchronization is already running",
        ) from exc
    except (TronGridError, TronScanError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Wallet synchronization failed") from exc

    return SyncResponse(
        address=address,
        fetched=fetched,
        inserted=inserted,
        transfer_fetched=transfer_fetched,
        transfer_inserted=transfer_inserted,
        contract_events_enabled=contract_events_enabled,
        contract_events_fetched=contract_events_fetched,
        contract_events_inserted=contract_events_inserted,
        from_date=start,
        to_date=end,
    )


@app.get(
    "/api/v1/wallets/{address}/contract-events",
    response_model=ContractEventListResponse,
    tags=["contract events"],
)
def wallet_contract_events(
    address: WalletAddress,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    event_type: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    session: Session = Depends(get_db),
) -> ContractEventListResponse:
    if from_date is not None and from_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="from_date must include a timezone")
    if to_date is not None and to_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="to_date must include a timezone")
    if from_date is not None:
        from_date = from_date.astimezone(UTC)
    if to_date is not None:
        to_date = to_date.astimezone(UTC)
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status_code=422, detail="from_date must not be later than to_date")

    validate_tron_address(address)
    settings = get_settings()
    if limit > settings.max_page_size:
        raise HTTPException(
            status_code=422,
            detail="Requested page size exceeds configured maximum",
        )

    records, total = query_contract_events(
        session,
        address,
        limit,
        offset,
        from_date,
        to_date,
        event_type,
    )
    enabled = settings.trongrid_api_key is not None and bool(
        settings.trongrid_api_key.get_secret_value()
    )
    return ContractEventListResponse(
        address=address,
        enabled=enabled,
        total=total,
        limit=limit,
        offset=offset,
        event_type=event_type,
        from_date=from_date,
        to_date=to_date,
        events=[ContractEventResponse.model_validate(record) for record in records],
    )


@app.get(
    "/api/v1/wallets/{address}/transactions/{tx_hash}/details",
    response_model=TransactionDetailResponse,
    tags=["transactions"],
)
async def transaction_details(
    address: WalletAddress,
    tx_hash: TransactionHash,
    session: Session = Depends(get_db),
) -> TransactionDetailResponse:
    validate_tron_address(address)
    transaction = get_transaction(session, address, tx_hash)
    if transaction is None:
        raise HTTPException(status_code=404, detail="Transaction is not stored for this wallet")

    if transaction.details_data is None:
        settings = get_settings()
        async with httpx.AsyncClient(
            base_url=settings.api_base_url,
            timeout=settings.request_timeout_seconds,
        ) as http_client:
            try:
                details = await TronScanClient(settings, http_client).get_transaction_info(tx_hash)
            except TronScanError as exc:
                raise HTTPException(
                    status_code=502,
                    detail="Transaction detail lookup failed",
                ) from exc
        save_transaction_details(session, transaction, details)
    else:
        details = transaction.details_data

    return TransactionDetailResponse(tx_hash=tx_hash, details=details)


@app.get(
    "/api/v1/wallets/{address}/transfers",
    response_model=TransferListResponse,
    tags=["transfers"],
)
def wallet_transfers(
    address: WalletAddress,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    asset_type: Annotated[
        str | None,
        Query(pattern=r"^(trx|trc10|trc20|trc721|trc1155)$"),
    ] = None,
    source: Annotated[
        str | None,
        Query(pattern=r"^(ordinary|internal|other|trx_trc10|trc20_trc721|trc1155)$"),
    ] = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    session: Session = Depends(get_db),
) -> TransferListResponse:
    if from_date is not None and from_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="from_date must include a timezone")
    if to_date is not None and to_date.tzinfo is None:
        raise HTTPException(status_code=422, detail="to_date must include a timezone")
    if from_date is not None:
        from_date = from_date.astimezone(UTC)
    if to_date is not None:
        to_date = to_date.astimezone(UTC)
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status_code=422, detail="from_date must not be later than to_date")

    validate_tron_address(address)
    settings = get_settings()
    if limit > settings.max_page_size:
        raise HTTPException(
            status_code=422,
            detail="Requested page size exceeds configured maximum",
        )

    records, total = query_transfers(
        session,
        address,
        limit,
        offset,
        from_date,
        to_date,
        asset_type,
        source,
    )
    return TransferListResponse(
        address=address,
        total=total,
        limit=limit,
        offset=offset,
        asset_type=asset_type,
        source=source,
        from_date=from_date,
        to_date=to_date,
        transfers=[TransferResponse.model_validate(record) for record in records],
    )
