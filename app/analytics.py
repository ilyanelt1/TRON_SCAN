from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext

from app.models import WalletTransfer
from app.schemas import (
    AnalyticsAssetSummary,
    AnalyticsCounterpartySummary,
    WalletAnalyticsResponse,
)


@dataclass(slots=True)
class _AssetAccumulator:
    asset_type: str
    contract_address: str | None
    token_id: str | None
    token_symbol: str | None
    token_name: str | None
    decimals: int | None
    inbound_count: int = 0
    outbound_count: int = 0
    inbound_amount: Decimal = field(default_factory=Decimal)
    outbound_amount: Decimal = field(default_factory=Decimal)


def _format_amount(value: Decimal) -> str:
    formatted = format(value, "f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted or "0"


def build_wallet_analytics(
    address: str,
    transfers: list[WalletTransfer],
    from_date: datetime | None,
    to_date: datetime | None,
    counterparty_limit: int = 10,
) -> WalletAnalyticsResponse:
    assets: dict[
        tuple[str, str | None, str | None, str | None],
        _AssetAccumulator,
    ] = {}
    counterparties: dict[str, int] = {}
    total_transfers = 0
    inbound_count = 0
    outbound_count = 0

    for transfer in transfers:
        is_inbound = transfer.to_address == address
        is_outbound = transfer.from_address == address
        if not is_inbound and not is_outbound:
            continue

        total_transfers += 1
        if is_inbound:
            inbound_count += 1
        if is_outbound:
            outbound_count += 1

        key = (
            transfer.asset_type,
            transfer.contract_address,
            transfer.token_id,
            transfer.token_symbol,
        )
        accumulator = assets.setdefault(
            key,
            _AssetAccumulator(
                asset_type=transfer.asset_type,
                contract_address=transfer.contract_address,
                token_id=transfer.token_id,
                token_symbol=transfer.token_symbol,
                token_name=transfer.token_name,
                decimals=transfer.decimals,
            ),
        )

        amount = Decimal(0)
        if transfer.amount_raw is not None:
            try:
                raw_amount = Decimal(transfer.amount_raw)
            except InvalidOperation:
                raw_amount = Decimal(0)
            if raw_amount.is_finite() and raw_amount >= 0:
                decimals = transfer.decimals or 0
                with localcontext() as context:
                    context.prec = max(50, len(transfer.amount_raw) + decimals + 10)
                    amount = raw_amount.scaleb(-decimals)

        if is_inbound:
            accumulator.inbound_count += 1
            accumulator.inbound_amount += amount
        if is_outbound:
            accumulator.outbound_count += 1
            accumulator.outbound_amount += amount

        counterparty = transfer.from_address if is_inbound else transfer.to_address
        if counterparty and counterparty != address:
            counterparties[counterparty] = counterparties.get(counterparty, 0) + 1

    asset_summaries = [
        AnalyticsAssetSummary(
            asset_type=item.asset_type,
            contract_address=item.contract_address,
            token_id=item.token_id,
            token_symbol=item.token_symbol,
            token_name=item.token_name,
            decimals=item.decimals,
            inbound_count=item.inbound_count,
            outbound_count=item.outbound_count,
            inbound_amount=_format_amount(item.inbound_amount),
            outbound_amount=_format_amount(item.outbound_amount),
        )
        for item in sorted(
            assets.values(),
            key=lambda value: (
                value.asset_type,
                value.contract_address or "",
                value.token_id or "",
                value.token_symbol or "",
            ),
        )
    ]
    counterparty_summaries = [
        AnalyticsCounterpartySummary(address=counterparty, transfer_count=count)
        for counterparty, count in sorted(
            counterparties.items(),
            key=lambda item: (-item[1], item[0]),
        )[:counterparty_limit]
    ]

    return WalletAnalyticsResponse(
        address=address,
        from_date=from_date,
        to_date=to_date,
        total_transfers=total_transfers,
        inbound_count=inbound_count,
        outbound_count=outbound_count,
        assets=asset_summaries,
        top_counterparties=counterparty_summaries,
    )
