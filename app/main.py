from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict

from app.config import get_settings
from app.tronscan import TronScanClient, TronScanError

app = FastAPI(
    title="TRON_SCAN API",
    description="Read-only API for public TRON wallet transaction data.",
    version="0.1.0",
)


class WalletTransactionsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str
    total: int
    start: int
    limit: int
    transactions: list[dict[str, Any]]


@app.get("/health/live", tags=["health"])
async def health_live() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready", tags=["health"])
async def health_ready() -> dict[str, str]:
    return {"status": "ready"}


@app.get(
    "/api/v1/wallets/{address}/transactions",
    response_model=WalletTransactionsResponse,
    tags=["wallets"],
)
async def wallet_transactions(
    address: Annotated[str, Path(pattern=r"^T[1-9A-HJ-NP-Za-km-z]{33}$")],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    start: Annotated[int, Query(ge=0)] = 0,
) -> WalletTransactionsResponse:
    settings = get_settings()
    if limit > settings.max_page_size:
        raise HTTPException(
            status_code=422,
            detail="Requested page size exceeds configured maximum",
        )

    try:
        payload = await TronScanClient(settings).get_transactions(address, limit, start)
    except TronScanError as exc:
        raise HTTPException(
            status_code=502,
            detail="Unable to retrieve wallet transactions",
        ) from exc

    transactions = payload.get("data", [])
    total = payload.get("total", len(transactions))
    if not isinstance(total, int):
        total = len(transactions)

    return WalletTransactionsResponse(
        address=address,
        total=total,
        start=start,
        limit=limit,
        transactions=transactions,
    )
