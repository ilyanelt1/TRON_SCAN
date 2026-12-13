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
        if self._settings.api_key is not None:
            headers["TRON-PRO-API-KEY"] = self._settings.api_key.get_secret_value()

        try:
            if self._client is not None:
                response = await self._client.get(path, params=params, headers=headers)
            else:
                async with httpx.AsyncClient(
                    base_url=self._settings.api_base_url,
                    timeout=self._settings.request_timeout_seconds,
                ) as client:
                    response = await client.get(path, params=params, headers=headers)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TronScanError("TronScan request failed") from exc

        if not isinstance(payload, dict):
            raise TronScanError("TronScan returned an unexpected response format")
        return payload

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
        }
        if start_timestamp is not None:
            params["start_timestamp"] = start_timestamp
        if end_timestamp is not None:
            params["end_timestamp"] = end_timestamp

        payload = await self._get_json("/api/transaction", params)
        if not isinstance(payload.get("data", []), list):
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
            "sort": "-timestamp",
            "count": "true",
            "start_timestamp": start_timestamp,
            "end_timestamp": end_timestamp,
        }
        payload = await self._get_json("/api/transfer", params)
        if not isinstance(payload.get("data", []), list):
            raise TronScanError("TronScan returned an unexpected transfer page")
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
        }
        payload = await self._get_json("/api/token_trc20/transfers", params)
        if not isinstance(payload.get("token_transfers", []), list):
            raise TronScanError("TronScan returned an unexpected token transfer page")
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
        }
        payload = await self._get_json("/api/internal-transaction", params)
        records = payload.get("data", payload.get("internal_transactions", []))
        if not isinstance(records, list):
            raise TronScanError("TronScan returned an unexpected internal transaction page")
        if "data" not in payload and "internal_transactions" in payload:
            payload["data"] = records
        return payload

    async def get_transaction_info(self, tx_hash: str) -> dict[str, Any]:
        payload = await self._get_json("/api/transaction-info", {"hash": tx_hash})
        if payload.get("hash") != tx_hash:
            raise TronScanError("TronScan returned details for a different transaction")
        return payload
