from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class WalletTrackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    address: str
    is_active: bool
    created_at: datetime
    last_synced_at: datetime | None


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tx_hash: str
    block_timestamp: datetime
    from_address: str | None
    to_address: str | None
    amount: str | None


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
    from_date: datetime | None
    to_date: datetime | None
    transfers: list[TransferResponse]



class AnalyticsAssetSummary(BaseModel):
    asset_type: str
    contract_address: str | None
    token_id: str | None
    token_symbol: str | None
    token_name: str | None
    decimals: int | None
    inbound_count: int
    outbound_count: int
    inbound_amount: str
    outbound_amount: str


class AnalyticsCounterpartySummary(BaseModel):
    address: str
    transfer_count: int


class WalletAnalyticsResponse(BaseModel):
    address: str
    from_date: datetime | None
    to_date: datetime | None
    total_transfers: int
    inbound_count: int
    outbound_count: int
    assets: list[AnalyticsAssetSummary]
    top_counterparties: list[AnalyticsCounterpartySummary]
