import asyncio
from typing import Any

import httpx

from app.config import Settings


class TronGridError(Exception):
    """Raised when TronGrid cannot provide a usable response."""


class TronGridClient:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._client = client

    async def get_trc20_account_events(
        self,
        address: str,
        limit: int,
        min_timestamp: int,
        max_timestamp: int,
        fingerprint: str | None = None,
    ) -> dict[str, Any]:
        if limit < 1 or limit > 200:
            raise ValueError("TronGrid page size must be between 1 and 200")
        params: dict[str, str | int | bool] = {
            "only_confirmed": True,
            "limit": limit,
            "order_by": "block_timestamp,asc",
            "min_timestamp": min_timestamp,
            "max_timestamp": max_timestamp,
        }
        if fingerprint is not None:
            params["fingerprint"] = fingerprint

        payload = await self._get_json(
            f"/v1/accounts/{address}/transactions/trc20",
            params,
        )
        records = payload.get("data")
        meta = payload.get("meta")
        if not isinstance(records, list) or not isinstance(meta, dict):
            raise TronGridError("TronGrid returned an unexpected contract event page")
        cursor = meta.get("fingerprint")
        if cursor is not None and (not isinstance(cursor, str) or not cursor.strip()):
            raise TronGridError("TronGrid returned invalid pagination metadata")
        return payload

    async def _get_json(
        self,
        path: str,
        params: dict[str, str | int | bool],
    ) -> dict[str, Any]:
        api_key = self._settings.trongrid_api_key
        if api_key is None or not api_key.get_secret_value():
            raise TronGridError("TronGrid API key is not configured")

        headers = {
            "Accept": "application/json",
            "TRON-PRO-API-KEY": api_key.get_secret_value(),
        }
        retries = self._settings.request_max_retries
        payload: Any = None
        for attempt in range(retries + 1):
            try:
                if self._client is not None:
                    response = await self._client.get(path, params=params, headers=headers)
                else:
                    async with httpx.AsyncClient(
                        base_url=self._settings.trongrid_api_base_url,
                        timeout=self._settings.request_timeout_seconds,
                    ) as client:
                        response = await client.get(path, params=params, headers=headers)

                retryable_status = response.status_code == 429 or response.status_code in {
                    500,
                    502,
                    503,
                    504,
                }
                if retryable_status and attempt < retries:
                    await asyncio.sleep(self._retry_delay(response, attempt))
                    continue

                response.raise_for_status()
                payload = response.json()
                break
            except httpx.TransportError as exc:
                if attempt < retries:
                    await asyncio.sleep(self._retry_delay(None, attempt))
                    continue
                raise TronGridError("TronGrid request failed") from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise TronGridError("TronGrid request failed") from exc

        if not isinstance(payload, dict) or payload.get("success") is False:
            raise TronGridError("TronGrid returned an unsuccessful response")
        return payload

    def _retry_delay(self, response: httpx.Response | None, attempt: int) -> float:
        retry_after = response.headers.get("Retry-After") if response is not None else None
        if retry_after is not None:
            try:
                delay = float(retry_after)
            except ValueError:
                delay = self._settings.retry_backoff_seconds * (2**attempt)
        else:
            delay = self._settings.retry_backoff_seconds * (2**attempt)
        return min(max(delay, 0.0), 5.0)
