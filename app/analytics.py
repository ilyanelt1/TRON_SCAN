from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext

from app.models import WalletTransfer
from app.schemas import (
    AnalyticsAssetSummary,
    AnalyticsCounterpartySummary,
    WalletAnalyticsResponse,
)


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
        dict[str, object],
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
            {
                "asset_type": transfer.asset_type,
                "contract_address": transfer.contract_address,
                "token_id": transfer.token_id,
                "token_symbol": transfer.token_symbol,
                "token_name": transfer.token_name,
                "decimals": transfer.decimals,
                "inbound_count": 0,
                "outbound_count": 0,
                "inbound_amount": Decimal(0),
                "outbound_amount": Decimal(0),
            },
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
            accumulator["inbound_count"] = int(accumulator["inbound_count"]) + 1
            accumulator["inbound_amount"] = (
                Decimal(accumulator["inbound_amount"]) + amount
            )
        if is_outbound:
            accumulator["outbound_count"] = int(accumulator["outbound_count"]) + 1
            accumulator["outbound_amount"] = (
                Decimal(accumulator["outbound_amount"]) + amount
            )

        counterparty = (
            transfer.from_address if is_inbound else transfer.to_address
        )
        if counterparty and counterparty != address:
            counterparties[counterparty] = counterparties.get(counterparty, 0) + 1

    asset_summaries = [
        AnalyticsAssetSummary(
            asset_type=str(item["asset_type"]),
            contract_address=(
                str(item["contract_address"])
                if item["contract_address"] is not None
                else None
            ),
            token_id=str(item["token_id"]) if item["token_id"] is not None else None,
            token_symbol=(
                str(item["token_symbol"]) if item["token_symbol"] is not None else None
            ),
            token_name=str(item["token_name"]) if item["token_name"] is not None else None,
            decimals=int(item["decimals"]) if item["decimals"] is not None else None,
            inbound_count=int(item["inbound_count"]),
            outbound_count=int(item["outbound_count"]),
            inbound_amount=_format_amount(Decimal(item["inbound_amount"])),
            outbound_amount=_format_amount(Decimal(item["outbound_amount"])),
        )
        for item in sorted(
            assets.values(),
            key=lambda value: (
                str(value["asset_type"]),
                str(value["contract_address"] or ""),
                str(value["token_id"] or ""),
                str(value["token_symbol"] or ""),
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
