import asyncio
import logging

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import Wallet
from app.sync import default_sync_window, sync_wallet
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
                            min(settings.max_page_size, 100),
                        )
                        logger.info(
                            "wallet_sync_complete address=%s fetched=%s inserted=%s",
                            wallet.address,
                            fetched,
                            inserted,
                        )
                    except Exception:
                        logger.exception("wallet_sync_failed address=%s", wallet.address)
            await asyncio.sleep(settings.worker_interval_seconds)


if __name__ == "__main__":
    asyncio.run(run_worker())
