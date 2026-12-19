import asyncio
import logging
import signal
from contextlib import AsyncExitStack

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.contract_event_sync import sync_wallet_contract_events
from app.database import SessionLocal
from app.models import Wallet
from app.sync import default_sync_window, sync_wallet
from app.sync_lock import SyncAlreadyRunning, wallet_sync_lock
from app.transfer_sync import sync_wallet_transfers
from app.trongrid import TronGridClient
from app.tronscan import TronScanClient

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _install_shutdown_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            logger.debug("worker_signal_handler_unavailable signal=%s", sig.name)
        except RuntimeError:
            logger.debug("worker_signal_handler_unavailable signal=%s", sig.name)


async def run_worker() -> None:
    settings = get_settings()
    stop_event = asyncio.Event()
    _install_shutdown_handlers(stop_event)

    async with AsyncExitStack() as stack:
        http_client = await stack.enter_async_context(
            httpx.AsyncClient(
                base_url=settings.api_base_url,
                timeout=settings.request_timeout_seconds,
            )
        )
        client = TronScanClient(settings, http_client)
        trongrid_client: TronGridClient | None = None
        if settings.trongrid_api_key is not None and settings.trongrid_api_key.get_secret_value():
            trongrid_http_client = await stack.enter_async_context(
                httpx.AsyncClient(
                    base_url=settings.trongrid_api_base_url,
                    timeout=settings.request_timeout_seconds,
                )
            )
            trongrid_client = TronGridClient(settings, trongrid_http_client)

        while not stop_event.is_set():
            with SessionLocal() as listing_session:
                wallets = list(
                    listing_session.scalars(select(Wallet).where(Wallet.is_active.is_(True)))
                )

            for wallet in wallets:
                if stop_event.is_set():
                    break
                with SessionLocal() as session:
                    try:
                        with wallet_sync_lock(session.get_bind(), wallet.address):
                            start, end = default_sync_window(
                                wallet.last_synced_at,
                                settings.initial_sync_lookback_days,
                            )
                            fetched, inserted = await sync_wallet(
                                session,
                                client,
                                settings,
                                wallet.address,
                                start,
                                end,
                                settings.max_page_size,
                            )
                            transfer_start, transfer_end = default_sync_window(
                                wallet.transfers_synced_at,
                                settings.initial_sync_lookback_days,
                            )
                            transfer_fetched, transfer_inserted = await sync_wallet_transfers(
                                session,
                                client,
                                settings,
                                wallet.address,
                                transfer_start,
                                transfer_end,
                                settings.max_page_size,
                            )
                            contract_events_fetched = 0
                            contract_events_inserted = 0
                            if trongrid_client is not None:
                                event_start, event_end = default_sync_window(
                                    wallet.contract_events_synced_at,
                                    settings.initial_sync_lookback_days,
                                )
                                (
                                    contract_events_fetched,
                                    contract_events_inserted,
                                ) = await sync_wallet_contract_events(
                                    session,
                                    trongrid_client,
                                    settings,
                                    wallet.address,
                                    event_start,
                                    event_end,
                                )
                            logger.info(
                                "wallet_sync_complete address=%s transactions_fetched=%s "
                                "transactions_inserted=%s transfers_fetched=%s "
                                "transfers_inserted=%s contract_events_fetched=%s "
                                "contract_events_inserted=%s",
                                wallet.address,
                                fetched,
                                inserted,
                                transfer_fetched,
                                transfer_inserted,
                                contract_events_fetched,
                                contract_events_inserted,
                            )
                    except SyncAlreadyRunning:
                        logger.info(
                            "wallet_sync_skipped address=%s reason=already_running",
                            wallet.address,
                        )
                    except Exception:
                        logger.exception("wallet_sync_failed address=%s", wallet.address)

            if stop_event.is_set():
                break
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=settings.worker_interval_seconds,
                )
            except TimeoutError:
                continue

    logger.info("worker_stopped")


if __name__ == "__main__":
    asyncio.run(run_worker())
