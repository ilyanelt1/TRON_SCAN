import asyncio
import logging

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import Wallet
from app.sync import default_sync_window, sync_wallet
from app.sync_lock import SyncAlreadyRunning, wallet_sync_lock
from app.transfer_sync import sync_wallet_transfers
from app.tronscan import TronScanClient

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def run_worker() -> None:
    settings = get_settings()
    async with httpx.AsyncClient(
        base_url=settings.api_base_url,
        timeout=settings.request_timeout_seconds,
    ) as http_client:
        client = TronScanClient(settings, http_client)
        while True:
            with SessionLocal() as session:
                wallets = list(session.scalars(select(Wallet).where(Wallet.is_active.is_(True))))
                for wallet in wallets:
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
                            logger.info(
                                "wallet_sync_complete address=%s transactions_fetched=%s "
                                "transactions_inserted=%s transfers_fetched=%s "
                                "transfers_inserted=%s",
                                wallet.address,
                                fetched,
                                inserted,
                                transfer_fetched,
                                transfer_inserted,
                            )
                    except SyncAlreadyRunning:
                        logger.info(
                            "wallet_sync_skipped address=%s reason=already_running",
                            wallet.address,
                        )
                    except Exception:
                        logger.exception("wallet_sync_failed address=%s", wallet.address)
            await asyncio.sleep(settings.worker_interval_seconds)


if __name__ == "__main__":
    asyncio.run(run_worker())
