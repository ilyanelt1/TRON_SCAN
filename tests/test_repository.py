from datetime import UTC, datetime, timedelta

from app.database import SessionLocal
from app.models import Wallet
from app.repository import (
    mark_transfers_synced,
    mark_wallet_synced,
    save_transactions,
    track_wallet,
)


def test_track_wallet_is_idempotent() -> None:
    address = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
    with SessionLocal() as session:
        first = track_wallet(session, address)
        second = track_wallet(session, address)
        assert first.address == second.address
        assert second.is_active is True


def test_save_transactions_skips_malformed_items() -> None:
    address = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
    with SessionLocal() as session:
        session.add(Wallet(address=address))
        session.commit()
        inserted = save_transactions(
            session,
            address,
            [
                {"hash": "", "timestamp": 1791547200000},
                {"hash": "missing-time"},
                {"hash": "valid", "timestamp": 1791547200000},
            ],
        )
        assert inserted == 1



def test_sync_checkpoints_never_move_backwards() -> None:
    address = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"
    newest = datetime(2026, 12, 12, tzinfo=UTC)
    older = newest - timedelta(days=10)
    with SessionLocal() as session:
        track_wallet(session, address)
        mark_wallet_synced(session, address, newest)
        mark_wallet_synced(session, address, older)
        mark_transfers_synced(session, address, newest)
        mark_transfers_synced(session, address, older)

        wallet = session.get(Wallet, address)
        assert wallet is not None
        assert wallet.last_synced_at is not None
        assert wallet.transfers_synced_at is not None
        assert wallet.last_synced_at.replace(tzinfo=UTC) == newest
        assert wallet.transfers_synced_at.replace(tzinfo=UTC) == newest
