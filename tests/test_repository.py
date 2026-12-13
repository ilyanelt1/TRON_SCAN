from app.database import SessionLocal
from app.models import Wallet
from app.repository import save_transactions, track_wallet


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
