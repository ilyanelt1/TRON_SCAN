from typing import Any

import httpx

from app.config import Settings


class TronScanError(Exception):
    """Raised when TronScan cannot provide a usable response."""


class TronScanClient:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._client = client

    async def get_transactions(
        self,
        address: str,
        limit: int,
        start: int,
        start_timestamp: int | None = None,
        end_timestamp: int | None = None,
    ) -> dict[str, Any]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self._settings.api_key is not None:
            headers["TRON-PRO-API-KEY"] = self._settings.api_key.get_secret_value()

        params: dict[str, str | int] = {
            "address": address,
            "limit": limit,
            "start": start,
            "sort": "-timestamp",
            "count": "true",
        }
        if start_timestamp is not None:
            params["start_timestamp"] = start_timestamp
        if end_timestamp is not None:
            params["end_timestamp"] = end_timestamp

        try:
            if self._client is not None:
                response = await self._client.get(
                    "/api/transaction",
                    params=params,
                    headers=headers,
                )
            else:
                async with httpx.AsyncClient(
                    base_url=self._settings.api_base_url,
                    timeout=self._settings.request_timeout_seconds,
                ) as client:
                    response = await client.get(
                        "/api/transaction",
                        params=params,
                        headers=headers,
                    )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TronScanError("TronScan request failed") from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("data", []), list):
            raise TronScanError("TronScan returned an unexpected response format")

        return payload
