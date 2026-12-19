import asyncio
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

    async def _get_json(
        self,
        path: str,
        params: dict[str, str | int | bool],
    ) -> dict[str, Any]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self._settings.api_key is not None and self._settings.api_key.get_secret_value():
            headers["TRON-PRO-API-KEY"] = self._settings.api_key.get_secret_value()

        retries = self._settings.request_max_retries
        payload: Any = None
        for attempt in range(retries + 1):
            try:
                if self._client is not None:
                    response = await self._client.get(path, params=params, headers=headers)
                else:
                    async with httpx.AsyncClient(
                        base_url=self._settings.api_base_url,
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
                raise TronScanError("TronScan request failed") from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise TronScanError("TronScan request failed") from exc

        if not isinstance(payload, dict):
            raise TronScanError("TronScan returned an unexpected response format")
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

    async def get_transactions(
        self,
        address: str,
        limit: int,
        start: int,
        start_timestamp: int | None = None,
        end_timestamp: int | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str | int | bool] = {
            "address": address,
            "limit": limit,
            "start": start,
            "sort": "-timestamp",
            "count": "true",
            "confirm": "0",
        }
        if start_timestamp is not None:
            params["start_timestamp"] = start_timestamp
        if end_timestamp is not None:
            params["end_timestamp"] = end_timestamp

        payload = await self._get_json("/api/transaction", params)
        if not isinstance(payload.get("data"), list):
            raise TronScanError("TronScan returned an unexpected transaction page")
        return payload

    async def get_transfers(
        self,
        address: str,
        limit: int,
        start: int,
        start_timestamp: int,
        end_timestamp: int,
    ) -> dict[str, Any]:
        params: dict[str, str | int | bool] = {
            "address": address,
            "limit": limit,
            "start": start,
            "start_timestamp": start_timestamp,
            "end_timestamp": end_timestamp,
            "confirm": "0",
        }
        payload = await self._get_json("/api/asset/transfer", params)
        records_key = "Data" if "Data" in payload else "data"
        records = payload.get(records_key)
        if not isinstance(records, list):
            raise TronScanError("TronScan returned an unexpected asset transfer page")

        # Keep the importer's internal response contract stable while accepting
        # the current TronScan endpoint's capitalized Data field.
        payload["data"] = records
        return payload

    async def get_token_transfers(
        self,
        address: str,
        limit: int,
        start: int,
        start_timestamp: int,
        end_timestamp: int,
    ) -> dict[str, Any]:
        params: dict[str, str | int | bool] = {
            "relatedAddress": address,
            "limit": limit,
            "start": start,
            "start_timestamp": start_timestamp,
            "end_timestamp": end_timestamp,
            "confirm": "0",
        }
        payload = await self._get_json("/api/token_trc20/transfers", params)
        if not isinstance(payload.get("token_transfers"), list):
            raise TronScanError("TronScan returned an unexpected token transfer page")
        return payload

    async def get_trc1155_transfers(
        self,
        address: str,
        limit: int,
        start: int,
        start_timestamp: int,
        end_timestamp: int,
    ) -> dict[str, Any]:
        params: dict[str, str | int | bool] = {
            "relatedAddress": address,
            "limit": limit,
            "start": start,
            "start_timestamp": start_timestamp,
            "end_timestamp": end_timestamp,
            "direction": "all",
            "confirm": "0",
        }
        payload = await self._get_json("/api/token_trc1155/transfers", params)
        if not isinstance(payload.get("token_transfers"), list):
            raise TronScanError("TronScan returned an unexpected TRC1155 transfer page")
        return payload

    async def get_internal_transactions(
        self,
        address: str,
        limit: int,
        start: int,
        start_timestamp: int,
        end_timestamp: int,
    ) -> dict[str, Any]:
        params: dict[str, str | int | bool] = {
            "address": address,
            "limit": limit,
            "start": start,
            "start_timestamp": start_timestamp,
            "end_timestamp": end_timestamp,
            "confirm": "0",
            "ret": "SUCCESS",
        }
        payload = await self._get_json("/api/internal-transaction", params)
        records = payload.get("data")
        if not isinstance(records, list):
            raise TronScanError("TronScan returned an unexpected internal transaction page")
        return payload

    async def get_transaction_info(self, tx_hash: str) -> dict[str, Any]:
        payload = await self._get_json("/api/transaction-info", {"hash": tx_hash})
        if payload.get("hash") != tx_hash:
            raise TronScanError("TronScan returned details for a different transaction")
        return payload
