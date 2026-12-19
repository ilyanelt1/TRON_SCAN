from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class WalletTrackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    address: str
    is_active: bool
    created_at: datetime
    last_synced_at: datetime | None
    source_sync_status: dict[str, object] = Field(default_factory=dict)


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tx_hash: str
    block_timestamp: datetime
    from_address: str | None
    to_address: str | None
    amount: str | None
    contract_type: int | None = None
    contract_type_name: str | None = None
    activity_category: str = "unknown"
    contract_address: str | None = None
    method_name: str | None = None
    execution_status: str | None = None
    is_confirmed: bool | None = None
    is_reverted: bool | None = None
    operation_details: dict[str, object] | None = None
    operation_summary: str | None = None
    parameter_source: str | None = None


class TransactionListResponse(BaseModel):
    address: str
    total: int
    limit: int
    offset: int
    from_date: datetime | None
    to_date: datetime | None
    transactions: list[TransactionResponse]


class SyncRequest(BaseModel):
    from_date: datetime | None = None
    to_date: datetime | None = None
    page_size: int = Field(default=50, ge=1, le=50)

    @field_validator("from_date", "to_date")
    @classmethod
    def normalize_datetime(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("datetime must include a timezone, for example Z or +00:00")
        return value.astimezone(UTC)


class SyncResponse(BaseModel):
    address: str
    fetched: int
    inserted: int
    transfer_fetched: int
    transfer_inserted: int
    from_date: datetime
    to_date: datetime
    contract_events_enabled: bool = False
    contract_events_fetched: int = 0
    contract_events_inserted: int = 0


class TransactionDetailResponse(BaseModel):
    tx_hash: str
    details: dict[str, object]


class TransferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: str
    asset_type: str
    tx_hash: str
    block_timestamp: datetime
    from_address: str | None
    to_address: str | None
    contract_address: str | None
    token_id: str | None
    token_symbol: str | None
    token_name: str | None
    decimals: int | None
    amount_raw: str | None


class TransferListResponse(BaseModel):
    address: str
    total: int
    limit: int
    offset: int
    asset_type: str | None
    source: str | None
    from_date: datetime | None
    to_date: datetime | None
    transfers: list[TransferResponse]


class ContractEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: str
    event_type: str
    tx_hash: str
    block_timestamp: datetime
    from_address: str | None
    to_address: str | None
    contract_address: str
    token_symbol: str | None
    token_name: str | None
    decimals: int | None
    value_raw: str | None
    raw_data: dict[str, object]


class ContractEventListResponse(BaseModel):
    address: str
    enabled: bool
    total: int
    limit: int
    offset: int
    event_type: str | None
    from_date: datetime | None
    to_date: datetime | None
    events: list[ContractEventResponse]


class AssetAnalyticsResponse(BaseModel):
    source: str
    source_category: str
    asset_type: str
    contract_address: str | None
    token_id: str | None
    token_symbol: str | None
    token_name: str | None
    decimals: int | None
    incoming_amount_raw: str
    outgoing_amount_raw: str
    incoming_events: int
    outgoing_events: int
    self_transfer_events: int
    amounts_complete: bool


class CounterpartyAnalyticsResponse(BaseModel):
    address: str
    events: int
    incoming_events: int
    outgoing_events: int


class SourceAnalyticsResponse(BaseModel):
    source: str
    category: str
    events: int
    incoming_events: int
    outgoing_events: int
    self_transfer_events: int
    unique_counterparties: int


class WalletAnalyticsResponse(BaseModel):
    address: str
    from_date: datetime
    to_date: datetime
    total_events: int
    ordinary_events: int
    internal_events: int
    other_events: int
    source_breakdown: list[SourceAnalyticsResponse]
    incoming_events: int
    outgoing_events: int
    self_transfer_events: int
    unique_counterparties: int
    assets: list[AssetAnalyticsResponse]
    counterparties: list[CounterpartyAnalyticsResponse]
